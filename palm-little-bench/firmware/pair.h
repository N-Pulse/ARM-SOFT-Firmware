#ifndef PALM_LITTLE_PAIR_H
#define PALM_LITTLE_PAIR_H

#include "bench_encoder.h"
#include "motor_pid.h"

typedef enum { PALM = 0, LITTLE = 1, NO_AXIS = 2 } axis_t;

typedef struct {
    float min_deg, max_deg, pwm, speed, acceleration;
    float kp, ki, kd, integral_limit, derivative_tau;
    float tolerance, hold_error, stall_distance;
    uint32_t hold_ms, stall_ms, move_ms;
    int polarity;
} axis_settings_t;

typedef struct {
    bench_encoder_t encoder;
    motor_pid_t pid;
    axis_settings_t settings;
    float position, velocity, applied;
    bool observed_motion, configured;
} axis_status_t;

typedef enum { DISARMED, ARMED, MOVING, HOLDING } motion_state_t;

typedef struct {
    axis_status_t axes[2];
    axis_t selected, fault_axis;
    motion_state_t motion;
    bool session;
    const char *fault;
    float target, goal;
} pair_status_t;

void Pair_Init(uint32_t now);
void Pair_Begin(uint32_t now);
void Pair_Stop(void);
void Pair_Fault(const char *reason);
void Pair_Ping(uint32_t now);
bool Pair_ClearFault(uint32_t now);
bool Pair_Select(axis_t axis);
bool Pair_Encoder(axis_t axis, uint32_t ppr, float ratio, int sign);
bool Pair_Zero(axis_t axis);
bool Pair_Configure(axis_t axis, const axis_settings_t *settings);
bool Pair_Arm(axis_t axis, uint32_t now);
bool Pair_Move(axis_t axis, float goal, uint32_t now);
void Pair_Update(uint32_t now);
const pair_status_t *Pair_Status(void);
const char *Pair_Error(void);
const char *Pair_State(void);

#endif
