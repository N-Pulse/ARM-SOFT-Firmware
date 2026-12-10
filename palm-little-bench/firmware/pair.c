#include "pair.h"
#include "bench_hw.h"
#include "wrist_config.h"
#include <math.h>
#include <string.h>

#define DEGREES 57.29577951308232

/* L298N bridge A drives LITTLE and bridge B drives PALM. Encoder indices
 * follow the logical axes independently: PALM = TIM2, LITTLE = TIM3. */
static const unsigned motor_channel[2] = {[PALM] = 1U, [LITTLE] = 0U};

typedef struct {
    uint32_t started, settled, stall_since, hold_since;
    double origin, distance, ramp_s, duration_s;
    float stall_position;
    bool settling, stalling, hold_error;
} trajectory_t;

static pair_status_t status;
static trajectory_t trajectory;
static const char *error;
static uint32_t previous, last_ping;
static bool ping_seen;

static bool reject(const char *reason)
{
    error = reason;
    return false;
}

static bool in_range(float v, float lo, float hi)
{
    return isfinite(v) && v >= lo && v <= hi;
}

static void reset_feedback(uint32_t now)
{
    previous = now;
    for (unsigned i = 0; i < 2; ++i) {
        axis_status_t *motor = &status.axes[i];
        memset(motor, 0, sizeof *motor);
        BenchEncoder_Init(&motor->encoder, BenchHW_EncoderRunning(i), BenchHW_Counter(i), now);
        motor->encoder.counter_mask = i == PALM ? UINT32_MAX : UINT16_MAX;
        motor->position = motor->velocity = NAN;
    }
}

void Pair_Stop(void)
{
    BenchHW_Disable();
    status.motion = DISARMED;
    status.target = status.goal = NAN;
    trajectory = (trajectory_t){0};
    for (unsigned i = 0; i < 2; ++i) {
        status.axes[i].applied = 0;
        MotorPID_Reset(&status.axes[i].pid);
    }
}

void Pair_Fault(const char *reason)
{
    if (!status.fault) {
        status.fault = reason;
        status.fault_axis = status.selected;
    }
    Pair_Stop();
}

static bool consume_hardware_fault(void)
{
    uint32_t bits = BenchHW_TakeAsyncFault();
    /* The ST-LINK VCP can produce a framing error before its port is opened.
     * The UART driver still discards the corrupted input. Latch the fault
     * when it interrupts an armed motor. */
    if (status.motion == DISARMED) bits &= ~(uint32_t)BENCH_ASYNC_UART;
    if (!bits) return false;
    Pair_Fault(bits & BENCH_ASYNC_ESTOP ? "estop" :
               bits & BENCH_ASYNC_RX ? "rx_overrun" :
               bits & BENCH_ASYNC_LOOP ? "loop_timeout" :
               bits & BENCH_ASYNC_LINK ? "communication_timeout" :
               bits & BENCH_ASYNC_ENCODER ? "encoder_invalid" : "uart_error");
    return true;
}

void Pair_Init(uint32_t now)
{
    status = (pair_status_t){.selected = NO_AXIS, .fault_axis = NO_AXIS};
    error = "ok";
    ping_seen = false;
    Pair_Stop();
    reset_feedback(now);
}

void Pair_Begin(uint32_t now)
{
    consume_hardware_fault();
    Pair_Stop();
    reset_feedback(now);
    status.selected = NO_AXIS;
    status.session = true;
    ping_seen = false;
}

void Pair_Ping(uint32_t now)
{
    if (!status.session) return;
    BenchHW_Heartbeat(now);
    last_ping = now;
    ping_seen = true;
}

bool Pair_ClearFault(uint32_t now)
{
    if (!status.session) return reject("session_required");
    if (consume_hardware_fault()) return reject("pending_hardware_fault");
    if (!status.fault) return true;
    Pair_Stop();
    reset_feedback(now);
    status.fault = NULL;
    status.fault_axis = NO_AXIS;
    return true;
}

bool Pair_Select(axis_t axis)
{
    if (!status.session) return reject("session_required");
    if (axis != PALM && axis != LITTLE) return reject("invalid_axis");
    if (axis != status.selected) {
        Pair_Stop();
        status.selected = axis;
    }
    return true;
}

static bool matches_selection(axis_t axis)
{
    if (!status.session) return reject("session_required");
    if ((axis != PALM && axis != LITTLE) || axis != status.selected)
        return reject("wrong_axis");
    return true;
}

static bool configurable(axis_t axis)
{
    if (consume_hardware_fault() || status.fault) return reject("clear_fault_first");
    if (!matches_selection(axis)) return false;
    if (status.motion != DISARMED) return reject("requires_disarmed");
    return true;
}

