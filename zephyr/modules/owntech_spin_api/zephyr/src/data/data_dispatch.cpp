/*
 * Copyright (c) 2021-present LAAS-CNRS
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
 *
 * @author Clément Foucher <clement.foucher@laas.fr>
 */


/* Stdlib */
#include <stdlib.h>
#include <stdint.h>

/* Zephyr */
#include <zephyr/kernel.h>
#include <stm32_ll_adc.h>

/* OwnTech API */
#include "adc.h"
#include "SpinAPI.h"

/* Current module header */
#include "dma.h"

/* Current file header */
#include "data_dispatch.h"

/* Dispatch periods of conversions the DMA buffers can hold */

/**
 *  Local variables
 */

/* Number of channels in each ADC (cell i is ADC number i+1) */
static uint8_t* enabled_channels_count = nullptr;

/**
 * Array of per-adc/per-channel buffers.
 * adc_channel_buffers[x][y][z][] is ADC x+1 channel y buffer z
 * with z either 0 or 1 as there are two buffers per channel (double buffering)
 */
static uint16_t**** adc_channel_buffers = nullptr;

/**
 * Number of readings stored in each channel.
 * buffers_data_count[x][y] is the current number of
 * values stored in the currently written buffer of ADC x+1 Channel y
 */
static uint32_t** buffers_data_count = nullptr;

/**
 * Currently written buffer for each channel.
 * Either 0 or 1.
 * If current_buffer[x][y] is 0, the currently written buffer
 * for ADC x+1 Channel y is buffer 0 and the user buffer is buffer 1
 */
static uint8_t** current_buffer = nullptr;

/**
 * Small memory to retain latest value available to
 * the peek() function after a buffer swap.
 */
static uint16_t** peek_memory = nullptr;

/**
 * DMA buffers: data from the ADC 1/2 are stored in these
 * buffers until dispatch is done (ADC 3/4 won't use DMA).
 * Main buffers are always used, while secondary buffers
 * will only be used when double-buffering is activated.
 * Double buffering is activated in Interrupt mode,
 * while Task mode doesn't need it.
 */
static uint16_t* dma_main_buffers[ADC_COUNT]      = {0};
static uint16_t* dma_secondary_buffers[ADC_COUNT] = {0};
static uint8_t   current_dma_buffer[ADC_COUNT]    = {0};
static size_t    dma_buffer_sizes[ADC_COUNT]      = {0};

/* Dispatch method */
static dispatch_t dispatch_type;

/* Next conversion to dispatch in each DMA buffer (task dispatch) */
static size_t next_dma_buffer_index[ADC_COUNT] = {0};

/* Cleared while the buffers are replaced: the critical task (or a DMA
 * interrupt) may ask for a dispatch meanwhile. */
static volatile bool dispatch_ready = false;

/**
 * Private Functions
 */

__STATIC_INLINE uint16_t* _data_dispatch_get_buffer(uint8_t adc_index,
													uint8_t channel_index)
{
	uint8_t active_buffer = current_buffer[adc_index][channel_index];
	return adc_channel_buffers[adc_index][channel_index][active_buffer];
}

__STATIC_INLINE uint32_t _data_dispatch_get_count(uint8_t adc_index,
												  uint8_t channel_index)
{
	return buffers_data_count[adc_index][channel_index];
}

__STATIC_INLINE void _data_dispatch_increment_count(uint8_t adc_index,
													uint8_t channel_index)
{
	uint32_t* current_count = &buffers_data_count[adc_index][channel_index];
	if ( (*current_count) < CHANNELS_BUFFERS_SIZE)
	{
		(*current_count)++;
	}
}

__STATIC_INLINE void _data_dispatch_swap_buffers(uint8_t adc_index,
												 uint8_t channel_index)
{
	uint8_t* active_buffer = &current_buffer[adc_index][channel_index];

	*active_buffer = ((*active_buffer) == 0) ? 1 : 0;
	buffers_data_count[adc_index][channel_index] = 0;
}

/**
 * Public API
 */

/**
 * Allocates the DMA buffer and the per-channel tables and double buffers of
 * one ADC. @return false when any allocation failed (nothing is released:
 * call _data_dispatch_release()).
 */
