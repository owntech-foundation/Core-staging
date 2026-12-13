/*
 * Copyright (c) 2022-present LAAS-CNRS
 *
 *   This program is free software: you can redistribute it and/or modify
 *   it under the terms of the GNU Lesser General Public License as published by
 *   the Free Software Foundation, either version 2.1 of the License, or
 *   (at your option) any later version.
 *
 *   This program is distributed in the hope that it will be useful,
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 *   GNU Lesser General Public License for more details.
 *
 *   You should have received a copy of the GNU Lesser General Public License
 *   along with this program.  If not, see <https://www.gnu.org/licenses/>.
 *
 * SPDX-License-Identifier: LGPL-2.1
 */

/*
 * @date   2023
 * @author Luiz Villa <luiz.villa@laas.fr>
 * @author Clément Foucher <clement.foucher@laas.fr>
 */


/* STM 32 LL */
#include <stm32_ll_usart.h>

/* Zephyr */
#include <zephyr/drivers/uart.h>
#include <zephyr/console/console.h>

/* Current file header */
#include "UartHAL.h"

/**
 *  USART 1 defines
 */

#define USART1_DEVICE DT_PROP(DT_NODELABEL(usart1), label)

static const struct device* uart_dev = DEVICE_DT_GET(DT_NODELABEL(usart1));
/* Newest character received and not read yet */
static volatile char received_char;
static volatile bool command_flag = false;

/**
 *  USART 1 private functions
 */

static void _uart_usart1_process_input(const struct device *dev,
									   void* user_data)
{
	uint8_t c;

	if (!uart_irq_update(uart_dev)) {
		return;
	}

	/* Always empty the receive register, even if the previous character was
	 * not read: left in it, it raises this interrupt again without end. */
	while (uart_irq_rx_ready(uart_dev)) {
		if (uart_fifo_read(uart_dev, &c, 1) != 1) {
			break;
		}
		received_char = c;
		command_flag = true;
	}

	/* An overrun raises the interrupt too: clear it */
	uart_err_check(uart_dev);
}

/**
 *  USART 1 public functions
 */

void UartHAL::usart1Init()
{
	const struct uart_config usart1_config =
	{
		.baudrate  = 9600,
		.parity    = UART_CFG_PARITY_NONE,
		.stop_bits = UART_CFG_STOP_BITS_1,
		.data_bits = UART_CFG_DATA_BITS_8,
		.flow_ctrl = UART_CFG_FLOW_CTRL_NONE
	};

	if (device_is_ready(uart_dev) == true)
	{
		uart_configure(uart_dev, &usart1_config);

		uart_irq_callback_user_data_set(uart_dev,
										_uart_usart1_process_input,
										NULL);

		uart_irq_rx_enable(uart_dev);
	}
}

char UartHAL::usart1ReadChar()
{
	/* returns an x to signal there is no command waiting to be treated */
	char c = 'x';

	/* The receive interrupt writes both */
	unsigned int key = irq_lock();
	if (command_flag){
		command_flag = false;
		c = received_char;
	}
	irq_unlock(key);

	return c;
}

void UartHAL::usart1WriteChar(char data)
{
	if (device_is_ready(uart_dev) == true)
	{
		uart_poll_out(uart_dev,data);
	}
}

void UartHAL::usart1SwapRxTx()
{
	/* USART1 is the peripheral usart1Init/ReadChar/WriteChar drive (node
	 * usart1). SWAP can only change while the USART is disabled. */
	LL_USART_Disable(USART1);
	LL_USART_SetTXRXSwap(USART1, LL_USART_TXRX_SWAPPED);
	LL_USART_Enable(USART1);
}
