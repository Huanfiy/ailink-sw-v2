// SPDX-License-Identifier: Apache-2.0
#include "usbd_core.h"
#include "usbd_cdc_acm.h"
#include "control.h"
#include "descriptors.h"

#ifdef __RTTHREAD__
#define PRODUCT "ailink V2 CMSIS-DAP CLI-if04"
#define USB_VERSION USB_2_1
#define CONFIG_SIZE (9 + 3 * CDC_ACM_DESCRIPTOR_LEN + 9 + 7 + 7)
#define FUNCTIONS(mps) \
    CDC_ACM_DESCRIPTOR_INIT(0, 0x84, 0x01, 0x81, mps, 4), \
    CDC_ACM_DESCRIPTOR_INIT(2, 0x85, 0x02, 0x82, mps, 5), \
    CDC_ACM_DESCRIPTOR_INIT(CONTROL_INTF, CONTROL_NOTIFY, CONTROL_OUT, CONTROL_IN, mps, 6), \
    USB_INTERFACE_DESCRIPTOR_INIT(6, 0, 2, 0xff, 0, 0, 7), \
    USB_ENDPOINT_DESCRIPTOR_INIT(DAP_OUT, USB_ENDPOINT_TYPE_BULK, mps, 0), \
    USB_ENDPOINT_DESCRIPTOR_INIT(DAP_IN, USB_ENDPOINT_TYPE_BULK, mps, 0)

// Microsoft OS 2.0: only interface 6 gets WinUSB. The CDC IADs stay on usbser.
static const struct __attribute__((packed)) {
    uint8_t header[54];
    uint16_t name[21];
    uint16_t bytes;
    uint16_t guid[40];
} ms_set = {
    .header = {
        10,0, 0,0, 0,0,3,6, 178,0,
        8,0, 1,0, 0,0, 168,0,
        8,0, 2,0, 6,0, 160,0,
        20,0, 3,0, 'W','I','N','U','S','B',0,0, 0,0,0,0,0,0,0,0,
        132,0, 4,0, 7,0, 42,0,
    },
    .name = u"DeviceInterfaceGUIDs", .bytes = 80,
    .guid = u"{CDB3B5AD-293B-4663-AA36-1AAE46463776}\0",
};
_Static_assert(sizeof(ms_set) == 178, "MS OS 2.0 descriptor");
static const struct usb_msosv2_descriptor winusb = {
    .vendor_code = 0x20, .compat_id = (const uint8_t *)&ms_set, .compat_id_len = sizeof(ms_set),
};
static const uint8_t bos_data[] = {
    5,15, 33,0, 1, 28,16,5,0,
    0xdf,0x60,0xdd,0xd8,0x89,0x45,0xc7,0x4c,0x9c,0xd2,0x65,0x9d,0x9e,0x64,0x8a,0x9f,
    0,0,3,6, WBVAL(sizeof(ms_set)), 0x20,0,
};
static const struct usb_bos_descriptor bos = { .string = bos_data, .string_len = sizeof(bos_data) };
#else
#define PRODUCT "ailink V2 Boot"
#define USB_VERSION USB_2_0
#define CONFIG_SIZE (9 + CDC_ACM_DESCRIPTOR_LEN)
#define FUNCTIONS(mps) \
    CDC_ACM_DESCRIPTOR_INIT(CONTROL_INTF, CONTROL_NOTIFY, CONTROL_OUT, CONTROL_IN, mps, 4)
#endif

static const uint8_t *device(uint8_t speed)
{
    (void)speed;
    static const uint8_t data[] = {
        USB_DEVICE_DESCRIPTOR_INIT(USB_VERSION, 0xef, 2, 1, AILINK_VID, AILINK_PID, 0x0200, 1)
    };
    return data;
}

static const uint8_t *qualifier(uint8_t speed)
{
    (void)speed;
    static const uint8_t data[] = { USB_DEVICE_QUALIFIER_DESCRIPTOR_INIT(USB_VERSION, 0xef, 2, 1, 1) };
    return data;
}

#define CONFIG(type, mps) { type(CONFIG_SIZE, INTERFACES, 1, USB_CONFIG_BUS_POWERED, 500), FUNCTIONS(mps) }
static const uint8_t *config(uint8_t speed)
{
    static const uint8_t hs[] = CONFIG(USB_CONFIG_DESCRIPTOR_INIT, 512);
    static const uint8_t fs[] = CONFIG(USB_CONFIG_DESCRIPTOR_INIT, 64);
    _Static_assert(sizeof(hs) == CONFIG_SIZE && sizeof(fs) == CONFIG_SIZE, "USB config length");
    return speed == USB_SPEED_HIGH ? hs : fs;
}

static const uint8_t *other(uint8_t speed)
{
    static const uint8_t hs[] = CONFIG(USB_OTHER_SPEED_CONFIG_DESCRIPTOR_INIT, 512);
    static const uint8_t fs[] = CONFIG(USB_OTHER_SPEED_CONFIG_DESCRIPTOR_INIT, 64);
    return speed == USB_SPEED_HIGH ? fs : hs;
}

static const char *string(uint8_t speed, uint8_t index)
{
    (void)speed;
    static const char *const strings[] = {
        "\x09\x04", "ailink", PRODUCT, NULL,
#ifdef __RTTHREAD__
        "UART1", "UART2", "aicli (send help)", "ailink CMSIS-DAP v2",
#else
        "YMODEM",
#endif
    };
    if (index == 3) {
        return control_uid();
    }
    return index < sizeof(strings) / sizeof(strings[0]) ? strings[index] : NULL;
}

const struct usb_descriptor descriptors = {
    .device_descriptor_callback = device, .device_quality_descriptor_callback = qualifier,
    .config_descriptor_callback = config, .other_speed_descriptor_callback = other,
    .string_descriptor_callback = string,
#ifdef __RTTHREAD__
    .msosv2_descriptor = &winusb, .bos_descriptor = &bos,
#endif
};
