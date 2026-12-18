/*
 * Copyright (c) 2026 OwnTech.
 *
 * SPDX-License-Identifier: LGPL-2.1
 */

/**
 * Core-Partner (Core-staging#169, ADR 0018): the firmware of the partner Spin,
 * the trusted second board stacked under the SPOC CUT. The host drives it over
 * a ThingSet shell on its USB port, as it drives Core-MUX.
 *
 * Rules:
 * - It drives no header pin until the host asks. At boot, and on Partner
 *   xRelease, every header pin goes to analog (high-Z, no pull), and every
 *   peripheral that the boot left on a pin (DAC outputs, LPUART1, USART3) is
 *   stopped. USB (PA11/PA12) and SWD (PA13/PA14) are kept.
 * - It uses registers (LL) and the Zephyr GPIO driver only, never a Core API
 *   that claims pins at init.
 *
 * ThingSet groups (w = write, r = read, x = execute on write true):
 * - Partner: rVersion, rBoot, xRelease, rNonAnalog (header pins not in analog
 *   mode: 0 after a release).
 * - Pin: wPort (0..3 = A..D), wPin (0..15), wMode (0 high-Z, 1 input, 2 input
 *   pull-up, 3 input pull-down, 4 output), wLevel, xApply, rLevel, rRc.
 * - Uart: USART3 on the RS485 pins, TX PC10, RX PC11, driver enable PB14 when
 *   wDe. wBaud, wDe, xStart, wTx (hex bytes, "55AA01"), xSend, rRxCount,
 *   rRx (last bytes, hex), rErrors, xClear, rRc.
 * - Sync: SCOUT-like pulses on PB1 (wPulseUs, wPeriodUs, wCount, xPulse) and
 *   rising edges counted on a SCIN pin (wScinPin: 2 = PB2, 6 = PB6), xArm,
 *   rEdges, rFirstUs / rLastUs (time of the first and last edge after xArm).
 *
 * Not in v1: FDCAN2 (PB5/PB6). Its Zephyr driver would claim the pins at boot;
 * it comes with the first CAN row (Core-staging#171).
 */

#include <stdio.h>
#include <string.h>

#include <zephyr/kernel.h>
#include <zephyr/irq.h>
#include <zephyr/drivers/gpio.h>
#include <soc.h>
#include <stm32g4xx_ll_bus.h>
#include <stm32g4xx_ll_gpio.h>
#include <stm32g4xx_ll_usart.h>

#include <thingset.h>
#include <thingset/sdk.h>

#define PARTNER_VERSION 1U

/* ---------------------------------------------------------------- pins */

static GPIO_TypeDef *const PORTS[4] = {GPIOA, GPIOB, GPIOC, GPIOD};

/* Header pins released to high-Z: all of ports A..D except USB (PA11, PA12) and
 * SWD (PA13, PA14). Port D has PD2 only on the STM32G474RE (LQFP64). */
static const uint16_t RELEASE_MASK[4] = {
	(uint16_t)~((1U << 11) | (1U << 12) | (1U << 13) | (1U << 14)),
	0xFFFFU,
	0xFFFFU,
	(uint16_t)(1U << 2),
};

/* Boot count in no-init RAM: it survives a reset, so the host sees a reboot.
 * The magic word tells a power-on (random RAM) from a reset. */
#define BOOT_MAGIC 0x50415254U  /* "PART" */
static __noinit uint32_t boot_magic;
static __noinit uint32_t boot_count_ni;
static uint32_t boot_count;
static uint32_t version = PARTNER_VERSION;
static bool release_req;
static uint8_t non_analog;

static void uart_stop(void);
static void sync_disarm(void);

static uint8_t count_non_analog(void)
{
	uint8_t n = 0;

	for (int p = 0; p < 4; p++) {
		for (int pin = 0; pin < 16; pin++) {
			if ((RELEASE_MASK[p] >> pin & 1U) &&
			    (PORTS[p]->MODER >> (2 * pin) & 3U) != 3U) {
				n++;
			}
		}
	}
	return n;
}

