#ifndef COMMS_TRACE_H
#define COMMS_TRACE_H

#ifndef N_PULSE_COMMS_TEST
#define N_PULSE_COMMS_TEST 0
#endif

#if N_PULSE_COMMS_TEST
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum {
    COMMS_TRACE_SYNC_TX,
    COMMS_TRACE_HELLO_RX,
    COMMS_TRACE_REPLY_TX,
    COMMS_TRACE_DATA_RX,
    COMMS_TRACE_PARSER,
    COMMS_TRACE_LINK_TIMEOUT
} comms_trace_kind_t;

typedef struct {
    comms_trace_kind_t kind;
    uint32_t ms;
    union {
        struct { bool allowed, matches; } hello;
        struct { unsigned type; uint32_t action; bool status_saved, accepted; } data;
        struct { uint32_t lengths, frames, timeouts; } parser;
        struct { uint32_t elapsed, limit, generation; } link;
    };
} comms_trace_event_t;

/* Safe from task context, including when the caller already holds Motor_Lock. */
void CommsTrace_Record(comms_trace_event_t event, const uint8_t *frame, size_t length);
void CommsTrace_Service(void);
#endif
#endif
