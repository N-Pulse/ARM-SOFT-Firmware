#ifndef HANDSHAKE_CONFIG_H
#define HANDSHAKE_CONFIG_H

/* HELLO and ACK/NACK encode the Status and Class Vector widths in bits. */
#ifndef HANDSHAKE_PROTO_VER
#define HANDSHAKE_PROTO_VER 1U
#endif
#define HANDSHAKE_STATUS_BITS 8U
#define HANDSHAKE_DATA_BITS 8U
#ifndef HANDSHAKE_HB_PERIOD_MS
#define HANDSHAKE_HB_PERIOD_MS 160U
#endif

#ifndef HANDSHAKE_SYNC_PERIOD_MS
#define HANDSHAKE_SYNC_PERIOD_MS 500U
#endif

#if HANDSHAKE_PROTO_VER > 255U || HANDSHAKE_STATUS_BITS > 255U || HANDSHAKE_DATA_BITS > 255U || HANDSHAKE_HB_PERIOD_MS > 255U
#error HELLO parameters must fit in one byte
#endif
#if HANDSHAKE_HB_PERIOD_MS == 0
#error Heartbeat period must be nonzero
#endif
#if HANDSHAKE_SYNC_PERIOD_MS == 0 || HANDSHAKE_SYNC_PERIOD_MS >= 0x80000000U
#error Invalid SYNC period
#endif
#endif