static bool _data_dispatch_allocate(uint8_t adc_index, size_t dma_buffer_size)
{
	uint8_t channels = enabled_channels_count[adc_index];

	dma_main_buffers[adc_index] =
			(uint16_t*)k_malloc(dma_buffer_size * sizeof(uint16_t));
	adc_channel_buffers[adc_index] =
			(uint16_t***)k_calloc(channels, sizeof(uint16_t**));
	buffers_data_count[adc_index] =
			(uint32_t*)k_calloc(channels, sizeof(uint32_t));
	current_buffer[adc_index] =
			(uint8_t*)k_calloc(channels, sizeof(uint8_t));
	peek_memory[adc_index] =
			(uint16_t*)k_calloc(channels, sizeof(uint16_t));

	if ( (dma_main_buffers[adc_index] == nullptr)    ||
		 (adc_channel_buffers[adc_index] == nullptr) ||
		 (buffers_data_count[adc_index] == nullptr)  ||
		 (current_buffer[adc_index] == nullptr)      ||
		 (peek_memory[adc_index] == nullptr) )
	{
		return false;
	}

	for (int channel_index = 0 ; channel_index < channels ; channel_index++)
	{
		/* Prepare double buffer */
		uint16_t** pair = (uint16_t**)k_calloc(2, sizeof(uint16_t*));
		adc_channel_buffers[adc_index][channel_index] = pair;
		if (pair == nullptr)
			return false;

		pair[0] = (uint16_t*)k_malloc(sizeof(uint16_t) * CHANNELS_BUFFERS_SIZE);
		pair[1] = (uint16_t*)k_malloc(sizeof(uint16_t) * CHANNELS_BUFFERS_SIZE);
		if ( (pair[0] == nullptr) || (pair[1] == nullptr) )
			return false;

		peek_memory[adc_index][channel_index] = PEEK_NO_VALUE;
	}

	return true;
}

/** Frees whatever _data_dispatch_allocate() got for one ADC. */
static void _data_dispatch_release(uint8_t adc_index)
{
	if (adc_channel_buffers[adc_index] != nullptr)
	{
		for (int channel_index = 0 ;
			 channel_index < enabled_channels_count[adc_index] ;
			 channel_index++)
		{
			uint16_t** pair = adc_channel_buffers[adc_index][channel_index];
			if (pair != nullptr)
			{
				k_free(pair[0]);
				k_free(pair[1]);
				k_free(pair);
			}
		}
	}
	k_free(adc_channel_buffers[adc_index]);
	k_free(buffers_data_count[adc_index]);
	k_free(current_buffer[adc_index]);
	k_free(peek_memory[adc_index]);
	k_free(dma_main_buffers[adc_index]);
	adc_channel_buffers[adc_index] = nullptr;
	buffers_data_count[adc_index]  = nullptr;
	current_buffer[adc_index]      = nullptr;
	peek_memory[adc_index]         = nullptr;
	dma_main_buffers[adc_index]    = nullptr;
}

void data_dispatch_stop()
{
	dispatch_ready = false;

	for (uint8_t adc_num = 1 ; adc_num <= ADC_COUNT ; adc_num++)
	{
		if ( (enabled_channels_count != nullptr) &&
			 (enabled_channels_count[adc_num - 1] > 0) )
		{
			dma_stop_adc_acquisition(adc_num);
		}
	}
}

/** Frees what a previous data_dispatch_init() allocated. */
static void _data_dispatch_release_all()
{
	if (enabled_channels_count == nullptr)
		return;

	for (uint8_t adc_index = 0 ; adc_index < ADC_COUNT ; adc_index++)
	{
		_data_dispatch_release(adc_index);
		dma_secondary_buffers[adc_index] = nullptr;
		current_dma_buffer[adc_index]    = 0;
		dma_buffer_sizes[adc_index]      = 0;
		next_dma_buffer_index[adc_index] = 0;
	}

	k_free(adc_channel_buffers);
	k_free(buffers_data_count);
	k_free(current_buffer);
	k_free(peek_memory);
	k_free(enabled_channels_count);
	enabled_channels_count = nullptr;
}

/**
 * Conversions one ADC trigger starts: every enabled channel with the regular
 * sequence continuous, the discontinuous count otherwise. enableDefaultSensors()
 * sets ADC1 and ADC2 to one rank per trigger, so there one PWM period gives one
 * sample and the sequence cycles through the channels.
 */
static uint32_t _data_dispatch_samples_per_trigger(uint8_t adc_index, uint32_t channels)
{
	static ADC_TypeDef* const adcs[ADC_COUNT] = {ADC1, ADC2, ADC3, ADC4, ADC5};
	uint32_t discont = LL_ADC_REG_GetSequencerDiscont(adcs[adc_index]);
	if (discont == LL_ADC_REG_SEQ_DISCONT_DISABLE)
		return channels;
	uint32_t ranks = ((discont & ADC_CFGR_DISCNUM) >> ADC_CFGR_DISCNUM_Pos) + 1U;
	return (ranks < channels) ? ranks : channels;
}