bool Pair_Encoder(axis_t axis, uint32_t ppr, float ratio, int sign)
{
    if (!configurable(axis)) return false;
    axis_status_t *motor = &status.axes[axis];
    const bench_encoder_config_t *current = &motor->encoder.config;
    if (motor->encoder.sample.calibrated && current->ppr == ppr &&
        current->gear_ratio == ratio && current->direction == sign) return true;
    const bench_encoder_config_t config = {
        .ppr = ppr, .quadrature = 4, .gear_ratio = ratio,
        .direction = sign, .location = BENCH_ENCODER_MOTOR
    };
    bench_encoder_t candidate = motor->encoder;
    if (ppr < 1 || ppr > 10000 || !in_range(ratio, 1, 1000) ||
        !BenchEncoder_Configure(&candidate, &config)) return reject("invalid_encoder_profile");
    motor->encoder = candidate;
    motor->observed_motion = false;
    motor->configured = false;
    return true;
}

bool Pair_Zero(axis_t axis)
{
    if (!configurable(axis)) return false;
    axis_status_t *motor = &status.axes[axis];
    if (!motor->encoder.sample.calibrated) return reject("load_encoder_first");
    if (!motor->encoder.sample.valid || !BenchHW_EncoderRunning(axis) ||
        !BenchEncoder_Zero(&motor->encoder)) return reject("encoder_invalid");
    motor->position = motor->velocity = 0;
    return true;
}

bool Pair_Configure(axis_t axis, const axis_settings_t *config)
{
    if (!configurable(axis)) return false;
    axis_status_t *motor = &status.axes[axis];
    if (!motor->encoder.sample.calibrated) return reject("load_encoder_first");
    float resolution = (float)(fabs(motor->encoder.radians_per_count) * DEGREES);
    if (!in_range(config->min_deg, -36000, 0) || !in_range(config->max_deg, 0, 36000) ||
        config->min_deg >= config->max_deg) return reject("invalid_travel");
    if (!in_range(config->pwm, 0, Wrist_MaxPWM(motor_channel[axis])) ||
        !in_range(config->speed, .01f, 1000) || !in_range(config->acceleration, .01f, 10000) ||
        !in_range(config->kp, 0, 1000) || !in_range(config->ki, 0, 1000) ||
        !in_range(config->kd, 0, 1000) || config->kp + config->ki + config->kd <= 0 ||
        !in_range(config->integral_limit, 0, 50) || !in_range(config->derivative_tau, 0, 10) ||
        !in_range(config->tolerance, resolution, 1000) ||
        !in_range(config->hold_error, config->tolerance, 1000) ||
        !in_range(config->stall_distance, resolution, 1000) ||
        config->hold_ms < 50 || config->hold_ms > 60000 ||
        config->stall_ms < 50 || config->stall_ms > 60000 ||
        config->move_ms < 1000 || config->move_ms > 120000 ||
        (config->polarity != 1 && config->polarity != -1)) return reject("invalid_settings");
    const motor_pid_config_t pid = {
        .kp = (float)(config->kp * DEGREES), .ki = (float)(config->ki * DEGREES),
        .kd = (float)(config->kd * DEGREES), .integral_limit = fminf(config->integral_limit, config->pwm),
        .derivative_tau_s = config->derivative_tau, .max_dt_s = WRIST_MAX_CONTROL_MS / 1000.0f
    };
    if (!MotorPID_Init(&motor->pid, &pid)) return reject("invalid_settings");
    motor->settings = *config;
    motor->configured = true;
    return true;
}

bool Pair_Arm(axis_t axis, uint32_t now)
{
    if (!configurable(axis)) return false;
    axis_status_t *motor = &status.axes[axis];
    if (!ping_seen || now - last_ping > WRIST_HEARTBEAT_MS) return reject("heartbeat_required");
    if (!motor->configured) return reject("apply_settings_first");
    if (!motor->encoder.sample.zeroed) return reject("zero_required");
    if (!motor->encoder.sample.valid || now - motor->encoder.sample.timestamp_ms > WRIST_MAX_CONTROL_MS)
        return reject("encoder_invalid");
    if (!in_range(motor->position, motor->settings.min_deg, motor->settings.max_deg))
        return reject("position_outside_travel");
    if (!BenchHW_Arm(now)) return reject("hardware_not_ready");
    MotorPID_Reset(&motor->pid);
    status.motion = ARMED;
    return true;
}

bool Pair_Move(axis_t axis, float goal, uint32_t now)
{
    if (consume_hardware_fault() || status.fault) return reject("clear_fault_first");
    if (!matches_selection(axis)) return false;
    if (status.motion == DISARMED) return reject("requires_arm");
    if (status.motion == MOVING) return reject("movement_in_progress");
    if (trajectory.hold_error) return reject("hold_error_in_progress");
    const axis_status_t *motor = &status.axes[axis];
    const axis_settings_t *c = &motor->settings;
    if (!in_range(goal, c->min_deg, c->max_deg)) return reject("target_outside_travel");
    float origin = status.motion == HOLDING ? status.target : motor->position;
    double distance = fabs((double)goal - origin);
    double ramp = 0, duration = 0;
    if (distance > 0) {
        ramp = fmin((double)c->speed / c->acceleration, sqrt(distance / c->acceleration));
        duration = ramp + distance / (c->acceleration * ramp);
    }
    if (duration * 1000 + WRIST_SETTLE_MS >= c->move_ms) return reject("profile_exceeds_move_timeout");
    trajectory = (trajectory_t){.started = now, .origin = origin, .distance = distance,
                                .ramp_s = ramp, .duration_s = duration};
    status.target = origin;
    status.goal = goal;
    status.motion = MOVING;
    return true;
}

