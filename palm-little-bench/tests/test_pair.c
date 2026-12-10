#include "bench_hw.h"
#include "pair.h"
#include "protocol.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

enum { BRIDGE_A, BRIDGE_B };

static uint32_t now, counters[2], pending;
static float outputs[2];
static bool gate;
static char reply[1024];

uint32_t BenchHW_Counter(unsigned axis) { return counters[axis]; }
bool BenchHW_EncoderRunning(unsigned axis) { return axis < 2; }
bool BenchHW_Arm(uint32_t tick) { (void)tick; gate = true; return true; }
void BenchHW_Disable(void) { gate = false; outputs[0] = outputs[1] = 0; }
void BenchHW_Heartbeat(uint32_t tick) { (void)tick; }
void BenchHW_ControlAlive(uint32_t tick) { (void)tick; }
uint32_t BenchHW_TakeAsyncFault(void) { uint32_t fault = pending; pending = 0; return fault; }
void BenchHW_SetMotors(float bridge_a, float bridge_b)
{
    assert(gate && !(bridge_a && bridge_b));
    outputs[BRIDGE_A] = bridge_a;
    outputs[BRIDGE_B] = bridge_b;
}
float BenchHW_AppliedPWM(unsigned bridge) { return outputs[bridge]; }
bool BenchHW_Write(const char *text, size_t length)
{
    assert(length < sizeof reply);
    memcpy(reply, text, length);
    reply[length] = 0;
    return true;
}

static const axis_settings_t settings = {
    .min_deg = -20, .max_deg = 20, .pwm = 5, .speed = 18, .acceleration = 9,
    .kp = 4, .integral_limit = 2, .derivative_tau = .02f,
    .tolerance = .5f, .hold_error = 3, .hold_ms = 1000,
    .stall_distance = .25f, .stall_ms = 1500, .move_ms = 30000, .polarity = 1
};

static void tick(unsigned duration, bool ping)
{
    for (unsigned elapsed = 0; elapsed < duration; elapsed += 10) {
        now += 10;
        if (ping) Pair_Ping(now);
        Pair_Update(now);
    }
}

static void report_off(void)
{
    assert(!gate && outputs[BRIDGE_A] == 0 && outputs[BRIDGE_B] == 0);
}

static void prepare(axis_t axis)
{
    assert(Pair_Select(axis));
    assert(!Pair_Zero(axis));
    assert(Pair_Encoder(axis, 12, 61, 1));
    assert(Pair_Zero(axis));
    assert(Pair_Status()->axes[axis].encoder.sample.zeroed);
    assert(!Pair_Status()->axes[axis].observed_motion);
    assert(Pair_Configure(axis, &settings));
    Pair_Ping(now);
    assert(Pair_Arm(axis, now));
    tick(10, true);
    assert(outputs[BRIDGE_A] == 0 && outputs[BRIDGE_B] == 0);
}

static void command_line(const char *line, const char *message)
{
    for (; *line; ++line) PairProtocol_Byte((uint8_t)*line, now);
    assert(strstr(reply, message));
    puts(reply);
}

