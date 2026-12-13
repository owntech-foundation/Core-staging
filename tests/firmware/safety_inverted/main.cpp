/*
 * Copyright (c) 2026-present LAAS-CNRS
 *
 * SPDX-License-Identifier: LGPL-2.1
 */

/**
 * @file main.cpp
 * @brief Safety test firmware for a sensor whose counts fall as the value rises (ADR 0009 amended 2026-11-26,
 *        issue luizvilla/Core#43).
 *
 * Bare Spin with the Twist 1.4.1 devicetree and app.overlay: I1_LOW (PA1, COMP1 -> FLT4) has gain -0.005 and
 * offset +10, its comparator on the LOW bound (-7 A = 3400 counts, non-inverted); I2_LOW keeps the Twist scaling.
 * Driven over SWD by tests/l0/safety_inverted/run.py (same protocol as tests/firmware/safety_comparator).
 * A trip is provoked by stepping PA1 to 3.3 V from the firmware (4095 counts = -10.475 A, below -7 A): test code
 * only, never done by the Safety API. Never flash it on a powered board.
 */

#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/irq.h>
#include <soc.h>

#include "SpinAPI.h"
#include "TaskAPI.h"
#include "ShieldAPI.h"
#include "SafetyAPI.h"
#include "safety_supervision.h"
#include "safety_trips.h"

#define REPORT_MAGIC  0x31564E49U  /* "INV1" */
#define N_RESULTS     16U

enum : uint32_t { CASE_CLEAR = 0, CASE_CONFIG = 1, CASE_TRIP_LOW = 2, CASE_TIGHTEN = 3 };

enum {
	R_ARMED = 0,     /* b0 armed, b8-13 armed fault inputs, b16-23 comparator trips allocated */
	R_CSR = 1,       /* COMP1 CSR (I1_LOW) */
	R_DAC = 2,       /* DAC3 DOR1 (I1_LOW threshold) */
	R_FLTINR1 = 3,   /* FLT4 fields in bits 24-31 */
	R_TRIP = 4,      /* b0 FLT4 flag on the step up, b1 latched TRIP, b2 PWM refused, b3 clear refused while
			  * beyond, b4 clear accepted once back, b5 PWM back; b16-21 tripped fault inputs */
	R_TIGHTEN = 5,   /* b0-7 rc of (-5, 11) as uint8, b8-15 rc of (-6, 11), b16-27 DAC code after */
	R_CORE_HZ = 6,
};

struct report_t {
	uint32_t magic, layout, boot_count, ack, busy, latched_at_boot, pending;
	uint32_t results[N_RESULTS];
};

extern "C" {
__attribute__((used)) volatile report_t g_safety_inv_report;
__attribute__((used)) volatile uint32_t g_safety_inv_cmd;
}

static const hrtim_tu_number_t units[] = {PWMA, PWMC, PWMD, PWME, PWMF};

static void result_set(uint32_t i, uint32_t v)
{
	g_safety_inv_report.results[i] = v;
}

static bool outputs_enabled(void)
{
	return (HRTIM1->sCommonRegs.OENR & 0xFFFU) != 0U;
}

static void pwm_start_all(void)
{
	static bool init;
	if (!init) {
		spin.pwm.initFixedFrequency(200000);
		for (auto u : units) {
			spin.pwm.initUnit(u);
			spin.pwm.setDutyCycle(u, 0.5);
		}
		init = true;
	}
	for (auto u : units) {
		spin.pwm.startDualOutput(u);
	}
}

static void pwm_stop_all(void)
{
	for (auto u : units) {
		spin.pwm.stopDualOutput(u);
	}
}

/* Sensor pin helpers (test only). */
static void pin_analog(GPIO_TypeDef *g, uint32_t pin)
{
	g->MODER |= 3U << (2U * pin);
}

static void pin_drive(GPIO_TypeDef *g, uint32_t pin, bool high)
{
	g->BSRR = high ? (1U << pin) : (1U << (pin + 16U));
	g->MODER = (g->MODER & ~(3U << (2U * pin))) | (1U << (2U * pin));
}

static void pin_discharge(GPIO_TypeDef *g, uint32_t pin)
{
	pin_drive(g, pin, false);
	k_busy_wait(20);
	pin_analog(g, pin);
	k_busy_wait(20);
}

