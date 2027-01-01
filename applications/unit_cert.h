// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stddef.h>
#include <stdint.h>

// Copy a bounded, printable envelope only. Authentication belongs to the verifier.
void unit_cert_reply(const uint8_t *sector, size_t length, const char *args, char *reply, size_t size);
