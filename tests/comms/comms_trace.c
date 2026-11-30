#include "comms_trace.h"
#include "comms_session.h"
#include "handshake_config.h"
#include "handshake_protocol.h"
#include "haptics.h"
#include "motor_lock.h"
#include "motor_safety.h"
#include "status_leds.h"
#include <stdio.h>
#include <string.h>

enum { QUEUE_SIZE=16, RESERVED_EVENTS=4, FRAME_MAX=COMMS_PAYLOAD_MAX+5,
       SNAPSHOT_PERIOD_MS=10 };
typedef struct {
    comms_trace_event_t event;
    size_t length;
    uint8_t frame[FRAME_MAX];
} trace_record_t;

static trace_record_t queue[QUEUE_SIZE];
static unsigned head, tail, count;
static uint32_t dropped;

void CommsTrace_Record(comms_trace_event_t event,const uint8_t *frame,size_t length)
{
    uint32_t key=Motor_Lock();
    if(length>FRAME_MAX || count==QUEUE_SIZE ||
       (event.kind==COMMS_TRACE_DATA_RX && count>=QUEUE_SIZE-RESERVED_EVENTS)) {
        ++dropped;
    } else {
        trace_record_t *record=&queue[head];
        record->event=event;
        record->length=length;
        if(length) memcpy(record->frame,frame,length);
        head=(head+1U)%QUEUE_SIZE;
        ++count;
    }
    Motor_Unlock(key);
}

static size_t format_record(char *line,size_t capacity,const trace_record_t *record)
{
    const comms_trace_event_t e=record->event;
    const uint8_t *f=record->frame;
    int used=0;
    switch(e.kind) {
    case COMMS_TRACE_SYNC_TX:
        used=snprintf(line,capacity,"SYNC_TX ms=%lu",(unsigned long)e.ms);
        break;
    case COMMS_TRACE_HELLO_RX:
    case COMMS_TRACE_REPLY_TX:
        used=snprintf(line,capacity,"%s ms=%lu seq=%u len=%u proto=%u status_len=%u data_len=%u hb_ms=%u",
            e.kind==COMMS_TRACE_HELLO_RX ? "HELLO_RX" : (f[0]==HANDSHAKE_ACK ? "ACK_TX" : "NACK_TX"),
            (unsigned long)e.ms,f[1],f[2],f[3],f[4],f[5],f[6]);
        if(e.kind==COMMS_TRACE_HELLO_RX && used>=0 && (size_t)used<capacity) {
            int extra=snprintf(line+used,capacity-(size_t)used," allowed=%u matches=%u",
                               e.hello.allowed,e.hello.matches);
            if(extra<0) return 0;
            used+=extra;
        }
        break;
    case COMMS_TRACE_DATA_RX:
        used=snprintf(line,capacity,
            "DATA_RX ms=%lu seq=%u len=%u status=%u class=0x%02X decoded_type=%u status_saved=%u accepted=%u",
            (unsigned long)e.ms,f[1],f[2],f[3],f[4],
            e.data.type,e.data.status_saved,e.data.accepted);
        if(e.data.type==RX_TYPE_ACTION && used>=0 && (size_t)used<capacity) {
            int extra=snprintf(line+used,capacity-(size_t)used," action=%lu",(unsigned long)e.data.action);
            if(extra<0) return 0;
            used+=extra;
        }
        break;
    case COMMS_TRACE_PARSER:
        used=snprintf(line,capacity,"PARSER ms=%lu bad_length=%lu bad_frame=%lu partial_timeout=%lu",
            (unsigned long)e.ms,(unsigned long)e.parser.lengths,(unsigned long)e.parser.frames,
            (unsigned long)e.parser.timeouts);
        break;
    case COMMS_TRACE_LINK_TIMEOUT:
        used=snprintf(line,capacity,"LINK_TIMEOUT ms=%lu elapsed_ms=%lu limit_ms=%lu generation=%lu next=APP_INIT_HANDSHAKE",
            (unsigned long)e.ms,(unsigned long)e.link.elapsed,(unsigned long)e.link.limit,
            (unsigned long)e.link.generation);
        break;
    }
    if(used<0 || (size_t)used+6U+2U*record->length+2U>=capacity) return 0;
    size_t offset=(size_t)used;
    if(record->length) {
        static const char hex[]="0123456789ABCDEF";
        memcpy(line+offset," wire=",6);
        offset+=6;
        for(size_t i=0;i<record->length;++i) {
            line[offset++]=hex[f[i]>>4U];
            line[offset++]=hex[f[i]&0xFU];
        }
    }
    line[offset++]='\r';
    line[offset++]='\n';
    return offset;
}

