// SPDX-License-Identifier: Apache-2.0
#pragma once

// Clang checks the Thumb constraints even in the unused inline delay.
// Select the reference's C fallback only while parsing DAP.h.
#ifdef __clang__
#define __CC_ARM
#endif
#include "DAP.h"
#ifdef __clang__
#undef __CC_ARM
#endif
