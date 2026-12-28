// SPDX-License-Identifier: Apache-2.0
#include <string.h>
#include "DAP_config.h"
#include "control.h"
#include "image.h"
#include "probe.h"

static uint8_t info_string(char *dst, const char *src)
{
    size_t length = strlen(src) + 1;
    memcpy(dst, src, length);
    return length;
}

uint8_t DAP_GetVendorString(char *s) { return info_string(s, "ailink"); }
uint8_t DAP_GetProductString(char *s) { return info_string(s, "ailink CMSIS-DAP v2"); }
uint8_t DAP_GetSerNumString(char *s) { return info_string(s, control_uid()); }
uint8_t DAP_GetProductFirmwareVersionString(char *s) { return info_string(s, build_id); }
uint8_t DAP_GetTargetDeviceVendorString(char *s) { (void)s; return 0; }
uint8_t DAP_GetTargetDeviceNameString(char *s) { (void)s; return 0; }
uint8_t DAP_GetTargetBoardVendorString(char *s) { (void)s; return 0; }
uint8_t DAP_GetTargetBoardNameString(char *s) { (void)s; return 0; }

// The reference executor takes pointers but no lengths. Check both directions
// before the first pin change, accepting hosts that pad a request to the MPS.
static bool fits(const uint8_t *p, unsigned size, unsigned mps)
{
    unsigned in, out, count;
    switch (p[0]) {
    case ID_DAP_Info:
    case ID_DAP_Connect:
    case ID_DAP_SWD_Configure:
        return size >= 2;
    case ID_DAP_Disconnect:
    case ID_DAP_ResetTarget:
        return true;
    case ID_DAP_HostStatus:
    case ID_DAP_Delay:
        return size >= 3;
    case ID_DAP_SWJ_Pins:
        return size >= 7;
    case ID_DAP_SWJ_Clock:
        return size >= 5;
    case ID_DAP_TransferConfigure:
    case ID_DAP_WriteABORT:
        return size >= 6;
    case ID_DAP_SWJ_Sequence:
        return size >= 2 && size >= 2 + ((p[1] ? p[1] : 256U) + 7) / 8;
    case ID_DAP_SWD_Sequence:
        if (size < 2) return false;
        in = out = 2;
        for (unsigned i = 0; i < p[1]; ++i) {
            if (in >= size) return false;
            unsigned flags = p[in++];
            unsigned bits = flags & SWD_SEQUENCE_CLK;
            unsigned bytes = ((bits ? bits : 64) + 7) / 8;
            if (flags & SWD_SEQUENCE_DIN) out += bytes;
            else in += bytes;
        }
        return in <= size && out <= mps;
    case ID_DAP_Transfer:
        if (size < 3) return false;
        in = out = 3;
        for (unsigned i = 0; i < p[2]; ++i) {
            if (in >= size) return false;
            unsigned flags = p[in++];
            if (!(flags & DAP_TRANSFER_RnW) || (flags & DAP_TRANSFER_MATCH_VALUE)) in += 4;
            else out += 4;
            if (flags & DAP_TRANSFER_TIMESTAMP) out += 4;
        }
        return in <= size && out <= mps;
    case ID_DAP_TransferBlock:
        if (size < 5) return false;
        count = p[2] | (p[3] << 8);
        return (p[4] & DAP_TRANSFER_RnW) ? 4 + count * 4 <= mps : 5 + count * 4 <= size;
    default:
        return false;
    }
}

uint16_t probe_execute(const uint8_t *request, uint16_t size, uint8_t *reply, uint16_t mps)
{
    if (!fits(request, size, mps)) {
        reply[0] = ID_DAP_Invalid;
        return 1;
    }
    uint16_t n = DAP_ProcessCommand(request, reply);
    if (request[0] == ID_DAP_Info) {
        if (request[1] == DAP_ID_PACKET_SIZE) {
            reply[2] = (uint8_t)mps;
            reply[3] = (uint8_t)(mps >> 8);
        } else if (request[1] == DAP_ID_CAPABILITIES) {
            reply[2] &= ~(1U << 4); // Single command, no atomic queue/execute.
        }
    }
    return n;
}
