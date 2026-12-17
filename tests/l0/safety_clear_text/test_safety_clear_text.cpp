/*
 * Copyright (c) 2026 OWNTECH TECHNOLOGIES
 *
 * SPDX-License-Identifier: LGPL-2.1
 */

/**
 * @file test_safety_clear_text.cpp
 * @brief L0-SCL: the answer to a clear request over ThingSet (Core-staging#173), on the host.
 *
 * Expected texts come from safety_clear_text.h, never from the implementation.
 */

#include <cstring>
#include <string>

#include "check.h"
#include "safety_clear_text.h"

static const char *TRIP = "hardware trip: I1_LOW high limit (COMP1->FLT4); clear: PWM off, clearFault()";

static std::string answer(int rc, safety_clear_reason_t reason, const char *fault, size_t size = 200)
{
    char buf[256];
    std::memset(buf, 'Z', sizeof buf);
    int n = safety_clear_result_text(rc, reason, fault, buf, size);
    return n < 0 ? std::string("<-1>") : std::string(buf);
}

static bool has(const std::string &s, const char *part) { return s.find(part) != std::string::npos; }

int main()
{
    {
        tc::Criterion c("L0-SCL-01", "a clear that worked: \"cleared\"; with nothing latched: \"no fault to clear\"");
        std::string a = answer(0, SAFETY_CLEAR_DONE, TRIP), b = answer(0, SAFETY_CLEAR_DONE, "no fault");
        c.check("rc 0 with a fault: cleared", a == "cleared");
        c.check("rc 0 with no fault: no fault to clear", b == "no fault to clear");
        c.check("rc 0, NULL fault: no fault to clear", answer(0, SAFETY_CLEAR_DONE, nullptr) == "no fault to clear");
    }
    {
        tc::Criterion c("L0-SCL-02", "refused with a PWM output enabled (-1): says to turn the PWM off first");
        std::string a = answer(-1, SAFETY_CLEAR_OUTPUTS_ON, TRIP);
        c.check("starts with refused", a.rfind("refused:", 0) == 0);
        c.check("names the PWM", has(a, "PWM output is still enabled"));
        c.check("says what to do", has(a, "turn the PWM off, then clear"));
    }
    {
        tc::Criterion c("L0-SCL-03", "refused with the cause still there (-1): gives the latched fault's text");
        std::string a = answer(-1, SAFETY_CLEAR_LIMIT_EXCEEDED, TRIP);
        c.check("starts with refused", a.rfind("refused:", 0) == 0);
        c.check("cause still there", has(a, "the cause is still there"));
        c.check("the fault's sentence", has(a, "I1_LOW high limit (COMP1->FLT4)"));
        c.check("says what to do", has(a, "bring it back inside its limit, then clear"));
    }
    {
        tc::Criterion c("L0-SCL-04", "refused until a reboot (-2): says a reset or power cycle clears it");
        std::string a = answer(-2, SAFETY_CLEAR_REBOOT_REQUIRED, "watchdog: the control task stopped");
        c.check("refused until a reboot", a.rfind("refused until a reboot", 0) == 0);
        c.check("the fault's sentence", has(a, "watchdog: the control task stopped"));
        c.check("reset or power-cycle", has(a, "reset or power-cycle the board"));
    }
    {
        tc::Criterion c("L0-SCL-05", "a small buffer is never overrun and stays a terminated string; no buffer gives -1");
        char buf[16];
        std::memset(buf, 'Z', sizeof buf);
        int n = safety_clear_result_text(-1, SAFETY_CLEAR_LIMIT_EXCEEDED, TRIP, buf, 10);
        c.check("terminated within 10 bytes", std::memchr(buf, '\0', 10) != nullptr && std::strlen(buf) == 9);
        c.check("bytes after it untouched", buf[10] == 'Z' && buf[15] == 'Z');
        c.check("returns the full length", n > 60);
        c.check("NULL buffer: -1", safety_clear_result_text(0, SAFETY_CLEAR_DONE, TRIP, nullptr, 10) == -1);
        c.check("size 0: -1", safety_clear_result_text(0, SAFETY_CLEAR_DONE, TRIP, buf, 0) == -1);
    }
    return tc::finish();
}
