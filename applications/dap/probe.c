// SPDX-License-Identifier: Apache-2.0
#include <rtthread.h>
#include <string.h>
#include "usbd_core.h"
#include "DAP_config.h"
#include "control.h"
#include "descriptors.h"
#include "probe.h"
#include "usb.h"

// A command owns one bulk packet. Unlike CDC, a full IN packet gets no ZLP.
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t rx[DAP_PACKET_SIZE], tx[DAP_PACKET_SIZE];
static struct rt_event work;
static volatile uint16_t mps, received;
static volatile bool sending;

static void arm(void)
{
    if (usbd_ep_start_read(0, DAP_OUT, rx, mps) < 0) {
        mps = 0;
        PORT_OFF();
    }
}

static void out_done(uint8_t bus, uint8_t ep, uint32_t length)
{
    (void)bus;
    (void)ep;
    if (!mps) return;
    if (!length || rx[0] == ID_DAP_TransferAbort) {
        if (length) DAP_TransferAbort = 1;
        arm();
        return;
    }
    received = length; // No free slot: NAK until the worker takes it.
    rt_event_send(&work, 1);
}

static void in_done(uint8_t bus, uint8_t ep, uint32_t length)
{
    (void)bus;
    (void)ep;
    (void)length;
    sending = false;
    rt_event_send(&work, 1);
}

void probe_event(uint8_t event)
{
    if (event != USBD_EVENT_CONFIGURED && event != USBD_EVENT_RESET &&
        event != USBD_EVENT_DISCONNECTED && event != USBD_EVENT_DEINIT) return;
    DAP_TransferAbort = 1;
    PORT_OFF();
    received = mps = 0;
    sending = false;
    if (event == USBD_EVENT_CONFIGURED) {
        mps = usbd_get_ep_mps(0, DAP_OUT);
        arm();
    }
}

static void worker(void *arg)
{
    (void)arg;
    uint8_t request[DAP_PACKET_SIZE];
    uint32_t last_session = 0;
    for (;;) {
        rt_uint32_t events;
        rt_event_recv(&work, 1, RT_EVENT_FLAG_OR | RT_EVENT_FLAG_CLEAR, RT_WAITING_FOREVER, &events);
        uint32_t state = board_usb_lock();
        if (!received || sending) {
            board_usb_unlock(state);
            continue;
        }
        uint32_t session = control_session();
        uint16_t size = received;
        uint16_t limit = mps;
        memcpy(request, rx, size);
        received = 0;
        arm(); // Allow asynchronous TransferAbort while executing the request.
        board_usb_unlock(state);

        if (last_session != session) {
            DAP_Setup();
            last_session = session;
        }
        uint16_t length = probe_execute(request, size, tx, limit);
        state = board_usb_lock();
        if (session == control_session() && mps) {
            sending = usbd_ep_start_write(0, DAP_IN, tx, length) == 0;
            if (!sending) PORT_OFF();
        } else {
            PORT_OFF();
        }
        board_usb_unlock(state);
    }
}

bool probe_start(void)
{
    static struct usbd_endpoint in = { .ep_addr = DAP_IN, .ep_cb = in_done };
    static struct usbd_endpoint out = { .ep_addr = DAP_OUT, .ep_cb = out_done };
    static struct rt_thread thread;
    static rt_align(16) uint8_t stack[3072];
    DAP_Setup();
    usbd_add_endpoint(0, &in);
    usbd_add_endpoint(0, &out);
    return rt_event_init(&work, "dap", RT_IPC_FLAG_FIFO) == RT_EOK &&
           rt_thread_init(&thread, "dap", worker, RT_NULL, stack, sizeof(stack), 14, 5) == RT_EOK &&
           rt_thread_startup(&thread) == RT_EOK;
}
