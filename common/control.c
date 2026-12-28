// SPDX-License-Identifier: Apache-2.0
#include <string.h>
#include "usbd_core.h"
#include "usbd_cdc_acm.h"
#include "hpm_soc.h"
#include "control.h"
#include "descriptors.h"
#include "usb.h"

static char uid[33];
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t rx[CONTROL_PACKET], tx[CONTROL_PACKET];
static volatile uint16_t mps, received;
static volatile uint32_t session;
static volatile bool sending;

static void arm_rx(void)
{
    if (usbd_ep_start_read(0, CONTROL_OUT, rx, mps) < 0) {
        mps = 0;
    }
}

static void out_done(uint8_t bus, uint8_t ep, uint32_t size)
{
    (void)bus;
    (void)ep;
    received = size;
    if (!size && mps) {
        arm_rx();
    }
}

static void in_done(uint8_t bus, uint8_t ep, uint32_t size)
{
    if (size && mps && size % mps == 0 && usbd_ep_start_write(bus, ep, NULL, 0) == 0) {
        return;
    }
    sending = false;
}

static void event(uint8_t bus, uint8_t type)
{
    if (type == USBD_EVENT_CONFIGURED || type == USBD_EVENT_RESET || type == USBD_EVENT_DISCONNECTED) {
        ++session;
        received = mps = 0;
        sending = false;
        if (type == USBD_EVENT_CONFIGURED) {
            mps = usbd_get_ep_mps(bus, CONTROL_OUT);
            arm_rx();
        }
    }
}

bool control_start(void)
{
    static struct usbd_interface interfaces[INTERFACES];
    static struct usbd_endpoint in = { .ep_addr = CONTROL_IN, .ep_cb = in_done };
    static struct usbd_endpoint out = { .ep_addr = CONTROL_OUT, .ep_cb = out_done };
    board_usb_init(uid);
    usbd_desc_register(0, &descriptors);
    for (unsigned i = 0; i < INTERFACES; ++i) {
        struct usbd_interface *intf = &interfaces[i];
        if (i < CONTROL_INTF + 2) {
            usbd_cdc_acm_init_intf(0, intf);
        }
        usbd_add_interface(0, intf);
    }
    usbd_add_endpoint(0, &in);
    usbd_add_endpoint(0, &out);
    return usbd_initialize(0, HPM_USB0_BASE, event) == 0;
}

uint16_t control_read(uint8_t packet[CONTROL_PACKET])
{
    if (!received) {
        return 0;
    }
    uint32_t state = board_usb_lock();
    uint16_t size = received;
    if (size) {
        memcpy(packet, rx, size);
        received = 0;
        arm_rx();
    }
    board_usb_unlock(state);
    return size;
}

bool control_write(const void *data, uint16_t length)
{
    if (!mps || sending || length > sizeof(tx)) {
        return false;
    }
    uint32_t state = board_usb_lock();
    bool queued = false;
    if (mps) {
        memcpy(tx, data, length);
        sending = true;
        queued = usbd_ep_start_write(0, CONTROL_IN, tx, length) == 0;
        if (!queued) {
            sending = false;
        }
    }
    board_usb_unlock(state);
    return queued;
}

bool control_idle(void) { return mps && !sending; }
uint16_t control_mps(void) { return mps; }
uint32_t control_session(void) { return session; }
const char *control_uid(void) { return uid; }

_Noreturn void control_restart(bool update)
{
    usbd_deinitialize(0);
    board_restart(update);
}
