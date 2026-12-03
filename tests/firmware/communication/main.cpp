/*
 * SPDX-License-Identifier: LGPL-2.1
 * Copyright (c) 2026 OWNTECH TECHNOLOGIES
 *
 * @file main.cpp
 * @brief L0-COM test firmware: the Communication module of the API regression suite (Core-staging#43, decision #35):
 *        communication.rs485, communication.analog and communication.sync. communication.can is a documented gap.
 *
 * A step executor over the API, the pattern of tests/firmware/pwm and io: the host (tests/l0/target_communication/
 * run.py) writes the arguments into g_com_args, then (sequence << 8) | step into g_com_cmd, over SWD; the background
 * task runs the step and acknowledges. No test logic here: the host judges from the registers it reads itself, the
 * return values and the scope.
 *
 * The RS485 reception callback runs in a zero-latency interrupt (DMA1 channel 7): it only counts.
 *
 * Drives USART3 on PC10/PB14, DAC2 on PA6, HRTIM SCOUT on PB1; starts the HRTIM counters, no PWM output. A bare Spin
 * only (SPOC CUT), never mounted on a power stage.
 */
#include <stdint.h>
#include <string.h>
#include <soc.h>
#include <stm32_ll_gpio.h>
#include <zephyr/kernel.h>

#include "CommunicationAPI.h"
#include "SpinAPI.h"
#include "TaskAPI.h"

static constexpr uint32_t REPORT_MAGIC = 0x434F4D31U; /* "COM1" */
static constexpr uint32_t REPORT_LAYOUT = 1U;
static constexpr uint32_t N_RET = 8U;
static constexpr uint32_t BOOT_MAGIC = 0x424F4F54U;
static constexpr uint32_t N_BUF = 8U; /* RS485 frame, bytes */

/* Steps: the host's tests/l0/target_communication/run.py holds the same numbers (STEP). */
enum step_t : uint32_t {
	S_NONE = 0,
	S_RS_CONFIG = 1,     /* a0 rs485_speed_t 0..3, 255: default argument */
	S_RS_CUSTOM = 2,     /* a0 baud, a1 oversampling by 8 */
	S_RS_FILL = 3,       /* a0, a1: the 8 bytes to transmit, little endian; clears the reception buffer */
	S_RS_TX = 4,         /* startTransmission */
	S_RS_ON = 5,
	S_RS_OFF = 6,
	S_RS_READ = 7,       /* ret0, ret1 reception buffer; ret2 callbacks */
	S_AN_INIT = 20,
	S_AN_SET = 21,       /* a0 level */
	S_AN_START = 22,     /* spin.data.start() */
	S_AN_GET = 23,       /* a0 triggers: ret0 getAnalogCommValue (float bits) */
	S_SY_PWM = 30,       /* initFixedFrequency(a0), initUnit(PWMA): counters only, no output started */
	S_SY_MASTER = 31,
	S_SY_PIN = 32,       /* PB1 to its alternate function, as a user's task does after initMaster() */
	S_SY_SLAVE = 33,
	S_NOP = 40,
};

struct com_report_t {
	uint32_t magic;
	uint32_t layout;
	uint32_t boot_count;
	uint32_t ack;        /* sequence of the last step done */
	uint32_t busy;       /* 1 while a step runs */
	uint32_t step;       /* last step run */
	uint32_t err;        /* 1: unknown step or argument out of range */
	uint32_t cycles;     /* DWT cycles of the step */
	uint32_t ret[N_RET];
	uint32_t stamp_ms;   /* k_uptime_get_32() of the background task (alive) */
};

__attribute__((used)) volatile com_report_t g_com_report;
__attribute__((used)) volatile uint32_t g_com_cmd;
__attribute__((used)) volatile uint32_t g_com_args[4];
/* DMA buffers: their addresses are checked against the DMA registers */
__attribute__((used)) volatile uint8_t g_com_tx[N_BUF];
__attribute__((used)) volatile uint8_t g_com_rx[N_BUF];
static volatile uint32_t rx_callbacks;
static __noinit uint32_t boot_magic;
static __noinit uint32_t boot_count;

static void rs485_received()
{
	rx_callbacks = rx_callbacks + 1U;
}

