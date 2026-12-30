// SPDX-License-Identifier: Apache-2.0
#include <string.h>
#include "flash.h"
#include "hpm_soc.h"
#include "hpm_romapi.h"
#include "hpm_l1c_drv.h"

static xpi_nor_config_t config;
extern const uint32_t nor_option[4];
_Static_assert(BOOT_SIZE % SECTOR_SIZE == 0, "Boot sector boundary");
_Static_assert(FLASH_BASE % SECTOR_SIZE == 0 && APP_BASE % SECTOR_SIZE == 0 && APP_SIZE % SECTOR_SIZE == 0,
               "App sector boundary");
_Static_assert(APP_BASE >= FLASH_BASE + BOOT_SIZE && APP_BASE - FLASH_BASE <= FLASH_SIZE &&
                   APP_SIZE <= FLASH_SIZE - (APP_BASE - FLASH_BASE),
               "App flash boundary");

// No calls back to XIP while NOR is busy. Both the command parameters and
// the source page live in DLM. The only indirect calls below are to BootROM.
static ATTR_RAMFUNC __attribute__((noinline)) hpm_stat_t configure(xpi_nor_config_option_t *option)
{
    uint32_t irq = disable_global_irq(CSR_MSTATUS_MIE_MASK);
    hpm_stat_t rc = ROM_API_TABLE_ROOT->xpi_nor_driver_if->auto_config(HPM_XPI0, &config, option);
    __asm volatile("fence.i" ::: "memory");
    restore_global_irq(irq & CSR_MSTATUS_MIE_MASK);
    return rc;
}

static ATTR_RAMFUNC __attribute__((noinline)) hpm_stat_t modify(uint32_t offset, const uint32_t *page)
{
    uint32_t irq = disable_global_irq(CSR_MSTATUS_MIE_MASK);
    uint32_t address = (APP_BASE - FLASH_BASE) + offset; // ROM takes a NOR offset, not a CPU address.
    hpm_stat_t rc;
    if (page) {
        rc = ROM_API_TABLE_ROOT->xpi_nor_driver_if->program(
            HPM_XPI0, xpi_xfer_channel_auto, &config, page, address, APP_HEADER_SIZE);
    } else {
        rc = ROM_API_TABLE_ROOT->xpi_nor_driver_if->erase_sector(
            HPM_XPI0, xpi_xfer_channel_auto, &config, address);
    }
    __asm volatile("fence.i" ::: "memory");
    restore_global_irq(irq & CSR_MSTATUS_MIE_MASK);
    return rc;
}

static bool property(uint32_t id, uint32_t expected)
{
    uint32_t value;
    return rom_xpi_nor_get_property(HPM_XPI0, &config, id, &value) == status_success && value == expected;
}

bool app_flash_begin(void)
{
    xpi_nor_config_option_t option = {
        .header.U = nor_option[0], .option0.U = nor_option[1],
        .option1.U = nor_option[2], .option2.U = nor_option[3],
    };
    if (configure(&option) != status_success ||
        !property(xpi_nor_property_total_size, FLASH_SIZE) ||
        !property(xpi_nor_property_sector_size, SECTOR_SIZE) ||
        !property(xpi_nor_property_page_size, APP_HEADER_SIZE)) {
        return false;
    }
    config.device_info.clk_freq_for_non_read_cmd = 0;
    return modify(0, NULL) == status_success; // Invalidate the old header first.
}

static bool write_page(uint32_t offset, const uint32_t *page)
{
    if (modify(offset, page) != status_success) {
        return false;
    }
    uintptr_t address = APP_BASE + offset;
    l1c_dc_invalidate(address, APP_HEADER_SIZE);
    return !memcmp((const void *)address, page, APP_HEADER_SIZE);
}

bool app_flash_page(uint32_t offset, const uint32_t *words)
{
    if (!offset || offset % APP_HEADER_SIZE || offset > APP_SIZE - APP_HEADER_SIZE) {
        return false;
    }
    if (!(offset % SECTOR_SIZE) && modify(offset, NULL) != status_success) {
        return false;
    }
    return write_page(offset, words);
}

bool app_flash_commit(const app_header_t *header)
{
    if (header_error(header) ||
        image_crc32((const void *)(APP_BASE + APP_HEADER_SIZE), header->payload_size) != header->payload_crc) {
        return false;
    }
    return write_page(0, (const uint32_t *)header);
}
