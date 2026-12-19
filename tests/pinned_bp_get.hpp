#pragma once

// Keep the pinned extractor output byte-for-byte intact. GCC warns about
// the unparenthesized subtraction in its bit mask even though '-' binds
// more tightly than '&'. Limit the exception to this one upstream function.
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wparentheses"
#endif
#include "pinned-bp-get.inc"
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC diagnostic pop
#endif