/**
 * Every header pin to analog with no pull, and the peripherals that the boot
 * leaves on pins stopped: the DAC output buffers (Core's DAC2 init, PA4/PA5/
 * PA6), LPUART1 (spin.dts, PA2/PA3), and what the host started (USART3, the
 * SCIN interrupt).
 */
static void release_all(void)
{
	sync_disarm();
	uart_stop();

	/* DAC1/DAC2 channel enables: a DAC output buffer drives its pin even in
	 * analog mode. */
	if (LL_AHB2_GRP1_IsEnabledClock(LL_AHB2_GRP1_PERIPH_DAC1)) {
		DAC1->CR &= ~(DAC_CR_EN1 | DAC_CR_EN2);
	}
	if (LL_AHB2_GRP1_IsEnabledClock(LL_AHB2_GRP1_PERIPH_DAC2)) {
		DAC2->CR &= ~DAC_CR_EN1;
	}
	if (LL_APB1_GRP2_IsEnabledClock(LL_APB1_GRP2_PERIPH_LPUART1)) {
		LPUART1->CR1 &= ~USART_CR1_UE;
	}

	for (int p = 0; p < 4; p++) {
		for (int pin = 0; pin < 16; pin++) {
			if (RELEASE_MASK[p] >> pin & 1U) {
				LL_GPIO_SetPinPull(PORTS[p], 1U << pin, LL_GPIO_PULL_NO);
				LL_GPIO_SetPinMode(PORTS[p], 1U << pin, LL_GPIO_MODE_ANALOG);
			}
		}
	}
	non_analog = count_non_analog();
}

static void partner_cb(enum thingset_callback_reason reason)
{
	if (reason == THINGSET_CALLBACK_PRE_READ) {
		non_analog = count_non_analog();
	} else if (reason == THINGSET_CALLBACK_POST_WRITE && release_req) {
		release_req = false;
		release_all();
	}
}

/* Pin: one pin set or read */
static uint8_t pin_port, pin_num, pin_mode;
static bool pin_level_w, pin_apply, pin_level_r;
static int8_t pin_rc;

static bool pin_valid(uint8_t port, uint8_t num)
{
	return port < 4U && num < 16U && (RELEASE_MASK[port] >> num & 1U);
}

static int8_t pin_apply_now(void)
{
	if (!pin_valid(pin_port, pin_num)) {
		return -1;  /* not a header pin (or USB/SWD) */
	}
	GPIO_TypeDef *g = PORTS[pin_port];
	uint32_t m = 1U << pin_num;

	switch (pin_mode) {
	case 0:
		LL_GPIO_SetPinPull(g, m, LL_GPIO_PULL_NO);
		LL_GPIO_SetPinMode(g, m, LL_GPIO_MODE_ANALOG);
		break;
	case 1:
	case 2:
	case 3: {
		static const uint32_t PULL[4] = {0, LL_GPIO_PULL_NO, LL_GPIO_PULL_UP,
						 LL_GPIO_PULL_DOWN};
		LL_GPIO_SetPinPull(g, m, PULL[pin_mode]);
		LL_GPIO_SetPinMode(g, m, LL_GPIO_MODE_INPUT);
		break;
	}
	case 4:
		/* Level first, so the pin never glitches to the other level */
		if (pin_level_w) {
			LL_GPIO_SetOutputPin(g, m);
		} else {
			LL_GPIO_ResetOutputPin(g, m);
		}
		LL_GPIO_SetPinOutputType(g, m, LL_GPIO_OUTPUT_PUSHPULL);
		LL_GPIO_SetPinSpeed(g, m, LL_GPIO_SPEED_FREQ_HIGH);
		LL_GPIO_SetPinPull(g, m, LL_GPIO_PULL_NO);
		LL_GPIO_SetPinMode(g, m, LL_GPIO_MODE_OUTPUT);
		break;
	default:
		return -2;  /* unknown mode */
	}
	return 0;
}