static size_t format_snapshot(char *line,size_t capacity)
{
    static const char *const color_name[]={
        [STATUS_LED_RED]="RED", [STATUS_LED_GREEN]="GREEN",
        [STATUS_LED_ORANGE]="ORANGE", [STATUS_LED_OFF]="OFF"
    };
    static uint32_t last_poll, last_causes;
    static bool initialized, last_valid;
    static uint8_t last_state;
    static status_led_color_t last_color;
    uint32_t now=HAL_GetTick();
    if(initialized && (uint32_t)(now-last_poll)<SNAPSHOT_PERIOD_MS) return 0;
    last_poll=now;

    comms_peer_status_t peer;
    status_leds_snapshot_t leds;
    CommsSession_GetPeerStatus(&peer);
    StatusLeds_GetSnapshot(&leds);
    uint32_t causes=MotorSafety_GetStopCauses();
    status_led_color_t color=leds.color[STATUS_LED_DECODING];
    if(initialized && causes==last_causes && color==last_color &&
       peer.valid==last_valid && (!peer.valid || peer.state==last_state)) return 0;

    initialized=true;
    last_causes=causes;
    last_valid=peer.valid;
    last_state=peer.state;
    last_color=color;
    return (size_t)snprintf(line,capacity,
        "STATUS ms=%lu peer_valid=%u peer_state=%u peer_seq=%u led=%s led_ms=%lu app_state=%u stop_causes=0x%lX link_stop=%u\r\n",
        (unsigned long)now,peer.valid,peer.state,peer.sequence,
        color_name[color],
        (unsigned long)leds.timestamp_ms,(unsigned)CommsSession_GetState(),
        (unsigned long)causes,(causes&MOTOR_STOP_LINK)!=0U);
}

void CommsTrace_Service(void)
{
    static char line[192+2*FRAME_MAX];
    static size_t length,offset;
    static bool boot_sent, report_drops=true;
    if(offset==length) {
        offset=length=0;
        if(!boot_sent) {
            length=(size_t)snprintf(line,sizeof(line),"COMMS_TEST UART4_RX USART2_BLE motors_inhibited hb_ms=%u\r\n",
                                    HANDSHAKE_HB_PERIOD_MS);
            boot_sent=true;
        } else {
            length=format_snapshot(line,sizeof(line));
        }
        if(!length) {
            trace_record_t record;
            uint32_t key=Motor_Lock();
            bool available=count!=0;
            uint32_t missed=report_drops || !available ? dropped : 0;
            if(missed) dropped=0;
            if(available && !missed) {
                record=queue[tail];
                tail=(tail+1U)%QUEUE_SIZE;
                --count;
            }
            Motor_Unlock(key);
            if(missed) {
                length=(size_t)snprintf(line,sizeof(line),"TRACE_DROPPED count=%lu\r\n",(unsigned long)missed);
                report_drops=false;
            } else if(available) {
                length=format_record(line,sizeof(line),&record);
                report_drops=true;
            }
        }
    }
    size_t chunk=length-offset;
    if(chunk>HAPTICS_FRAME_MAX) chunk=HAPTICS_FRAME_MAX;
    if(chunk && Haptics_TransportTrySend((const uint8_t *)line+offset,chunk)) offset+=chunk;
}
