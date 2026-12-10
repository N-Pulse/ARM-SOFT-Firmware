#include "protocol.h"
#include "bench_hw.h"
#include "pair.h"
#include <errno.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define FIRMWARE "stm32-palm-little-bench/1"
#define LINE_CAPACITY 256U
#define LINE_TIMEOUT_MS 250U
#define SAMPLE_INTERVAL_MS 100U

static char line[LINE_CAPACITY];
static size_t length;
static bool discard;
static uint32_t started, last_sample;

static const char *axis_name(axis_t axis)
{
    return axis == PALM ? "palm" : axis == LITTLE ? "little" : "";
}

static axis_t parse_axis(const char *text)
{
    if (strcmp(text, "palm") == 0) return PALM;
    if (strcmp(text, "little") == 0) return LITTLE;
    return NO_AXIS;
}

static bool parse_uint(const char *text, uint32_t *value)
{
    for (const char *p = text; *p; ++p)
        if (*p < '0' || *p > '9') return false;
    char *end;
    errno = 0;
    unsigned long n = strtoul(text, &end, 10);
    if (errno || end == text || n > UINT32_MAX) return false;
    *value = (uint32_t)n;
    return true;
}

static bool parse_float(const char *text, float *value)
{
    /* Decimal ASCII only, independent of Python's display locale. */
    if (strspn(text, "0123456789.+-eE") != strlen(text)) return false;
    char *end;
    errno = 0;
    float number = strtof(text, &end);
    if (errno || end == text || *end || !isfinite(number)) return false;
    *value = number;
    return true;
}

static int sign(const char *text)
{
    return strcmp(text, "1") == 0 ? 1 : strcmp(text, "-1") == 0 ? -1 : 0;
}

static const char *as_bool(bool value) { return value ? "true" : "false"; }

static void format_number(char text[24], float value)
{
    if (isfinite(value)) (void)snprintf(text, 24, "%.9g", (double)value);
    else memcpy(text, "null", 5);
}

/* Newlib nano printf does not consistently support 64-bit integers. */
static void format_count(char text[24], int64_t value)
{
    char digits[24];
    unsigned count = 0;
    uint64_t magnitude = value < 0 ? (uint64_t)(-(value + 1)) + 1U : (uint64_t)value;
    do { digits[count++] = (char)('0' + magnitude % 10U); magnitude /= 10U; } while (magnitude);
    if (value < 0) *text++ = '-';
    while (count) *text++ = digits[--count];
    *text = '\0';
}

static void reply(uint32_t id, bool ok, const char *message)
{
    char packet[192];
    int written = snprintf(packet, sizeof packet,
        "{\"type\":\"reply\",\"firmware\":\"" FIRMWARE "\",\"id\":%" PRIu32
        ",\"ok\":%s,\"message\":\"%s\"}\n", id, as_bool(ok), message);
    if (written <= 0 || (size_t)written >= sizeof packet || !BenchHW_Write(packet, (size_t)written))
        Pair_Fault("serial_backpressure");
}

static bool parse_settings(char **words, axis_settings_t *c)
{
    float *fields[] = {&c->min_deg, &c->max_deg, &c->pwm, &c->speed, &c->acceleration,
        &c->kp, &c->ki, &c->kd, &c->integral_limit, &c->derivative_tau,
        &c->tolerance, &c->hold_error, &c->stall_distance};
    for (unsigned i = 0; i < sizeof fields / sizeof *fields; ++i)
        if (!parse_float(words[i], fields[i])) return false;
    c->polarity = sign(words[16]);
    return parse_uint(words[13], &c->hold_ms) && parse_uint(words[14], &c->stall_ms) &&
           parse_uint(words[15], &c->move_ms) && c->polarity;
}

