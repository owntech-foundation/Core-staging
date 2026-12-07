/*
 * SPDX-License-Identifier: LGPL-2.1
 * Copyright (c) 2026 OWNTECH TECHNOLOGIES
 *
 * @file main.cpp
 * @brief L0-IDP test firmware: spin.pwm.setFrequency() while a critical task with data dispatch runs
 *        (Core-staging#100, L0 interdependency scope).
 *
 * HRTIM at 200 kHz, PWMA running (duty 0.5, PA8/PA9 toggle: only the SPOC MUX sees them), ADC2 triggered once per PWM
 * period on pin 35 (PC4, ADC2 IN5, one channel). The host writes a request over SWD (req_kind, req_source,
 * req_period_us, req_freq_hz, then req_seq):
 *  - kind 1, start: createCritical(req_period_us, req_source), then startCritical(true): the scheduler dispatches
 *    the ADC data before each run;
 *  - kind 2, frequency: spin.pwm.setFrequency(req_freq_hz) while the task runs.
 * The critical task fetches pin 35 every run: the values it gets are the conversions dispatched since its last
 * run. The host compares runs and values with uptime: the task period, and the values per run against the
 * conversions one task period holds at the PWM frequency.
 * One critical task per boot: the host resets the CUT between cases.
 * Only on a bare Spin such as the SPOC CUT: it starts PWMA's outputs.
 */
#include <stdint.h>
#include <zephyr/kernel.h>

#include "SpinAPI.h"
#include "TaskAPI.h"

static constexpr uint32_t REPORT_MAGIC = 0x49445031U; /* "IDP1" */
static constexpr uint32_t REPORT_LAYOUT = 1U;
static constexpr uint32_t PWM_FREQUENCY_HZ = 200000U;
static constexpr uint8_t ADC_PIN = 35U;

struct idp_report_t {
	uint32_t magic;
	uint32_t layout;
	uint32_t req_kind;      /* host: 1 start the critical task, 2 setFrequency */
	uint32_t req_source;    /* host: 0 = source_hrtim, 1 = source_tim6 */
	uint32_t req_period_us; /* host */
	uint32_t req_freq_hz;   /* host */
	uint32_t req_seq;       /* host: incremented after the request is written */
	uint32_t ack_seq;       /* firmware: req_seq once handled */
	int32_t rc;             /* firmware: createCritical() return code */
	uint32_t runs;          /* critical task runs */
	uint32_t fetched;       /* pin 35 values fetched in total */
	uint32_t empty_runs;    /* runs that got no value */
	uint32_t stamp_runs;    /* runs at the last stamp (background) */
	uint32_t stamp_fetched; /* fetched at the last stamp */
	uint32_t stamp_ms;      /* k_uptime_get_32() at the last stamp */
};

__attribute__((used)) volatile idp_report_t g_idp_report;

/* A TIM6 critical task is a zero-latency interrupt: no kernel call here; the background task stamps uptime. */
void critical_task()
{
	uint32_t n = 0;
	spin.data.getRawValues(ADC_PIN, n);
	g_idp_report.fetched = g_idp_report.fetched + n;
	if (n == 0U) {
		g_idp_report.empty_runs = g_idp_report.empty_runs + 1U;
	}
	g_idp_report.runs = g_idp_report.runs + 1U;
}

static void handle(uint32_t kind)
{
	if (kind == 1U) {
		scheduling_interrupt_source_t src = g_idp_report.req_source == 1U ? source_tim6 : source_hrtim;
		g_idp_report.rc = task.createCritical(critical_task, g_idp_report.req_period_us, src);
		if (g_idp_report.rc == 0) {
			task.startCritical(true);
		}
	} else if (kind == 2U) {
		spin.pwm.setFrequency(g_idp_report.req_freq_hz);
	}
}

void loop_background_task()
{
	if (g_idp_report.req_seq != g_idp_report.ack_seq) {
		handle(g_idp_report.req_kind);
		g_idp_report.ack_seq = g_idp_report.req_seq;
	}
	/* Read runs and fetched together: the critical task can preempt between the two reads, by one run. */
	g_idp_report.stamp_runs = g_idp_report.runs;
	g_idp_report.stamp_fetched = g_idp_report.fetched;
	g_idp_report.stamp_ms = k_uptime_get_32();
	task.suspendBackgroundMs(10);
}

int main(void)
{
	g_idp_report.layout = REPORT_LAYOUT;
	g_idp_report.req_seq = 0U;
	g_idp_report.ack_seq = 0U;
	g_idp_report.rc = 0;
	g_idp_report.runs = 0U;
	g_idp_report.fetched = 0U;
	g_idp_report.empty_runs = 0U;
	spin.pwm.setFrequency(PWM_FREQUENCY_HZ);
	spin.pwm.initUnit(PWMA);
	spin.pwm.setDutyCycle(PWMA, 0.5);
	spin.pwm.startDualOutput(PWMA);
	spin.pwm.setAdcDecimation(PWMA, 1);
	spin.pwm.setAdcTrigger(PWMA, ADC_2);
	spin.pwm.enableAdcTrigger(PWMA);
	spin.pwm.setAdcTriggerInstant(PWMA, 0.06);
	spin.data.configureTriggerSource(ADC_2, TRIG_PWM);
	spin.data.configureDiscontinuousMode(ADC_2, 1);
	spin.data.enableAcquisition(ADC_PIN, ADC_2);
	g_idp_report.magic = REPORT_MAGIC;
	uint32_t background = task.createBackground(loop_background_task);
	task.startBackground(background);
	return 0;
}
