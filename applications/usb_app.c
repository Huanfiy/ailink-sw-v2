// SPDX-License-Identifier: Apache-2.0
#include "usbd_core.h"
#include "probe.h"
#include "bridge.h"
#include "user_io.h"

// App-only composition point: CherryUSB accepts one bus callback. Attach
// extra endpoints after descriptor registration but before enabling the IRQ,
// without making the shared Boot/CDC code depend on RT-Thread services.
static void (*control_event)(uint8_t, uint8_t);

static void app_event(uint8_t bus, uint8_t event)
{
    if (event == USBD_EVENT_DEINIT || event == USBD_EVENT_RESET || event == USBD_EVENT_DISCONNECTED) {
        user_io_release();
    }
    control_event(bus, event);
    probe_event(event);
    bridge_event(event);
}

extern __typeof__(usbd_initialize) __real_usbd_initialize;
int __wrap_usbd_initialize(uint8_t bus, uintptr_t base, void (*event)(uint8_t, uint8_t))
{
    control_event = event;
    if (!probe_start() || !bridge_start()) {
        return -1;
    }
    return __real_usbd_initialize(bus, base, app_event);
}