static uint32_t f2u(float32_t f)
{
	uint32_t u;
	memcpy(&u, &f, sizeof(u));
	return u;
}

static uint32_t word_of(const volatile uint8_t *p)
{
	return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static bool run_step(uint32_t step, const uint32_t *a)
{
	volatile uint32_t *r = g_com_report.ret;
	uint8_t *tx = (uint8_t *)g_com_tx;
	uint8_t *rx = (uint8_t *)g_com_rx;
	uint32_t t0 = DWT->CYCCNT;

	switch (step) {
	case S_RS_CONFIG:
		if (a[0] == 255U) {
			communication.rs485.configure(tx, rx, N_BUF, rs485_received);
		} else if (a[0] <= (uint32_t)SPEED_20M) {
			communication.rs485.configure(tx, rx, N_BUF, rs485_received, (rs485_speed_t)a[0]);
		} else {
			return false;
		}
		break;
	case S_RS_CUSTOM:
		communication.rs485.configureCustom(tx, rx, N_BUF, rs485_received, a[0], a[1] != 0U);
		break;
	case S_RS_FILL:
		for (uint32_t k = 0; k < N_BUF; k++) {
			g_com_tx[k] = (uint8_t)(a[k / 4U] >> (8U * (k % 4U)));
			g_com_rx[k] = 0U;
		}
		break;
	case S_RS_TX:
		communication.rs485.startTransmission();
		break;
	case S_RS_ON:
		communication.rs485.turnOnCommunication();
		break;
	case S_RS_OFF:
		communication.rs485.turnOffCommunication();
		break;
	case S_RS_READ:
		r[0] = word_of(&g_com_rx[0]);
		r[1] = word_of(&g_com_rx[4]);
		r[2] = rx_callbacks;
		break;
	case S_AN_INIT:
		communication.analog.init();
		break;
	case S_AN_SET:
		communication.analog.setAnalogCommValue(a[0]);
		break;
	case S_AN_START:
		r[0] = (uint32_t)(int32_t)spin.data.start();
		break;
	case S_AN_GET:
		for (uint32_t k = 0; k < a[0]; k++) {
			spin.data.triggerAcquisition(ADC_2);
			k_busy_wait(50);
		}
		r[0] = f2u(communication.analog.getAnalogCommValue());
		break;
	case S_SY_PWM:
		spin.pwm.initFixedFrequency(a[0]);
		spin.pwm.initUnit(PWMA);
		break;
	case S_SY_MASTER:
		communication.sync.initMaster();
		break;
	case S_SY_PIN:
		LL_GPIO_SetPinMode(GPIOB, LL_GPIO_PIN_1, LL_GPIO_MODE_ALTERNATE);
		break;
	case S_SY_SLAVE:
		communication.sync.initSlave();
		break;
	case S_NOP:
		break;
	default:
		return false;
	}
	g_com_report.cycles = DWT->CYCCNT - t0;
	return true;
}

void loop_background_task()
{
	uint32_t cmd = g_com_cmd;
	uint32_t seq = cmd >> 8;
	if (seq != 0U && seq != g_com_report.ack) {
		uint32_t a[4] = {g_com_args[0], g_com_args[1], g_com_args[2], g_com_args[3]};
		g_com_report.busy = 1U;
		g_com_report.step = cmd & 0xFFU;
		bool ok = run_step(cmd & 0xFFU, a);
		g_com_report.err = ok ? 0U : 1U;
		g_com_report.ack = seq;
		g_com_report.busy = 0U;
	}
	g_com_report.stamp_ms = k_uptime_get_32();
	task.suspendBackgroundMs(5);
}

int main(void)
{
	if (boot_magic != BOOT_MAGIC) {
		boot_magic = BOOT_MAGIC;
		boot_count = 0U;
	}
	boot_count = boot_count + 1U;
	g_com_report.layout = REPORT_LAYOUT;
	g_com_report.boot_count = boot_count;

	CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
	DWT->CYCCNT = 0U;
	DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;

	g_com_report.magic = REPORT_MAGIC;
	uint32_t background = task.createBackground(loop_background_task);
	task.startBackground(background);
	return 0;
}
