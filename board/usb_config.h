// SPDX-License-Identifier: Apache-2.0
#pragma once

#define CONFIG_USBDEV_MAX_BUS 1
#define CONFIG_USBDEV_ADVANCE_DESC
#define CONFIG_USBDEV_REQUEST_BUFFER_LEN 512
#define CONFIG_USB_HS
#define CONFIG_USB_ALIGN_SIZE 32
#define USB_NOCACHE_RAM_SECTION __attribute__((section(".noncacheable.bss")))
#define CONFIG_USB_DBG_LEVEL 0
#define CONFIG_USB_PRINTF(...) ((void)0)
