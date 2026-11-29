# UART4 communication test with BLE diagnostics

Build from the firmware root with `make COMMS_TEST=1 PYTHON=python3` and load
`build/HW-comms/n-pulse.elf` with ST-LINK. This test build enters handshake
without homing. It parses DATA and applies the normal session and intent
guards, with motor actuation inhibited.

Connect the decoding peer to UART4 (PC10 TX, PC11 RX, 115200 8N1). Connect the
computer to the board's BLE module and subscribe to its transparent serial
notifications. USART2 (PD5 TX, PD6 RX, 115200 8N1) carries the text trace.
The normal haptics protocol pauses in this build. BLE notifications may split
text lines. Use CRLF to delimit lines in a capture.

| Test | Stimulus and expected trace |
| --- | --- |
| Startup and handshake | Start the board and send HELLO in response to SYNC. Look for `SYNC_TX`, `HELLO_RX` and `ACK_TX` or `NACK_TX`. The reply log follows UART transmission completion. HELLO and reply show sequence, protocol, lengths, heartbeat and wire bytes. |
| DATA | Send a valid DATA frame. `DATA_RX` shows the complete frame in hex, decoded message type and action, and whether the session stored Status and accepted the action. Corrupt frames increment the counters in `PARSER`. |
| Decoding board status | Send periodic DATA with Status byte 0 set to 0, then to a nonzero value. Compare the green/red LED with `STATUS`, which reports Status validity, value, sequence and the commanded LED color. |
| Communication loss | Leave BLE connected and stop UART4 DATA. Compare `LINK_TIMEOUT` elapsed time with `limit_ms`. The firmware returns to `APP_INIT_HANDSHAKE`, sends SYNC again and the decoding LED goes red when its status expires. |

`STATUS` also reports the safety cause mask and `link_stop`. A heartbeat
timeout in the production hardware protocol starts reconnection. A separate
latched `MOTOR_STOP_LINK` safety event appears as `link_stop=1`.
`TRACE_DROPPED` counts trace records lost to BLE backpressure.

Match the real peer's Status and DATA lengths to `fw/comm/handshake_config.h`.
For a computer-only bench using the repository's six-byte action generator,
build the test image with `CPPFLAGS=-DHANDSHAKE_DATA_LEN=6 make COMMS_TEST=1 PYTHON=python3`
and run `python3 tools/decoding_link.py --port PORT --status-len 24 --action 1`
with pyserial installed. Stop the script to test loss of communication.

Run the host-side trace regression with
`python3 tests/lifecycle/run_tests.py --comms-trace --sanitize`.
