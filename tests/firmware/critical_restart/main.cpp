/*
 * SPDX-License-Identifier: LGPL-2.1
 * Copyright (c) 2026 OWNTECH TECHNOLOGIES
 *
 * @file main.cpp
 * @brief L0-CTR test firmware: the critical task is stopped, then defined again and restarted, on TIM6 or HRTIM.
 *
 * The HRTIM is set to 200 kHz and unit A initialised (master timer running, no output started). The host writes
 * req_cmd, req_source and req_period_us, then req_seq, over SWD; the background task runs the command
 * (createCritical, startCritical, stopCritical), stores the return code and acknowledges with ack_seq. The
 * critical task counts its runs. The background task stamps runs and uptime every 10 ms: the host derives the
 * period on-chip, and a stamp that stops moving means the board halted (a fatal error).
 */
#include <stdint.h>
#include <zephyr/kernel.h>

#include "SpinAPI.h"
#include "TaskAPI.h"

static constexpr uint32_t REPORT_MAGIC = 0x43545231U; /* "CTR1" */
static constexpr uint32_t REPORT_LAYOUT = 1U;
static constexpr uint32_t PWM_FREQUENCY_HZ = 200000U;

enum : uint32_t { CMD_CREATE = 1U, CMD_START = 2U, CMD_STOP = 3U };

struct ctr_report_t {
	uint32_t magic;
	uint32_t layout;
	uint32_t req_cmd;        /* host: 1 = createCritical, 2 = startCritical, 3 = stopCritical */
	uint32_t req_source;     /* host: 0 = source_hrtim, 1 = source_tim6 */
	uint32_t req_period_us;  /* host */
	uint32_t req_seq;        /* host: incremented after the request is written */
	uint32_t ack_seq;        /* firmware: req_seq once handled */
	int32_t rc;              /* firmware: createCritical() return code (0 for start and stop) */
	uint32_t runs;           /* critical task runs */
	uint32_t stamp_runs;     /* runs at the last stamp */
	uint32_t stamp_ms;       /* k_uptime_get_32() at the last stamp */
};

__attribute__((used)) volatile ctr_report_t g_ctr_report;

void critical_task()
{
	g_ctr_report.runs = g_ctr_report.runs + 1U;
}

void loop_background_task()
{
	if (g_ctr_report.req_seq != g_ctr_report.ack_seq) {
		int32_t rc = 0;
		switch (g_ctr_report.req_cmd) {
		case CMD_CREATE: {
			scheduling_interrupt_source_t src =
				g_ctr_report.req_source == 1U ? source_tim6 : source_hrtim;
			rc = task.createCritical(critical_task, g_ctr_report.req_period_us, src);
			break;
		}
		case CMD_START:
			task.startCritical(false);
			break;
		case CMD_STOP:
			task.stopCritical();
			break;
		default:
			rc = -2;
			break;
		}
		g_ctr_report.rc = rc;
		g_ctr_report.ack_seq = g_ctr_report.req_seq;
	}
	g_ctr_report.stamp_runs = g_ctr_report.runs;
	g_ctr_report.stamp_ms = k_uptime_get_32();
	task.suspendBackgroundMs(10);
}

int main(void)
{
	g_ctr_report.layout = REPORT_LAYOUT;
	g_ctr_report.req_seq = 0U;
	g_ctr_report.ack_seq = 0U;
	g_ctr_report.rc = 0;
	g_ctr_report.runs = 0U;
	spin.pwm.setFrequency(PWM_FREQUENCY_HZ);
	spin.pwm.initUnit(PWMA);
	g_ctr_report.magic = REPORT_MAGIC;
	uint32_t background = task.createBackground(loop_background_task);
	task.startBackground(background);
	return 0;
}