static void pin_cb(enum thingset_callback_reason reason)
{
	if (reason == THINGSET_CALLBACK_PRE_READ) {
		if (pin_valid(pin_port, pin_num)) {
			pin_level_r = LL_GPIO_IsInputPinSet(PORTS[pin_port], 1U << pin_num);
		}
	} else if (reason == THINGSET_CALLBACK_POST_WRITE && pin_apply) {
		pin_apply = false;
		pin_rc = pin_apply_now();
	}
}

/* ---------------------------------------------------------------- USART3 */

#define RX_KEEP 32U

static uint32_t uart_baud = 115200;
static bool uart_de, uart_start_req, uart_send_req, uart_clear_req, uart_on;
static char uart_tx_hex[2 * RX_KEEP + 1];
static char uart_rx_hex[2 * RX_KEEP + 1];
static volatile uint8_t rx_buf[RX_KEEP];
static volatile uint32_t rx_count, rx_errors;
static uint32_t rx_count_r, rx_errors_r;
static int8_t uart_rc;

static void usart3_isr(const void *arg)
{
	(void)arg;
	uint32_t isr = USART3->ISR;

	if (isr & (USART_ISR_ORE | USART_ISR_FE | USART_ISR_NE | USART_ISR_PE)) {
		rx_errors++;
		USART3->ICR = USART_ICR_ORECF | USART_ICR_FECF | USART_ICR_NECF | USART_ICR_PECF;
	}
	while (USART3->ISR & USART_ISR_RXNE) {
		uint8_t c = (uint8_t)USART3->RDR;
		rx_buf[rx_count % RX_KEEP] = c;
		rx_count++;
	}
}

static void af_pin(GPIO_TypeDef *g, uint32_t pin, uint32_t af)
{
	uint32_t m = 1U << pin;

	LL_GPIO_SetPinSpeed(g, m, LL_GPIO_SPEED_FREQ_VERY_HIGH);
	LL_GPIO_SetPinOutputType(g, m, LL_GPIO_OUTPUT_PUSHPULL);
	LL_GPIO_SetPinPull(g, m, LL_GPIO_PULL_NO);
	if (pin < 8U) {
		LL_GPIO_SetAFPin_0_7(g, m, af);
	} else {
		LL_GPIO_SetAFPin_8_15(g, m, af);
	}
	LL_GPIO_SetPinMode(g, m, LL_GPIO_MODE_ALTERNATE);
}

static void uart_stop(void)
{
	irq_disable(USART3_IRQn);
	if (LL_APB1_GRP1_IsEnabledClock(LL_APB1_GRP1_PERIPH_USART3)) {
		LL_USART_Disable(USART3);
	}
	uart_on = false;
}

static int8_t uart_start(void)
{
	if (uart_baud < 1200U || uart_baud > 10625000U) {
		return -1;
	}
	uart_stop();
	LL_APB1_GRP1_EnableClock(LL_APB1_GRP1_PERIPH_USART3);
	LL_APB1_GRP1_ForceReset(LL_APB1_GRP1_PERIPH_USART3);
	LL_APB1_GRP1_ReleaseReset(LL_APB1_GRP1_PERIPH_USART3);

	/* Kernel clock PCLK1 = 170 MHz (spin.dts); oversampling by 8 above
	 * 10 Mbit/s / 16, as Core's RS485 driver */
	uint32_t pclk = SystemCoreClock;
	bool over8 = uart_baud > pclk / 16U;
	uint32_t usartdiv = (over8 ? 2U * pclk : pclk) / uart_baud;
	USART3->CR1 = over8 ? USART_CR1_OVER8 : 0U;
	USART3->BRR = over8 ? ((usartdiv & 0xFFF0U) | ((usartdiv & 0xFU) >> 1)) : usartdiv;
	if (uart_de) {
		/* Driver enable on PB14 (DE), active high, as Rs485 configure() */
		USART3->CR3 = USART_CR3_DEM;
		USART3->CR1 |= (31U << USART_CR1_DEAT_Pos) | (31U << USART_CR1_DEDT_Pos);
		af_pin(GPIOB, 14, LL_GPIO_AF_7);
	}
	af_pin(GPIOC, 10, LL_GPIO_AF_7);
	af_pin(GPIOC, 11, LL_GPIO_AF_7);
	LL_GPIO_SetPinPull(GPIOC, LL_GPIO_PIN_11, LL_GPIO_PULL_UP);  /* idle high when unrouted */

	rx_count = 0;
	rx_errors = 0;
	USART3->CR1 |= USART_CR1_RXNEIE_RXFNEIE | USART_CR1_TE | USART_CR1_RE | USART_CR1_UE;
	irq_enable(USART3_IRQn);
	uart_on = true;
	return 0;
}