bool data_dispatch_fits(uint32_t pwm_periods)
{
	if ( (dispatch_ready == false) || (dispatch_type != task) || (enabled_channels_count == nullptr) )
		return true;

	for (uint8_t adc_index = 0 ; adc_index < ADC_COUNT ; adc_index++)
	{
		uint32_t channels = enabled_channels_count[adc_index];
		if (channels == 0)
			continue;
		/* One task period's samples must stay below the buffer size: the
		 * count is read from the DMA position modulo the buffer, so a full
		 * turn reads as none (ADR 0019). */
		uint64_t samples = (uint64_t)pwm_periods *
		                   _data_dispatch_samples_per_trigger(adc_index, channels);
		if (samples >= dma_buffer_sizes[adc_index])
			return false;
	}
	return true;
}

void data_dispatch_init(dispatch_t dispatch_method, uint32_t repetitions)
{
	/* Restart: the DMA channels were stopped by data_dispatch_stop() */
	dispatch_ready = false;
	_data_dispatch_release_all();

	/* Store dispatch method */
	dispatch_type = dispatch_method;

	/* Prepare arrays for each ADC */
	enabled_channels_count =
				(uint8_t*)    k_malloc(ADC_COUNT * sizeof(uint8_t));

	adc_channel_buffers    =
				(uint16_t****)k_calloc(ADC_COUNT,  sizeof(uint16_t***));

	buffers_data_count     =
				(uint32_t**)  k_calloc(ADC_COUNT,  sizeof(uint32_t*));

	current_buffer         =
				(uint8_t**)   k_calloc(ADC_COUNT,  sizeof(uint8_t*));

	peek_memory            =
				(uint16_t**)  k_calloc(ADC_COUNT,  sizeof(uint16_t*));

	/* Configure DMA 1 channels */
	for (uint8_t adc_num = 1 ; adc_num <= ADC_COUNT ; adc_num++)
	{
		uint8_t adc_index = adc_num-1;

		enabled_channels_count[adc_index] =
						adc_get_enabled_channels_count(adc_num);

		/* Ignore this ADC if it has no enabled channel */
		if (enabled_channels_count[adc_index] > 0)
		{
			/* Prepare buffers for DMA */
			size_t dma_buffer_size;

			if (dispatch_type == interrupt)
			{
				dma_buffer_size = enabled_channels_count[adc_index];

				/* DMA double-buffering */
				dma_buffer_size = dma_buffer_size * 2;
			}
			else
			{
				/**
				 * Room for DATA_DISPATCH_MARGIN_TICKS dispatch periods: the
				 * conversion count is read from the DMA position, so more
				 * conversions than the buffer between two dispatches are
				 * silently lost. With one period of room, a critical task
				 * delayed by ~2 PWM periods (long interrupt, synchronous logging)
				 * lost data.
				 */
				dma_buffer_size = repetitions * DATA_DISPATCH_MARGIN_TICKS;

				/**
				 * Make sure buffer size is a multiple of enabled channels count
				 * so that each channel data will always be at the same position
				 */
				if (dma_buffer_size % enabled_channels_count[adc_index] != 0)
				{
					dma_buffer_size +=  (enabled_channels_count[adc_index]) -
										(dma_buffer_size %
										 enabled_channels_count[adc_index]);
				}
				else
				{
					/**
					 * Add room for one additional measure per channel.
					 * This prevents DMA buffer to do exactly one rotation
					 * between two tasks calls, to prevent edge cases in
					 * acquired data count computation.
					 */
					dma_buffer_size += enabled_channels_count[adc_index];
				}
			}

			dma_buffer_sizes[adc_index] = dma_buffer_size;

			/* Allocate everything this ADC needs before starting its DMA:
			 * with a long critical task the DMA buffer can exceed the heap
			 * (Core#175), and an unchecked NULL buffer faults the board. */
			if (_data_dispatch_allocate(adc_index, dma_buffer_size) == false)
			{
				printk("data: ADC%u: no memory for a %u-sample DMA buffer "
					   "and its channel buffers; its values are not "
					   "acquired (shorten the critical task period, or "
					   "enlarge CONFIG_HEAP_MEM_POOL_SIZE)\n",
					   (unsigned)adc_num, (unsigned)dma_buffer_size);
				_data_dispatch_release(adc_index);
				enabled_channels_count[adc_index] = 0;
				continue;
			}

			if (dispatch_type == interrupt)
			{
				dma_secondary_buffers[adc_index] =
						dma_main_buffers[adc_index] +
						enabled_channels_count[adc_index];
			}

			/* Initialize DMA */
			bool disable_interrupts = false;
			if (dispatch_type == task)
			{
				disable_interrupts = true;
			}
			dma_configure_adc_acquisition(adc_num,
										  disable_interrupts,
										  dma_main_buffers[adc_index],
										  dma_buffer_size);
		}
	}

	dispatch_ready = true;
}