static bool flt4_flag(void)
{
	return (HRTIM1->sCommonRegs.ISR & (HRTIM_ISR_FLT1 << 3)) != 0U;
}

static void case_config(void)
{
	pin_discharge(GPIOA, 1);
	pin_discharge(GPIOC, 1);
	pwm_start_all();   /* arms CPU supervision, the comparator trips and (data start) the watchdogs */
	pwm_stop_all();
	result_set(R_ARMED, (safety_trips_armed() ? 1U : 0U) | (safety_trips_flt_mask() << 8)
			    | ((uint32_t)safety_trips_count() << 16));
	result_set(R_CSR, COMP1->CSR);
	result_set(R_DAC, DAC3->DOR1);
	result_set(R_FLTINR1, HRTIM1->sCommonRegs.FLTINR1);
	result_set(R_CORE_HZ, SystemCoreClock);
}

/* The value falls below the low limit: the counts RISE past 3400, the non-inverted comparator trips. */
static void case_trip_low(void)
{
	uint32_t v = 0U;
	pin_discharge(GPIOA, 1);
	pwm_start_all();
	k_msleep(5);
	irq_disable(HRTIM1_FLT_IRQn);   /* see the flag before the fault interrupt clears it */
	pin_drive(GPIOA, 1, true);
	for (uint32_t i = 0; i < 20000U && !(v & 1U); i++) {
		if (flt4_flag()) {
			v |= 1U;
		}
	}
	irq_enable(HRTIM1_FLT_IRQn);
	k_msleep(2);
	if (safety_supervision_get_fault() == SAFETY_FAULT_TRIP) {
		v |= 2U;
	}
	v |= (safety_trips_tripped() & 0x3FU) << 16;
	pwm_start_all();
	if (!outputs_enabled()) {
		v |= 4U;
	}
	if (safety.clearFault() != 0) {   /* PA1 still driven high: beyond the limit */
		v |= 8U;
	}
	pin_discharge(GPIOA, 1);
	k_msleep(2);
	if (safety.clearFault() == 0) {
		v |= 16U;
	}
	pwm_start_all();
	if (outputs_enabled()) {
		v |= 32U;
	}
	pwm_stop_all();
	result_set(R_TRIP, v);
}

/* Tighten-only on an inverted sensor, low bound: a higher low limit is tighter, and it is a LOWER code.
 *   -5 A -> (10 - (-5)) / 0.005 = 3000 counts: tighter than 3400, accepted
 *   -6 A -> (10 - (-6)) / 0.005 = 3200 counts: looser than 3000, refused (-1), DAC stays 3000
 * The high bound (11 A) has no comparator trip: setTripThreshold() ignores its -4. */
static void case_tighten(void)
{
	int rc1 = safety.setTripThreshold(I1_LOW, -5.0f, 11.0f);
	int rc2 = safety.setTripThreshold(I1_LOW, -6.0f, 11.0f);
	int code = safety_trips_dac_code(0);
	result_set(R_TIGHTEN, ((uint32_t)(uint8_t)rc1) | ((uint32_t)(uint8_t)rc2 << 8) | ((uint32_t)code << 16));
}

int main(void)
{
	g_safety_inv_report.layout = 1U;
	g_safety_inv_report.latched_at_boot = (uint32_t)safety_supervision_get_fault();
	g_safety_inv_report.magic = REPORT_MAGIC;
	uint32_t last = 0U;
	g_safety_inv_cmd = 0xFFU;

	for (;;) {
		uint32_t cmd = g_safety_inv_cmd, seq = cmd >> 8, c = cmd & 0xFFU;
		if (seq != last && seq != 0U) {
			last = seq;
			g_safety_inv_report.busy = seq;
			switch (c) {
			case CASE_CLEAR:
				for (uint32_t i = 0; i < N_RESULTS; i++) {
					result_set(i, 0U);
				}
				pin_discharge(GPIOA, 1);
				pin_discharge(GPIOC, 1);
				(void)safety.clearFault();
				break;
			case CASE_CONFIG: case_config(); break;
			case CASE_TRIP_LOW: case_trip_low(); break;
			case CASE_TIGHTEN: case_tighten(); break;
			default: break;
			}
			g_safety_inv_report.busy = 0U;
			g_safety_inv_report.ack = seq;
		}
		k_msleep(10);
	}
	return 0;
}
