/*
 * Copyright (c) 2026 OWNTECH TECHNOLOGIES
 *
 * SPDX-License-Identifier: LGPL-2.1
 */

/**
 * @file safety_clear_text.h
 * @brief The answer to a clear request, as a sentence for the person who asked
 *        (Core-staging#173). No Zephyr dependency: built on the host by L0-SCL.
 */

#ifndef SAFETY_CLEAR_TEXT_H_
#define SAFETY_CLEAR_TEXT_H_

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Why the last clearFault() was refused. */
typedef enum {
	SAFETY_CLEAR_DONE = 0,          /**< cleared, or nothing to clear */
	SAFETY_CLEAR_OUTPUTS_ON,        /**< a PWM output is still enabled (-1) */
	SAFETY_CLEAR_LIMIT_EXCEEDED,    /**< a limit is still exceeded (-1) */
	SAFETY_CLEAR_REBOOT_REQUIRED,   /**< only a reboot clears it (-2) */
} safety_clear_reason_t;

/**
 * @brief Writes the answer to a clear request into buf:
 *        - rc 0: "cleared" ("no fault to clear" when fault is "no fault");
 *        - SAFETY_CLEAR_OUTPUTS_ON: "refused: a PWM output is still enabled; turn the PWM off, then clear";
 *        - SAFETY_CLEAR_LIMIT_EXCEEDED: "refused: the cause is still there (<fault>); bring it back
 *          inside its limit, then clear";
 *        - SAFETY_CLEAR_REBOOT_REQUIRED: "refused until a reboot (<fault>): reset or power-cycle the board".
 * @param rc     clearFault()'s return code
 * @param reason why it was refused (ignored when rc is 0)
 * @param fault  the latched fault's text before the request (safety.getFaultDescription()), may be NULL
 * @return the text length (as snprintf), or -1 when buf is NULL or size is 0.
 */
int safety_clear_result_text(int rc, safety_clear_reason_t reason, const char *fault, char *buf, size_t size);

#ifdef __cplusplus
}
#endif

#endif /* SAFETY_CLEAR_TEXT_H_ */