void data_dispatch_do_dispatch(uint8_t adc_num)
{
	uint8_t adc_index = adc_num - 1;

	if (dispatch_ready == false)
		return;

	if (enabled_channels_count[adc_index] == 0)
		return;

	uint16_t* dma_buffer = dma_main_buffers[adc_index];
	if (dma_secondary_buffers[adc_index] != nullptr)
	{
		if (current_dma_buffer[adc_index] == 0)
		{
			current_dma_buffer[adc_index] = 1;
		}
		else
		{
			dma_buffer = dma_secondary_buffers[adc_index];
			current_dma_buffer[adc_index] = 0;
		}
	}

	size_t data_count_in_dma_buffer;
	if (dispatch_type == interrupt)
	{
		data_count_in_dma_buffer = enabled_channels_count[adc_index];
	}
	else
	{
		data_count_in_dma_buffer = dma_get_retrieved_data_count(adc_num);
	}

	size_t channel_count = enabled_channels_count[adc_index];
	size_t dma_buffer_size = (dispatch_type == interrupt) ?
				channel_count : dma_buffer_sizes[adc_index];
	size_t dma_buffer_index = (dispatch_type == interrupt) ?
				0 : next_dma_buffer_index[adc_index];
	size_t channel_index = dma_buffer_index % channel_count;

	for (size_t dma_index = 0 ;
		 dma_index < data_count_in_dma_buffer ;
		 dma_index++)
	{
		/* Get info on buffer */
		uint16_t* active_buffer =
					_data_dispatch_get_buffer(adc_index, channel_index);

		uint32_t  current_count =
					_data_dispatch_get_count(adc_index, channel_index);

		/* A full buffer (nobody fetched this channel's values with
		 * data.get*() since CHANNELS_BUFFERS_SIZE dispatches) keeps its
		 * last slot for the newest value: peek() stays current and
		 * nothing is written past the end of the buffer (Core#173). */
		if (current_count >= CHANNELS_BUFFERS_SIZE)
		{
			current_count = CHANNELS_BUFFERS_SIZE - 1;
		}
		active_buffer[current_count] = dma_buffer[dma_buffer_index];

		/* Increment count (saturates at CHANNELS_BUFFERS_SIZE) */
		_data_dispatch_increment_count(adc_index, channel_index);

		/* Advance to the next sample and channel */
		dma_buffer_index++;
		if (dma_buffer_index == dma_buffer_size)
		{
			dma_buffer_index = 0;
		}
		channel_index++;
		if (channel_index == channel_count)
		{
			channel_index = 0;
		}
	}

	if (dispatch_type != interrupt)
	{
		next_dma_buffer_index[adc_index] = dma_buffer_index;
	}
}

void data_dispatch_do_full_dispatch()
{
	for (uint8_t adc_num = 1 ; adc_num <= ADC_COUNT ; adc_num++)
	{
		data_dispatch_do_dispatch(adc_num);
	}
}

/**
 *  Accessors
 */

uint16_t* data_dispatch_get_acquired_values(uint8_t adc_number,
											uint8_t channel_rank,
											uint32_t& number_of_values_acquired)
{
	/* Prepare default value */
	number_of_values_acquired = 0;

	/* Check index */
	uint8_t adc_index = adc_number-1;
	if (adc_index >= ADC_COUNT)
		return nullptr;

	/* Get and check data count */
	uint8_t channel_index = channel_rank-1;
	if (channel_index >= enabled_channels_count[adc_index])
		return nullptr; /* not enabled, or its ADC is left out (no memory) */

	uint32_t current_count =
				_data_dispatch_get_count(adc_index, channel_index);

	if (current_count == 0)
		return nullptr;

	/* Get and swap buffer */
	uint16_t* active_buffer =
				_data_dispatch_get_buffer(adc_index, channel_index);

	_data_dispatch_swap_buffers(adc_index, channel_index);

	/* Retain latest value for peek() functions */
	if (current_count > 0)
	{
		peek_memory[adc_index][channel_index] = active_buffer[current_count-1];
	}

	/* Return data */
	number_of_values_acquired = current_count;
	return active_buffer;
}

uint16_t data_dispatch_peek_acquired_value(uint8_t adc_number,
										   uint8_t channel_rank)
{
	uint8_t adc_index = adc_number-1;
	uint8_t channel_index = channel_rank-1;
	if ( (adc_index < ADC_COUNT) &&
		 (channel_index < enabled_channels_count[adc_index]) )
	{
		/* Get info on buffer */
		uint16_t* active_buffer =
						_data_dispatch_get_buffer(adc_index, channel_index);

		uint32_t  current_count =
						_data_dispatch_get_count(adc_index, channel_index);

		/* Return data */
		if (current_count > 0)
		{
			return active_buffer[current_count - 1];
		}
		else
		{
			return peek_memory[adc_index][channel_index];
		}
	}
	else
	{
		/* Not enabled, or its ADC is left out (no memory): no value. */
		return PEEK_NO_VALUE;
	}
}
