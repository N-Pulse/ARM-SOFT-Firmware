/* Exercise the production UART4 parser and the BLE trace with a fake BLE TX. */
#define TEST_STREAMING_FIXTURE
#include "../lifecycle/test_handshake.c"
#include "comms_trace.h"
#include "data_protocol.h"
#include "haptics.h"
#include "status_leds.h"

static char trace[4096];
static size_t trace_length;
static bool ble_busy;

bool Haptics_TransportTrySend(const uint8_t *bytes,size_t length)
{
    if(ble_busy) return false;
    assert(length<=HAPTICS_FRAME_MAX && trace_length+length<sizeof(trace));
    memcpy(trace+trace_length,bytes,length);
    trace_length+=length;
    trace[trace_length]='\0';
    return true;
}

static void flush_trace(void)
{
    for(unsigned i=0;i<24;++i) CommsTrace_Service();
}

int main(void)
{
    fixture();
    setup=true;
    home_ok=false;
    App_Init();
    setup=false;
    assert(CommsSession_GetState()==APP_INIT_HANDSHAKE);
    Comms_TaskCreate();
    assert(UART4Transport_StartRx((void *)2));
    drain();
    tx_all();

    uint8_t hello_frame[HANDSHAKE_HELLO_SIZE];
    make_hello(hello_frame,0x42,4);
    inject(hello_frame,sizeof(hello_frame));
    drain();
    tx_all();
    assert(CommsSession_GetState()==APP_WORK);

    uint8_t data[HANDSHAKE_STATUS_LEN+HANDSHAKE_DATA_LEN+5U]={
        DATA_PACKET_TYPE,0x7b,sizeof(data)-3U
    };
    memcpy(data+3+HANDSHAKE_STATUS_LEN,close_hand+2,HANDSHAKE_DATA_LEN);
    uint16_t crc=Handshake_Crc16(data,sizeof(data)-2U);
    data[sizeof(data)-2U]=(uint8_t)crc;
    data[sizeof(data)-1U]=(uint8_t)(crc>>8);
    motor_state_t before, after;
    assert(Motor_GetSnapshot(MOTOR_INDEX,&before));
    inject(data,sizeof(data));
    drain();
    tx_all();
    assert(Motor_GetSnapshot(MOTOR_INDEX,&after));
    assert(before.target_position==after.target_position && !after.enabled);
    assert(!Motor_DRV8848_IsArmed());

    data[sizeof(data)-1U]^=1;
    inject(data,sizeof(data));
    drain();
    StatusLeds_Service();
    ble_busy=true;
    flush_trace();
    assert(trace_length==0);
    ble_busy=false;
    flush_trace();
    assert(strstr(trace,"SYNC_TX") && strstr(trace,"wire=000001DCBD"));
    assert(strstr(trace,"HELLO_RX") && strstr(trace,"seq=66"));
    assert(strstr(trace,"ACK_TX") && strstr(trace,"allowed=1 matches=1"));
    assert(strstr(trace,"DATA_RX") && strstr(trace,"accepted=1 action=1 wire=107B"));
    assert(strstr(trace,"PARSER") && strstr(trace,"bad_frame=1"));
    assert(strstr(trace,"peer_valid=1 peer_state=0 peer_seq=123 led=GREEN"));

    clock_ms+=50;
    data[1]=0x7c;
    data[3]=1;
    crc=Handshake_Crc16(data,sizeof(data)-2U);
    data[sizeof(data)-2U]=(uint8_t)crc;
    data[sizeof(data)-1U]=(uint8_t)(crc>>8);
    inject(data,sizeof(data));
    drain();
    StatusLeds_Service();
    flush_trace();
    assert(strstr(trace,"peer_valid=1 peer_state=1 peer_seq=124 led=RED"));

    step(0,true);
    for(unsigned elapsed=0;elapsed<HANDSHAKE_HB_PERIOD_MS;elapsed+=10)
        step(10,true);
    MotorSafety_Poll();
    StatusLeds_Service();
    drain();
    tx_all();
    flush_trace();
    assert(CommsSession_GetState()==APP_INIT_HANDSHAKE && !MotorSafety_IsFaultActive());
    assert(strstr(trace,"LINK_TIMEOUT") && strstr(trace,"next=APP_INIT_HANDSHAKE"));
    assert(strstr(trace,"peer_valid=0") && strstr(trace,"led=RED"));

    make_hello(hello_frame,0x43,0);
    inject(hello_frame,sizeof(hello_frame));
    drain();
    tx_all();
    flush_trace();
    assert(CommsSession_GetState()==APP_WORK && strstr(trace,"NACK_TX"));

    clock_ms+=50;
    MotorSafety_RequestStopCause(MOTOR_STOP_LINK,MOTOR_COUNT);
    flush_trace();
    assert(CommsSession_GetState()==APP_FAULT && strstr(trace,"link_stop=1"));
    puts("PASS BLE trace for startup, DATA, parser, LED, heartbeat loss and safety stop; motors inhibited");
}