static void execute(uint32_t now)
{
    char *words[20];
    unsigned size = 0;
    for (char *word = strtok(line, " "); word; word = strtok(NULL, " ")) {
        if (size == sizeof words / sizeof *words) {
            if (Pair_Status()->motion != DISARMED) Pair_Fault("invalid_serial_line");
            return;
        }
        words[size++] = word;
    }
    if (size == 1 && strcmp(words[0], "ping") == 0) { Pair_Ping(now); return; }
    uint32_t id;
    if (size < 2 || !parse_uint(words[0], &id)) return;
    const char *cmd = words[1];
    if (size == 2) {
        if (strcmp(cmd, "hello") == 0) { reply(id, true, "ok"); return; }
        if (strcmp(cmd, "begin") == 0) { Pair_Begin(now); reply(id, true, "ok"); return; }
        if (strcmp(cmd, "stop") == 0) { Pair_Stop(); reply(id, true, "ok"); return; }
        if (strcmp(cmd, "clear") == 0) {
            bool ok = Pair_ClearFault(now);
            reply(id, ok, ok ? "ok" : Pair_Error());
            return;
        }
    }
    axis_t axis = size >= 3 ? parse_axis(words[2]) : NO_AXIS;
    if (axis == NO_AXIS) { reply(id, false, "invalid_axis"); return; }
    bool ok;
    if (size == 3 && strcmp(cmd, "select") == 0) ok = Pair_Select(axis);
    else if (size == 3 && strcmp(cmd, "zero") == 0) ok = Pair_Zero(axis);
    else if (size == 3 && strcmp(cmd, "arm") == 0) ok = Pair_Arm(axis, now);
    else if (size == 4 && strcmp(cmd, "move") == 0) {
        float goal;
        if (!parse_float(words[3], &goal)) { reply(id, false, "invalid_target"); return; }
        ok = Pair_Move(axis, goal, now);
    } else if (size == 6 && strcmp(cmd, "encoder") == 0) {
        uint32_t ppr;
        float ratio;
        if (!parse_uint(words[3], &ppr) || !parse_float(words[4], &ratio) || !sign(words[5])) {
            reply(id, false, "invalid_encoder_profile"); return;
        }
        ok = Pair_Encoder(axis, ppr, ratio, sign(words[5]));
    } else if (size == 20 && strcmp(cmd, "settings") == 0) {
        axis_settings_t settings;
        if (!parse_settings(words + 3, &settings)) { reply(id, false, "invalid_settings"); return; }
        ok = Pair_Configure(axis, &settings);
    } else { reply(id, false, "invalid_command"); return; }
    reply(id, ok, ok ? "ok" : Pair_Error());
}

static void discard_line(bool fault)
{
    length = 0;
    discard = true;
    if (fault && Pair_Status()->motion != DISARMED) Pair_Fault("invalid_serial_line");
}

void PairProtocol_Byte(uint8_t byte, uint32_t now)
{
    if (length && now - started > LINE_TIMEOUT_MS) discard_line(true);
    if (byte == 0) { discard_line(false); return; }  /* Hardware discarded its RX queue. */
    if (byte == '\n') {
        if (!discard && length) {
            line[length] = '\0';
            execute(now);
        }
        length = 0;
        discard = false;
    } else if (!discard) {
        if (byte < ' ' || byte > '~' || length + 1 >= sizeof line) { discard_line(true); return; }
        if (!length) started = now;
        line[length++] = (char)byte;
    }
}

static int format_axis(char *text, size_t capacity, const axis_status_t *motor)
{
    const bench_encoder_sample_t *feedback = &motor->encoder.sample;
    char position[24], velocity[24], counts[24];
    format_number(position, feedback->zeroed ? motor->position : NAN);
    format_number(velocity, motor->velocity);
    format_count(counts, feedback->counts);
    return snprintf(text, capacity,
        "{\"position_deg\":%s,\"velocity_deg_s\":%s,\"pwm_percent\":%.7g,"
        "\"counts\":%s,\"valid\":%s,\"observed\":%s,\"zeroed\":%s,\"configured\":%s}",
        position, velocity, (double)motor->applied, counts, as_bool(feedback->valid),
        as_bool(motor->observed_motion), as_bool(feedback->zeroed), as_bool(motor->configured));
}

void PairProtocol_Service(uint32_t now)
{
    if (length && now - started > LINE_TIMEOUT_MS) discard_line(true);
    if (now - last_sample < SAMPLE_INTERVAL_MS) return;
    last_sample = now;
    const pair_status_t *s = Pair_Status();
    char palm[256], little[256], target[24], goal[24], packet[840];
    format_number(target, s->target);
    format_number(goal, s->goal);
    int a = format_axis(palm, sizeof palm, &s->axes[PALM]);
    int b = format_axis(little, sizeof little, &s->axes[LITTLE]);
    if (a <= 0 || b <= 0 || (size_t)a >= sizeof palm || (size_t)b >= sizeof little) return;
    int written = snprintf(packet, sizeof packet,
        "{\"type\":\"sample\",\"firmware\":\"" FIRMWARE "\",\"t_ms\":%" PRIu32
        ",\"axis\":\"%s\",\"state\":\"%s\",\"fault\":\"%s\",\"fault_axis\":\"%s\","
        "\"target_deg\":%s,\"goal_deg\":%s,\"palm\":%s,\"little\":%s}\n",
        now, axis_name(s->selected), Pair_State(), s->fault ? s->fault : "", axis_name(s->fault_axis),
        target, goal, palm, little);
    if (written > 0 && (size_t)written < sizeof packet) (void)BenchHW_Write(packet, (size_t)written);
}