int main(void)
{
    counters[LITTLE] = 65530;
    Pair_Init(now);
    pending = BENCH_ASYNC_UART;
    tick(10, false);
    assert(!Pair_Status()->fault);
    report_off();
    assert(!Pair_Select(PALM));
    command_line("1 hello\n", "stm32-palm-little-bench/1");
    command_line("2 begin\n", "\"ok\":true");
    assert(!Pair_Arm(PALM, now));
    prepare(PALM);
    assert(!Pair_Move(LITTLE, 4, now));
    assert(!Pair_Move(PALM, 25, now));
    assert(Pair_Move(PALM, 4, now));
    tick(400, true);
    assert(outputs[BRIDGE_B] > 0 && outputs[BRIDGE_B] <= 5 && outputs[BRIDGE_A] == 0);
    assert(Pair_Status()->axes[PALM].applied == outputs[BRIDGE_B]);
    assert(Pair_Status()->target > 0 && Pair_Status()->target < 4);
    command_line("3 select little\n", "\"ok\":true");
    report_off();
    assert(Pair_Status()->axes[PALM].encoder.sample.zeroed);
    command_line("4 arm palm\n", "wrong_axis");
    command_line("5 settings little -20 20 5 18 9 4 0 0 2 0.02 0.5 3 0.25 1000 1500 30000 1\n",
                 "load_encoder_first");
    prepare(LITTLE);
    assert(Pair_Move(LITTLE, 4, now));
    tick(400, true);
    assert(outputs[BRIDGE_A] > 0 && outputs[BRIDGE_A] <= 5 && outputs[BRIDGE_B] == 0);
    assert(Pair_Status()->axes[LITTLE].applied == outputs[BRIDGE_A]);
    counters[LITTLE] = (counters[LITTLE] + 8U) & UINT16_MAX;
    tick(10, true);
    assert(Pair_Status()->axes[LITTLE].encoder.sample.delta == 8);
    assert(Pair_Status()->axes[PALM].encoder.sample.delta == 0);
    PairProtocol_Service(now);
    assert(strstr(reply, "\"axis\":\"little\""));
    puts(reply);
    tick(510, false);
    report_off();
    assert(strcmp(Pair_Status()->fault, "communication_timeout") == 0);
    assert(Pair_Status()->fault_axis == LITTLE);

    assert(Pair_ClearFault(now));
    assert(!Pair_Status()->axes[PALM].encoder.sample.zeroed);
    prepare(LITTLE);
    assert(Pair_Move(LITTLE, 0, now));
    tick(120, true);
    assert(Pair_Status()->motion == HOLDING);
    counters[LITTLE] = (counters[LITTLE] + 40U) & UINT16_MAX;
    tick(1030, true);
    report_off();
    assert(strcmp(Pair_Status()->fault, "hold_error") == 0);

    assert(Pair_ClearFault(now));
    prepare(PALM);
    assert(Pair_Move(PALM, 10, now));
    tick(2250, true);
    report_off();
    assert(strcmp(Pair_Status()->fault, "stall") == 0);

    assert(Pair_ClearFault(now));
    prepare(PALM);
    pending = BENCH_ASYNC_ESTOP;
    tick(10, true);
    report_off();
    assert(strcmp(Pair_Status()->fault, "estop") == 0);
    assert(!Pair_Arm(PALM, now));
    assert(Pair_ClearFault(now));

    prepare(PALM);
    pending = BENCH_ASYNC_UART;
    tick(10, true);
    report_off();
    assert(strcmp(Pair_Status()->fault, "uart_error") == 0);
    assert(Pair_ClearFault(now));

    prepare(LITTLE);
    Pair_Begin(now);
    report_off();
    assert(Pair_Status()->selected == NO_AXIS && !Pair_Status()->axes[LITTLE].encoder.sample.zeroed);

    assert(Pair_Select(LITTLE));
    assert(Pair_Encoder(LITTLE, 12, 61, 1));
    assert(Pair_Zero(LITTLE));
    axis_settings_t wide = settings;
    wide.kp = 1000;
    wide.pwm = 100.01f;
    assert(!Pair_Configure(LITTLE, &wide));
    wide.pwm = 100;
    assert(Pair_Configure(LITTLE, &wide));
    Pair_Ping(now);
    assert(Pair_Arm(LITTLE, now));
    assert(Pair_Move(LITTLE, 10, now));
    tick(400, true);
    assert(outputs[BRIDGE_A] == 100 && outputs[BRIDGE_B] == 0);
    PairProtocol_Service(now);
    puts(reply);

    Pair_Stop();
    wide.pwm = 0;
    assert(Pair_Configure(LITTLE, &wide));
    assert(Pair_Arm(LITTLE, now));
    assert(Pair_Move(LITTLE, 10, now));
    tick(2250, true);
    assert(!Pair_Status()->fault && outputs[BRIDGE_A] == 0 && outputs[BRIDGE_B] == 0);
    return 0;
}