static int hex_nibble(char c)
{
	if (c >= '0' && c <= '9') return c - '0';
	if (c >= 'a' && c <= 'f') return c - 'a' + 10;
	if (c >= 'A' && c <= 'F') return c - 'A' + 10;
	return -1;
}

static int8_t uart_send(void)
{
	if (!uart_on) {
		return -1;
	}
	size_t n = strlen(uart_tx_hex);
	if (n % 2U) {
		return -2;
	}
	for (size_t i = 0; i < n; i += 2) {
		int hi = hex_nibble(uart_tx_hex[i]), lo = hex_nibble(uart_tx_hex[i + 1]);
		if (hi < 0 || lo < 0) {
			return -2;
		}
		uint32_t t0 = k_cycle_get_32();
		while (!(USART3->ISR & USART_ISR_TXE_TXFNF)) {
			if (k_cycle_get_32() - t0 > sys_clock_hw_cycles_per_sec() / 100U) {
				return -3;  /* 10 ms: transmitter stuck */
			}
		}
		USART3->TDR = (uint8_t)(hi << 4 | lo);
	}
	return 0;
}

static void uart_cb(enum thingset_callback_reason reason)
{
	if (reason == THINGSET_CALLBACK_PRE_READ) {
		unsigned int key = irq_lock();
		uint32_t n = rx_count;
		rx_count_r = n;
		rx_errors_r = rx_errors;
		uint32_t keep = n < RX_KEEP ? n : RX_KEEP;
		for (uint32_t i = 0; i < keep; i++) {
			snprintf(&uart_rx_hex[2 * i], 3, "%02X", rx_buf[(n - keep + i) % RX_KEEP]);
		}
		uart_rx_hex[2 * keep] = '\0';
		irq_unlock(key);
	} else if (reason == THINGSET_CALLBACK_POST_WRITE) {
		if (uart_start_req) {
			uart_start_req = false;
			uart_rc = uart_start();
		}
		if (uart_send_req) {
			uart_send_req = false;
			uart_rc = uart_send();
		}
		if (uart_clear_req) {
			uart_clear_req = false;
			rx_count = 0;
			rx_errors = 0;
		}
	}
}

/* ---------------------------------------------------------------- sync */

static const struct device *const gpiob = DEVICE_DT_GET(DT_NODELABEL(gpiob));
static struct gpio_callback scin_cb_data;
static uint32_t pulse_us = 1, period_us = 5, pulse_count = 1;
static uint8_t scin_pin = 6;
static bool pulse_req, arm_req, armed;
static volatile uint32_t edges, first_cyc, last_cyc;
static uint32_t arm_cyc, edges_r, first_us, last_us;
static int8_t sync_rc;

static void scin_isr(const struct device *dev, struct gpio_callback *cb, uint32_t pins)
{
	(void)dev;
	(void)cb;
	(void)pins;
	uint32_t now = k_cycle_get_32();
	if (edges == 0U) {
		first_cyc = now;
	}
	last_cyc = now;
	edges++;
}

static void sync_disarm(void)
{
	if (armed) {
		gpio_pin_interrupt_configure(gpiob, scin_pin, GPIO_INT_DISABLE);
		gpio_remove_callback(gpiob, &scin_cb_data);
		armed = false;
	}
}