static bool advance_target(const axis_settings_t *c, uint32_t now)
{
    double elapsed = (now - trajectory.started) * .001;
    double remaining = trajectory.duration_s - elapsed;
    if (remaining <= 0) {
        status.target = status.goal;
        return true;
    }
    double ramp = trajectory.ramp_s;
    double a = c->acceleration;
    double fraction;
    if (elapsed < ramp) fraction = .5 * a * elapsed * elapsed / trajectory.distance;
    else if (remaining < ramp) fraction = 1 - .5 * a * remaining * remaining / trajectory.distance;
    else fraction = a * ramp * (elapsed - .5 * ramp) / trajectory.distance;
    status.target = (float)(trajectory.origin + (status.goal - trajectory.origin) * fraction);
    return false;
}

static void drive(axis_t axis, uint32_t now, uint32_t dt)
{
    axis_status_t *motor = &status.axes[axis];
    const axis_settings_t *c = &motor->settings;
    const bench_encoder_sample_t *sample = &motor->encoder.sample;
    if (!sample->zeroed || !sample->valid) { Pair_Fault("encoder_invalid"); return; }
    if (!in_range(motor->position, c->min_deg, c->max_deg)) { Pair_Fault("position_limit"); return; }
    if (status.motion == ARMED) return;

    bool ramp_done = advance_target(c, now);
    float position_error = fabsf(status.target - motor->position);
    if (status.motion == MOVING) {
        if (now - trajectory.started >= c->move_ms) { Pair_Fault("motion_timeout"); return; }
        if (ramp_done && position_error <= c->tolerance && sample->delta == 0) {
            if (!trajectory.settling) { trajectory.settling = true; trajectory.settled = now; }
            else if (now - trajectory.settled >= WRIST_SETTLE_MS) status.motion = HOLDING;
        } else trajectory.settling = false;
    }
    if (status.motion == HOLDING && position_error > c->hold_error) {
        if (!trajectory.hold_error) { trajectory.hold_error = true; trajectory.hold_since = now; }
        else if (now - trajectory.hold_since >= c->hold_ms) { Pair_Fault("hold_error"); return; }
    } else trajectory.hold_error = false;

    float applied_pwm = fabsf(motor->applied);
    if (status.motion == MOVING && position_error > c->tolerance &&
        applied_pwm > 0 && applied_pwm >= fminf(2, .5f * c->pwm)) {
        if (!trajectory.stalling || fabsf(motor->position - trajectory.stall_position) >= c->stall_distance) {
            trajectory.stalling = true;
            trajectory.stall_since = now;
            trajectory.stall_position = motor->position;
        } else if (now - trajectory.stall_since >= c->stall_ms) { Pair_Fault("stall"); return; }
    } else trajectory.stalling = false;

    float output;
    if (!MotorPID_Update(&motor->pid, (float)(status.target / DEGREES), sample->position_rad,
                         dt / 1000.0f, c->pwm, &output)) { Pair_Fault("pid_invalid"); return; }
    unsigned channel = motor_channel[axis];
    float bridge_pwm[2] = {0, 0};
    bridge_pwm[channel] = output * c->polarity;
    BenchHW_SetMotors(bridge_pwm[0], bridge_pwm[1]);
    motor->applied = BenchHW_AppliedPWM(channel) * c->polarity;
}

void Pair_Update(uint32_t now)
{
    consume_hardware_fault();
    uint32_t dt = now - previous;
    if (!dt) return;
    previous = now;
    for (unsigned i = 0; i < 2; ++i) {
        axis_status_t *motor = &status.axes[i];
        bench_encoder_t *encoder = &motor->encoder;
        encoder->sample.available = BenchHW_EncoderRunning(i);
        bool sampled = BenchEncoder_Update(encoder, BenchHW_Counter(i), now);
        if (sampled && encoder->sample.calibrated && encoder->sample.delta) motor->observed_motion = true;
        motor->position = (float)(encoder->sample.position_rad * DEGREES);
        motor->velocity = (float)(encoder->sample.velocity_rad_s * DEGREES);
    }
    BenchHW_ControlAlive(now);
    if (status.motion == DISARMED) return;
    if (dt > WRIST_MAX_CONTROL_MS) { Pair_Fault("loop_timeout"); return; }
    if (now - last_ping > WRIST_HEARTBEAT_MS) { Pair_Fault("communication_timeout"); return; }
    drive(status.selected, now, dt);
}

const pair_status_t *Pair_Status(void) { return &status; }
const char *Pair_Error(void) { return error; }
const char *Pair_State(void)
{
    const char *states[] = {"disarmed", "armed", "moving", "holding"};
    return status.fault ? "fault" : states[status.motion];
}
