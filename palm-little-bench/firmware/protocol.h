#ifndef PALM_LITTLE_PROTOCOL_H
#define PALM_LITTLE_PROTOCOL_H

#include <stdint.h>

void PairProtocol_Byte(uint8_t byte, uint32_t now);
void PairProtocol_Service(uint32_t now);

#endif
