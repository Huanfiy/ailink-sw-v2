// SPDX-License-Identifier: Apache-2.0
#pragma once

// Local lab IDs only; not allocated for distribution.
#define AILINK_VID 0x1209
#ifdef __RTTHREAD__
#define AILINK_PID 0xa152
#define CONTROL_OUT 0x06
#define CONTROL_NOTIFY 0x87
#define CONTROL_INTF 4
#define INTERFACES 7
#else
#define AILINK_PID 0xa153
#define CONTROL_OUT 0x01
#define CONTROL_NOTIFY 0x82
#define CONTROL_INTF 0
#define INTERFACES 2
#endif
#define CONTROL_IN (CONTROL_OUT | 0x80)

extern const struct usb_descriptor descriptors;

// App bulk interfaces (independent of the CDC control port numbering).
#define DAP_OUT 0x03
#define DAP_IN (DAP_OUT | 0x80)