static int8_t sync_arm(void)
{
	if (scin_pin != 2U && scin_pin != 6U) {
		return -1;
	}
	sync_disarm();
	edges = 0;
	if (gpio_pin_configure(gpiob, scin_pin, GPIO_INPUT | GPIO_PULL_DOWN) != 0) {
		return -2;
	}
	gpio_init_callback(&scin_cb_data, scin_isr, BIT(scin_pin));
	gpio_add_callback(gpiob, &scin_cb_data);
	if (gpio_pin_interrupt_configure(gpiob, scin_pin, GPIO_INT_EDGE_RISING) != 0) {
		gpio_remove_callback(gpiob, &scin_cb_data);
		return -2;
	}
	arm_cyc = k_cycle_get_32();
	armed = true;
	return 0;
}

static void busy_wait_cyc(uint32_t from, uint32_t cyc)
{
	while (k_cycle_get_32() - from < cyc) {
	}
}

/* Pulses on PB1 (SCOUT), timed on the cycle counter with interrupts locked:
 * at most 1000 pulses and 10 ms in all, so the USB shell keeps up. */
static int8_t sync_pulse(void)
{
	if (pulse_us == 0U || period_us <= pulse_us || pulse_count == 0U ||
	    pulse_count > 1000U || (uint64_t)period_us * pulse_count > 10000U) {
		return -1;
	}
	uint32_t cyc_us = sys_clock_hw_cycles_per_sec() / 1000000U;
	LL_GPIO_ResetOutputPin(GPIOB, LL_GPIO_PIN_1);
	LL_GPIO_SetPinOutputType(GPIOB, LL_GPIO_PIN_1, LL_GPIO_OUTPUT_PUSHPULL);
	LL_GPIO_SetPinSpeed(GPIOB, LL_GPIO_PIN_1, LL_GPIO_SPEED_FREQ_HIGH);
	LL_GPIO_SetPinMode(GPIOB, LL_GPIO_PIN_1, LL_GPIO_MODE_OUTPUT);

	unsigned int key = irq_lock();
	uint32_t t = k_cycle_get_32();
	for (uint32_t i = 0; i < pulse_count; i++) {
		LL_GPIO_SetOutputPin(GPIOB, LL_GPIO_PIN_1);
		busy_wait_cyc(t, pulse_us * cyc_us);
		LL_GPIO_ResetOutputPin(GPIOB, LL_GPIO_PIN_1);
		busy_wait_cyc(t, period_us * cyc_us);
		t += period_us * cyc_us;
	}
	irq_unlock(key);
	return 0;
}

static void sync_cb(enum thingset_callback_reason reason)
{
	if (reason == THINGSET_CALLBACK_PRE_READ) {
		uint32_t cyc_us = sys_clock_hw_cycles_per_sec() / 1000000U;
		unsigned int key = irq_lock();
		edges_r = edges;
		first_us = edges_r ? (first_cyc - arm_cyc) / cyc_us : 0U;
		last_us = edges_r ? (last_cyc - arm_cyc) / cyc_us : 0U;
		irq_unlock(key);
	} else if (reason == THINGSET_CALLBACK_POST_WRITE) {
		if (arm_req) {
			arm_req = false;
			sync_rc = sync_arm();
		}
		if (pulse_req) {
			pulse_req = false;
			sync_rc = sync_pulse();
		}
	}
}

/* ---------------------------------------------------------------- ThingSet */

#define ID_PARTNER 0xA0
#define ID_PIN     0xA1
#define ID_UART    0xA2
#define ID_SYNC    0xA3

