#ifndef DATA_PROTOCOL_H
#define DATA_PROTOCOL_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "intent_router.h"
#define DATA_PACKET_TYPE 0x10U
enum {
    DATA_STATUS_OFFSET = 3,
    DATA_CLASS_OFFSET = 4,
    DATA_FRAME_SIZE = 7
};
enum { DATA_STATUS_NORMAL = 0x01, DATA_STATUS_WARNING = 0x02, DATA_STATUS_ERROR = 0x03 };
bool Data_ValidateFrame(const uint8_t *frame,size_t length);
intent_id_t Data_DecodeAction(uint8_t class_vector);
#endif
