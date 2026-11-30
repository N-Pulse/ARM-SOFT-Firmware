#include "data_protocol.h"
#include "handshake_protocol.h"

bool Data_ValidateFrame(const uint8_t *frame,size_t length)
{
    if(!frame || length!=DATA_FRAME_SIZE || frame[0]!=DATA_PACKET_TYPE ||
       frame[2]!=length-3U)
        return false;
    uint16_t crc=(uint16_t)frame[length-2U]|((uint16_t)frame[length-1U]<<8U);
    return crc==Handshake_Crc16(frame,length-2U);
}

intent_id_t Data_DecodeAction(uint8_t class_vector)
{
    switch(class_vector) {
    case 0x80: return ACTION_REST;
    case 0x40: return ACTION_OPEN_HAND;
    case 0x20: return ACTION_CLOSE_HAND;
    case 0x10: return ACTION_ROTATE_WRIST_L;
    case 0x08: return ACTION_ROTATE_WRIST_R;
    case 0x06: return ACTION_PINCH;
    default:   return ACTION_UNKNOWN;
    }
}