THINGSET_ADD_GROUP(TS_ID_ROOT, ID_PARTNER, "Partner", &partner_cb);
THINGSET_ADD_ITEM_UINT32(ID_PARTNER, 0xA001, "rVersion", &version, THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_UINT32(ID_PARTNER, 0xA002, "rBoot", &boot_count, THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_BOOL(ID_PARTNER, 0xA003, "xRelease", &release_req, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_UINT8(ID_PARTNER, 0xA004, "rNonAnalog", &non_analog, THINGSET_ANY_R, 0);

THINGSET_ADD_GROUP(TS_ID_ROOT, ID_PIN, "Pin", &pin_cb);
THINGSET_ADD_ITEM_UINT8(ID_PIN, 0xA101, "wPort", &pin_port, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_UINT8(ID_PIN, 0xA102, "wPin", &pin_num, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_UINT8(ID_PIN, 0xA103, "wMode", &pin_mode, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_BOOL(ID_PIN, 0xA104, "wLevel", &pin_level_w, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_BOOL(ID_PIN, 0xA105, "xApply", &pin_apply, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_BOOL(ID_PIN, 0xA106, "rLevel", &pin_level_r, THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_INT8(ID_PIN, 0xA107, "rRc", &pin_rc, THINGSET_ANY_R, 0);

THINGSET_ADD_GROUP(TS_ID_ROOT, ID_UART, "Uart", &uart_cb);
THINGSET_ADD_ITEM_UINT32(ID_UART, 0xA201, "wBaud", &uart_baud, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_BOOL(ID_UART, 0xA202, "wDe", &uart_de, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_BOOL(ID_UART, 0xA203, "xStart", &uart_start_req, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_STRING(ID_UART, 0xA204, "wTx", uart_tx_hex, sizeof(uart_tx_hex), THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_BOOL(ID_UART, 0xA205, "xSend", &uart_send_req, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_UINT32(ID_UART, 0xA206, "rRxCount", &rx_count_r, THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_STRING(ID_UART, 0xA207, "rRx", uart_rx_hex, sizeof(uart_rx_hex), THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_UINT32(ID_UART, 0xA208, "rErrors", &rx_errors_r, THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_BOOL(ID_UART, 0xA209, "xClear", &uart_clear_req, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_INT8(ID_UART, 0xA20A, "rRc", &uart_rc, THINGSET_ANY_R, 0);

THINGSET_ADD_GROUP(TS_ID_ROOT, ID_SYNC, "Sync", &sync_cb);
THINGSET_ADD_ITEM_UINT32(ID_SYNC, 0xA301, "wPulseUs", &pulse_us, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_UINT32(ID_SYNC, 0xA302, "wPeriodUs", &period_us, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_UINT32(ID_SYNC, 0xA303, "wCount", &pulse_count, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_BOOL(ID_SYNC, 0xA304, "xPulse", &pulse_req, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_UINT8(ID_SYNC, 0xA305, "wScinPin", &scin_pin, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_BOOL(ID_SYNC, 0xA306, "xArm", &arm_req, THINGSET_ANY_RW, 0);
THINGSET_ADD_ITEM_UINT32(ID_SYNC, 0xA307, "rEdges", &edges_r, THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_UINT32(ID_SYNC, 0xA308, "rFirstUs", &first_us, THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_UINT32(ID_SYNC, 0xA309, "rLastUs", &last_us, THINGSET_ANY_R, 0);
THINGSET_ADD_ITEM_INT8(ID_SYNC, 0xA30A, "rRc", &sync_rc, THINGSET_ANY_R, 0);

/* ---------------------------------------------------------------- boot */

/* After the drivers started (LED, LPUART1, Core's DAC2 init claim pins), before
 * main: every header pin back to high-Z. */
static int partner_boot_release(void)
{
	LL_AHB2_GRP1_EnableClock(LL_AHB2_GRP1_PERIPH_GPIOA | LL_AHB2_GRP1_PERIPH_GPIOB |
				 LL_AHB2_GRP1_PERIPH_GPIOC | LL_AHB2_GRP1_PERIPH_GPIOD);
	release_all();
	return 0;
}

SYS_INIT(partner_boot_release, APPLICATION, 0);

int main(void)
{
	if (boot_magic != BOOT_MAGIC) {
		boot_magic = BOOT_MAGIC;
		boot_count_ni = 0;
	}
	boot_count = ++boot_count_ni;
	IRQ_CONNECT(USART3_IRQn, 2, usart3_isr, NULL, 0);
	release_all();
	return 0;
}
