/*
 * Copyright (c) 2026 OWNTECH TECHNOLOGIES
 *
 * SPDX-License-Identifier: LGPL-2.1
 */

/**
 * @file safety_clear_text.c
 * @brief The answer to a clear request (Core-staging#173). See safety_clear_text.h.
 */

#include <stdio.h>
#include <string.h>

#include "safety_clear_text.h"

int safety_clear_result_text(int rc, safety_clear_reason_t reason, const char *fault, char *buf, size_t size)
{
	if (buf == NULL || size == 0U) {
		return -1;
	}
	if (fault == NULL || fault[0] == '\0') {
		fault = "no fault";
	}
	if (rc == 0) {
		return snprintf(buf, size, "%s", strcmp(fault, "no fault") == 0 ? "no fault to clear" : "cleared");
	}
	switch (reason) {
	case SAFETY_CLEAR_OUTPUTS_ON:
		return snprintf(buf, size, "refused: a PWM output is still enabled; turn the PWM off, then clear");
	case SAFETY_CLEAR_LIMIT_EXCEEDED:
		return snprintf(buf, size, "refused: the cause is still there (%s); bring it back inside its limit, "
				"then clear", fault);
	case SAFETY_CLEAR_REBOOT_REQUIRED:
		return snprintf(buf, size, "refused until a reboot (%s): reset or power-cycle the board", fault);
	default:
		return snprintf(buf, size, "refused (%d)", rc);
	}
}
