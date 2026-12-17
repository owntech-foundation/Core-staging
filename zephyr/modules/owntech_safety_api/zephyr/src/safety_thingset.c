/*
 * Copyright (c) 2026 OWNTECH TECHNOLOGIES
 *
 * SPDX-License-Identifier: LGPL-2.1
 */

/**
 * @file safety_thingset.c
 * @brief The latched fault over ThingSet (Core-staging#173): a computer-side
 *        tool reads why the PWM stays off and asks to clear it, so a student
 *        never has to power-cycle the board. Built with CONFIG_OWNTECH_SAFETY_THINGSET.
 *
 *   ?Safety                         {"rFault": "...", "rClearRefusedUntilReboot": false, "rClearResult": "..."}
 *   !Safety/xClearFault             clearFault()'s return code: 0 cleared, -1 refused, -2 reboot only;
 *                                   rClearResult then says why, in words (safety_clear_text.h)
 *
 * The console message stays as it is.
 */

#include <zephyr/kernel.h>
#include <thingset.h>
#include <thingset/sdk.h>

#include "safety_supervision.h"
#include "safety_clear_text.h"

#define ID_SAFETY               0x5F
#define ID_SAFETY_FAULT         0x5F01
#define ID_SAFETY_REBOOT        0x5F02
#define ID_SAFETY_CLEAR         0x5F03
#define ID_SAFETY_CLEAR_RESULT  0x5F04

static char fault_text[128] = "no fault";
static bool clear_refused_until_reboot;
static char clear_result[200] = "";

static void refresh(void)
{
	safety_supervision_describe(fault_text, sizeof(fault_text));
	clear_refused_until_reboot = safety_supervision_reboot_required();
}

static void safety_group_cb(enum thingset_callback_reason reason)
{
	if (reason == THINGSET_CALLBACK_PRE_READ) {
		refresh();
	}
}

static int32_t clear_fault_fn(void)
{
	char before[sizeof(fault_text)];

	safety_supervision_describe(before, sizeof(before));
	int rc = safety_supervision_clear_fault();
	safety_clear_result_text(rc, safety_supervision_clear_reason(), before, clear_result, sizeof(clear_result));
	refresh();
	return rc;
}

THINGSET_ADD_GROUP(TS_ID_ROOT, ID_SAFETY, "Safety", &safety_group_cb);
THINGSET_ADD_ITEM_STRING(ID_SAFETY, ID_SAFETY_FAULT, "rFault", fault_text, sizeof(fault_text),
			 THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_BOOL(ID_SAFETY, ID_SAFETY_REBOOT, "rClearRefusedUntilReboot", &clear_refused_until_reboot,
		       THINGSET_ANY_R, 0);
THINGSET_ADD_FN_INT32(ID_SAFETY, ID_SAFETY_CLEAR, "xClearFault", &clear_fault_fn, THINGSET_ANY_RW);
THINGSET_ADD_ITEM_STRING(ID_SAFETY, ID_SAFETY_CLEAR_RESULT, "rClearResult", clear_result, sizeof(clear_result),
			 THINGSET_ANY_R, 0);
