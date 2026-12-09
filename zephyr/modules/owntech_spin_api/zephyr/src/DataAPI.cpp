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
 * @date   2024
 *
 * @author Clément Foucher <clement.foucher@laas.fr>
 * @author Luiz Villa <luiz.villa@laas.fr>
 * @author Thomas Walter <thomas.walter@laas.fr>
 */


/* Stdlib */
#include <string.h>

/* Current class header */
#include "DataAPI.h"

/* OwnTech Power API */
#include "SpinAPI.h"
#include "adc.h"

/* Current module private functions */
#include "./data/data_dispatch.h"

/**
 *  Static class members
 */

bool DataAPI::is_started = false;
bool DataAPI::is_unattended = false;
bool DataAPI::adcInitialized = false;
uint8_t DataAPI::channels_ranks[ADC_COUNT][CHANNELS_PER_ADC] = {0};
uint8_t DataAPI::current_rank[ADC_COUNT] = {0};
DispatchMethod_t DataAPI::dispatch_method = DispatchMethod_t::on_dma_interrupt;
uint32_t DataAPI::repetition_count_between_dispatches = 0;
float32_t* DataAPI::converted_values_buffer[ADC_COUNT] = {nullptr};


adc_t DataAPI::current_adc[PIN_COUNT] = {DEFAULT_ADC};

/**
 *  Public functions accessible only when using a power shield
 */

/* Public functions */

int8_t DataAPI::enableAcquisition(uint8_t pin_num, adc_t adc_num)
{
	if (adc_num == DEFAULT_ADC)
	{
		adc_num = DataAPI::getDefaultAdcForPin(pin_num);
	}

	if (adc_num == UNKNOWN_ADC)
	{
		return -1;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		return -1;
	}

	int8_t err = this->enableChannel(adc_num, channel_num);
	if (err == 0)
	{
		DataAPI::current_adc[pin_num-1] = adc_num;
	}

	return err;
}

/* Safety API hook (ADR 0009): enables the channels its ADC watchdogs watch,
 * through this module, before the ADCs start. No-op without the Safety API. */
extern "C" __attribute__((weak)) void spin_data_before_start(void)
{
}

int8_t DataAPI::ensureChannel(adc_t adc_number, uint8_t channel_num)
{
	if ( (adc_number < ADC_1) || (adc_number > ADC_COUNT) ||
		 (channel_num == 0) || (channel_num > CHANNELS_PER_ADC) )
		return -1;
	if (DataAPI::channels_ranks[adc_number-1][channel_num-1] != 0)
		return 0;
	return DataAPI::enableChannel(adc_number, channel_num);
}

float32_t DataAPI::peekAdcChannel(adc_t adc_number, uint8_t channel_num)
{
	return DataAPI::peekChannel(adc_number, channel_num);
}

uint8_t DataAPI::getAdcChannelRank(adc_t adc_number, uint8_t channel_num)
{
	return DataAPI::getChannelRank(adc_number, channel_num);
}

uint16_t DataAPI::peekAdcRaw(adc_t adc_number, uint8_t rank)
{
	if (DataAPI::is_started == false || rank == 0)
	{
		return PEEK_NO_VALUE;
	}
	return data_dispatch_peek_acquired_value(adc_number, rank);
}

int8_t DataAPI::startUnattended()
{
	if (DataAPI::is_started == true)
		return -1;
	setDispatchMethod(DispatchMethod_t::externally_triggered);
	/* The control task that takes the dispatch over later finds the new
	 * samples from the DMA position, modulo the buffer: the buffer must hold
	 * more conversions than come between two dispatches (one per PWM period
	 * per ADC), or a whole turn reads as none and the readings go stale
	 * (Ownverter ADC1: 5 channels, 20-slot buffer, 20 conversions per 100 us
	 * task; luizvilla/Core#23). UNATTENDED_DMA_DEPTH covers task periods up
	 * to UNATTENDED_DMA_DEPTH - 1 PWM periods; the task warns beyond. */
	/* Dispatch multiplies the repetitions by its margin (data_dispatch.cpp):
	 * divide it out, so the buffer stays UNATTENDED_DMA_DEPTH conversions.
	 * At 4 x 64 the buffers of a Twist no longer fit the 4 KB heap: ADC2 and
	 * ADC4 got no converted-value buffer (L0-TRP-04, 2026-12-09). */
	setRepetitionsBetweenDispatches(UNATTENDED_DMA_DEPTH / DATA_DISPATCH_MARGIN_TICKS);
	int8_t rc = start();
	DataAPI::is_unattended = (rc == 0);
	return rc;
}

bool DataAPI::startedUnattended()
{
	return DataAPI::is_started && DataAPI::is_unattended;
}

int8_t DataAPI::start()
{
	if (DataAPI::is_started == true)
		return -1;

	spin_data_before_start();

	/* Initialize conversion */
	data_conversion_init();

	/* Initialize data dispatch */
	switch (this->dispatch_method)
	{
		case DispatchMethod_t::on_dma_interrupt:
			/* Dispatch is handled automatically by Data Dispatch on interrupt */
			data_dispatch_init(interrupt, 0);
			break;
		case DispatchMethod_t::externally_triggered:
			/* Dispatch is triggered by an external call */
			if (this->repetition_count_between_dispatches == 0)
				return -1;

			data_dispatch_init(task, this->repetition_count_between_dispatches);
	}

	/* Allocate the converted values buffers now: getValues() is called in
	 * the critical task, where a heap call (kernel lock) faults. */
	allocateConvertedValuesBuffers();

	/* Make sure module is initialized */
	if (adcInitialized == false)
	{
		initializeAllAdcs();
	}

	/* Launch ADC conversion */
	adc_start();

	DataAPI::is_started = true;

	return 0;
}

bool DataAPI::started()
{
	return DataAPI::is_started;
}

/* Safety API hook (ADR 0009): 0 while an armed ADC watchdog needs the
 * conversions, the PWM outputs being on. Weak: allowed without the Safety API. */
extern "C" __attribute__((weak)) int data_safety_stop_allowed(void)
{
	return 1;
}

int8_t DataAPI::stop()
{
	if (DataAPI::is_started != true)
		return -1;
	if (!data_safety_stop_allowed())
		return -2;

	/* First: a critical task reading data gets no value from here on, and
	 * never sees the buffers freed below. */
	DataAPI::is_started = false;

	adc_stop();
	data_dispatch_stop();

	/* Free buffers storage */
	freeConvertedValuesBuffers();
	DataAPI::is_unattended = false;

	return 0;
}

void DataAPI::triggerAcquisition(adc_t adc_num)
{
	/*Make sure module is initialized */
	if (adcInitialized == false)
	{
		initializeAllAdcs();
	}

	/*  Proceed */
	uint8_t enabled_channels =
				adc_get_enabled_channels_count(adc_num);
	adc_trigger_software_conversion(adc_num, enabled_channels);
}

uint16_t* DataAPI::getRawValues(uint8_t pin_num,
								uint32_t& number_of_values_acquired)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		number_of_values_acquired = 0;
		return nullptr;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		number_of_values_acquired = 0;
		return nullptr;
	}

	return this->getChannelRawValues(adc_num,
									 channel_num,
									 number_of_values_acquired);
}

float32_t* DataAPI::getValues(uint8_t pin_number,
							  uint32_t& number_of_values_acquired)
{
	adc_t adc_number = DataAPI::getCurrentAdcForPin(pin_number);
	if (adc_number == UNKNOWN_ADC)
	{
		number_of_values_acquired = 0;
		return nullptr;
	}

	uint8_t channel_num = this->getChannelNumber(adc_number, pin_number);
	if (channel_num == 0)
	{
		number_of_values_acquired = 0;
		return nullptr;
	}

	return this->getChannelValues(adc_number,
								  channel_num,
								  number_of_values_acquired);
}

float32_t DataAPI::peekLatestValue(uint8_t pin_num)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		return NO_VALUE;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		return NO_VALUE;
	}

	return this->peekChannel(adc_num, channel_num);
}

float32_t DataAPI::getLatestValue(uint8_t pin_num, uint8_t* dataValid)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		if (dataValid != nullptr)
		{
			*dataValid = DATA_IS_MISSING;
		}
		return NO_VALUE;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		if (dataValid != nullptr)
		{
			*dataValid = DATA_IS_MISSING;
		}
		return NO_VALUE;
	}

	return this->getChannelLatest(adc_num, channel_num, dataValid);
}

float32_t DataAPI::convertValue(uint8_t pin_num, uint16_t raw_value)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		return ERROR_CHANNEL_NOT_FOUND;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		return ERROR_CHANNEL_NOT_FOUND;
	}

	return data_conversion_convert_raw_value(adc_num, channel_num, raw_value);
}

void DataAPI::setConversionParametersLinear(uint8_t pin_num,
											float32_t gain,
											float32_t offset)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		return;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		return;
	}

	data_conversion_set_conversion_parameters_linear(adc_num,
													 channel_num,
													 gain,
													 offset);
}

void DataAPI::setConversionParametersNtcThermistor(uint8_t pin_num,
												   float32_t r0,
												   float32_t b,
												   float32_t rdiv,
												   float32_t t0)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		return;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		return;
	}

	data_conversion_set_conversion_parameters_therm(adc_num,
													channel_num,
													r0,
													b,
													rdiv,
													t0);
}


float32_t DataAPI::getConversionParameterValue(uint8_t pin_num,
											   parameter_t parameter_name)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		return ERROR_CHANNEL_NOT_FOUND;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		return ERROR_CHANNEL_NOT_FOUND;
	}

	return data_conversion_get_parameter(adc_num,channel_num, parameter_name);
}

conversion_type_t DataAPI::getConversionParameterType(uint8_t pin_num)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		return no_channel_error;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		return no_channel_error;
	}

	return data_conversion_get_conversion_type(adc_num,channel_num);
}

int8_t DataAPI::storeConversionParametersInMemory(uint8_t pin_num)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		return ERROR_CHANNEL_NOT_FOUND;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		return ERROR_CHANNEL_NOT_FOUND;
	}

	return data_conversion_store_channel_parameters_in_nvs(adc_num, channel_num);
}


int8_t DataAPI::retrieveConversionParametersFromMemory(uint8_t pin_num)
{
	adc_t adc_num = DataAPI::getCurrentAdcForPin(pin_num);
	if (adc_num == UNKNOWN_ADC)
	{
		return ERROR_CHANNEL_NOT_FOUND;
	}

	uint8_t channel_num = this->getChannelNumber(adc_num, pin_num);
	if (channel_num == 0)
	{
		return ERROR_CHANNEL_NOT_FOUND;
	}

	int8_t ret = data_conversion_retrieve_channel_parameters_from_nvs(adc_num,
																	  channel_num);
	/* The NVS layer returns -2 for a version mismatch: give it its own code,
	 * so that -2 means only "pin not found" here, as in every DataAPI call. */
	return (ret == -2) ? ERROR_NVS_VERSION_MISMATCH : ret;
}

void DataAPI::configureDiscontinuousMode(adc_t adc_number,
										 uint32_t discontinuous_count)
{
	/* Make sure module is initialized */
	if (adcInitialized == false)
	{
		initializeAllAdcs();
	}

	/* Proceed */
	adc_configure_discontinuous_mode(adc_number, discontinuous_count);
}

void DataAPI::configureTriggerSource(adc_t adc_number,
									 trigger_source_t trigger_source)
{
	/**
	 *  Check parameters validity
	 */

	if ( (adc_number == UNKNOWN_ADC) || (adc_number == DEFAULT_ADC) ) return;

	/* Make sure module is initialized */
	if (adcInitialized == false)
	{
		initializeAllAdcs();
	}

	/* Proceed */

	if (trigger_source == TRIG_SOFTWARE)
	{
		adc_configure_trigger_source(adc_number, software);
	}
	else /* (trigger_source == TRIG_PWM) */
	{
		adc_ev_src_t event;
		switch(adc_number)
		{
			case ADC_1:
				event = hrtim_ev1;
				break;
			case ADC_2:
				event = hrtim_ev3;
				break;
			case ADC_3:
				event = hrtim_ev5;
				break;
			case ADC_4:
				event = hrtim_ev7;
				break;
			case ADC_5:
				event = hrtim_ev9;
				break;
			case UNKNOWN_ADC:
			case DEFAULT_ADC:
			default:
				return;
		}
		adc_configure_trigger_source(adc_number, event);
	}
}

/* Private functions */

void DataAPI::initializeAllAdcs()
{
	if (DataAPI::adcInitialized == false)
	{
		/* Perform default configuration */
		adc_configure_trigger_source(1, software);
		adc_configure_trigger_source(2, software);
		adc_configure_trigger_source(3, software);
		adc_configure_trigger_source(4, software);
		adc_configure_trigger_source(5, software);

		DataAPI::adcInitialized = true;
	}
}

int8_t DataAPI::enableChannel(adc_t adc_num, uint8_t channel_num)
{
	if (DataAPI::is_started == true)
		return -1;

	if ( (adc_num == 0) || (adc_num > ADC_COUNT) )
		return -1;

	if ( (channel_num == 0) || (channel_num > CHANNELS_PER_ADC) )
		return -1;


	/* Make sure module is initialized */
	if (adcInitialized == false)
	{
		initializeAllAdcs();
	}

	/* Enable DMA */
	adc_configure_use_dma(adc_num, true);

	/* Set channel for activation */
	adc_add_channel(adc_num, channel_num);


	/* Remember rank */
	uint8_t adc_index = adc_num-1;
	uint8_t channel_index = channel_num-1;
	DataAPI::current_rank[adc_index]++;
	DataAPI::channels_ranks[adc_index][channel_index] =
											DataAPI::current_rank[adc_index];

	return 0;
}

void DataAPI::disableChannel(adc_t adc_num, uint8_t channel)
{
	/* Make sure module is initialized */
	if (adcInitialized == false)
	{
		initializeAllAdcs();
	}

	/* Proceed */
	adc_remove_channel(adc_num, channel);
}

uint16_t* DataAPI::getChannelRawValues(adc_t adc_num,
									   uint8_t channel_num,
									   uint32_t& number_of_values_acquired)
{
	if (DataAPI::is_started == false)
	{
		number_of_values_acquired = 0;
		return nullptr;
	}

	uint8_t channel_rank = DataAPI::getChannelRank(adc_num, channel_num);
	if (channel_rank == 0)
	{
		number_of_values_acquired = 0;
		return nullptr;
	}

	return data_dispatch_get_acquired_values(adc_num,
											 channel_rank,
											 number_of_values_acquired);
}

float32_t* DataAPI::getChannelValues(adc_t adc_number,
									 uint8_t channel_num,
									 uint32_t& number_of_values_acquired)
{
	/* Check that API is started */
	if (DataAPI::is_started == false)
	{
		number_of_values_acquired = 0;
		return nullptr;
	}

	/* Get raw values */
	uint16_t* raw_values =
				DataAPI::getChannelRawValues(adc_number,
											 channel_num,
											 number_of_values_acquired);

	if (number_of_values_acquired == 0)
	{
		return nullptr;
	}

	/* The buffer start() allocated for this channel (none if its ADC got no
	 * memory). No allocation here: this runs in the critical task. */
	uint8_t adc_index = (uint8_t)adc_number - 1;
	uint8_t channel_rank = DataAPI::getChannelRank(adc_number, channel_num);
	if (DataAPI::converted_values_buffer[adc_index] == nullptr)
	{
		number_of_values_acquired = 0;
		return nullptr;
	}
	float32_t* converted_values = DataAPI::converted_values_buffer[adc_index] +
								  (channel_rank - 1) * CHANNELS_BUFFERS_SIZE;

	/* Proceed to conversion */
	for (uint32_t i = 0 ; i < number_of_values_acquired ; i++)
	{
		converted_values[i] =
					data_conversion_convert_raw_value(adc_number,
													  channel_num,
													  raw_values[i]);
	}

	/* Return converted values buffer */
	return converted_values;
}

float32_t DataAPI::peekChannel(adc_t adc_num, uint8_t channel_num)
{
	if (DataAPI::is_started == false)
	{
		return NO_VALUE;
	}

	uint8_t channel_rank = DataAPI::getChannelRank(adc_num, channel_num);
	if (channel_rank == 0)
	{
		return NO_VALUE;
	}

	uint16_t raw_value = data_dispatch_peek_acquired_value(adc_num,
														   channel_rank);
	if (raw_value == PEEK_NO_VALUE)
	{
		return NO_VALUE;
	}

	return data_conversion_convert_raw_value(adc_num, channel_num, raw_value);
}

float32_t DataAPI::getChannelLatest(adc_t adc_num,
									uint8_t channel_num,
									uint8_t* dataValid)
{
	if (DataAPI::is_started == false)
	{
		if (dataValid != nullptr)
		{
			*dataValid = DATA_IS_MISSING;
		}
		return NO_VALUE;
	}

	uint8_t channel_rank = DataAPI::getChannelRank(adc_num, channel_num);
	if (channel_rank == 0)
	{
		if (dataValid != nullptr)
		{
			*dataValid = DATA_IS_MISSING;
		}
		return NO_VALUE;
	}

	uint32_t data_count;
	uint16_t* buffer = data_dispatch_get_acquired_values(adc_num,
														 channel_rank,
														 data_count);

	if (data_count > 0)
	{
		uint16_t raw_value = buffer[data_count - 1];
		if (dataValid != nullptr)
		{
			*dataValid = DATA_IS_OK;
		}
		return data_conversion_convert_raw_value(adc_num,
												 channel_num,
												 raw_value);
	}
	else
	{
		uint16_t raw_value = data_dispatch_peek_acquired_value(adc_num,
															   channel_rank);

		float32_t peekValue;
		if (raw_value != PEEK_NO_VALUE)
		{
			peekValue = data_conversion_convert_raw_value(adc_num,
														  channel_num,
														  raw_value);
		}
		else
		{
			peekValue = NO_VALUE;
		}

		if (dataValid != nullptr)
		{
			if (peekValue != NO_VALUE)
			{
				*dataValid = DATA_IS_OLD;
			}
			else
			{
				*dataValid = DATA_IS_MISSING;
			}
		}
		return peekValue;
	}
}

void DataAPI::allocateConvertedValuesBuffers()
{
	for (int adc_index = 0 ; adc_index < ADC_COUNT ; adc_index++)
	{
		uint8_t channels = DataAPI::current_rank[adc_index];
		if ( (channels == 0) ||
			 (DataAPI::converted_values_buffer[adc_index] != nullptr) )
		{
			continue;
		}

		DataAPI::converted_values_buffer[adc_index] = (float32_t*)k_malloc(
					channels * CHANNELS_BUFFERS_SIZE * sizeof(float32_t));

		if (DataAPI::converted_values_buffer[adc_index] == nullptr)
		{
			printk("data: ADC%u: no memory for the converted values of %u "
				   "channels; getValues() returns no value for them "
				   "(enlarge CONFIG_HEAP_MEM_POOL_SIZE)\n",
				   (unsigned)(adc_index + 1), (unsigned)channels);
		}
	}
}

void DataAPI::freeConvertedValuesBuffers()
{
	for (int adc_index = 0 ; adc_index < ADC_COUNT ; adc_index++)
	{
		k_free(DataAPI::converted_values_buffer[adc_index]);
		DataAPI::converted_values_buffer[adc_index] = nullptr;
	}
}

uint8_t DataAPI::getChannelRank(adc_t adc_num, uint8_t channel_num)
{
	if ( (adc_num > ADC_COUNT) || (channel_num > CHANNELS_PER_ADC) )
		return 0;

	uint8_t adc_index = adc_num-1;
	uint8_t channel_index = channel_num-1;

	return DataAPI::channels_ranks[adc_index][channel_index];
}

uint8_t DataAPI::getChannelNumber(adc_t adc_num, uint8_t shield_pin)
{
	switch (adc_num)
	{
	case 1:
		switch (shield_pin)
		{
			case 1:
				return 14;
				break;
			case 2:
				return 11;
				break;
			case 5:
				return 5;
				break;
			case 24:
				return 6;
				break;
			case 25:
				return 7;
				break;
			case 26:
				return 8;
				break;
			case 27:
				return 9;
				break;
			case 29:
				return 1;
				break;
			case 30:
				return 2;
				break;
			case 31:
				return 15;
				break;
			case 37:
				return 12;
				break;
			case 51:
				return 3;
				break;
			case 52:
				return 4;
				break;
			default:
				return 0;
				break;
		}
		break;
	case 2:
		switch (shield_pin)
		{
			case 1:
				return 14;
				break;
			case 6:
				return 15;
				break;
			case 24:
				return 6;
				break;
			case 25:
				return 7;
				break;
			case 26:
				return 8;
				break;
			case 27:
				return 9;
				break;
			case 29:
				return 1;
				break;
			case 30:
				return 2;
				break;
			case 32:
				return 13;
				break;
			case 34:
				return 3;
				break;
			case 35:
				return 5;
				break;
			case 42:
				return 12;
				break;
			case 43:
				return 11;
				break;
			case 44:
				return 4;
				break;
			case 45:
				return 17;
				break;
			default:
				return 0;
				break;
		}
		break;
	case 3:
		switch (shield_pin)
		{
			case 4:
				return 5;
				break;
			case 31:
				return 12;
				break;
			case 37:
				return 1;
				break;
			default:
				return 0;
				break;
		}
		break;
	case 4:
		switch (shield_pin)
		{
			case 2:
				return 3;
				break;
			case 5:
				return 4;
				break;
			case 6:
				return 5;
				break;
			default:
				return 0;
				break;
		}
		break;
	case 5:
		switch (shield_pin)
		{
			case 12:
				return 1;
				break;
			case 14:
				return 2;
				break;
			default:
				return 0;
				break;
		}
		break;
	default:
		return 0;
		break;
	}
}

adc_t DataAPI::getDefaultAdcForPin(uint8_t pin_number)
{
	switch (pin_number)
	{
		/* These pins allow only ADC 1 */
		case 51:
		case 52:
		/* These pins allow ADC 1 and ADC 2: default to ADC 1 */
		case 1:
		case 24:
		case 25:
		case 26:
		case 27:
		case 29:
		case 30:
		/* These pins allow ADC 1 and ADC 3: default to ADC 1 */
		case 31:
		case 37:
		/* These pins allow ADC 1 and ADC 4: default to ADC 1 */
		case 2:
		case 5:
			return ADC_1;
			break;
		/* These pins allow only ADC 2 */
		case 32:
		case 34:
		case 35:
		case 42:
		case 43:
		case 44:
		case 45:
		/* This pin allows ADC 2 and ADC 4: default to ADC 2 */
		case 6:
			return ADC_2;
			break;
		/* This pin allows only ADC 3 */
		case 4:
			return ADC_3;
			break;
		/* This pin allows only ADC 5 */
		case 12:
		case 14:
			return ADC_5;
			break;
		default:
			return UNKNOWN_ADC;
	}
}

adc_t DataAPI::getCurrentAdcForPin(uint8_t pin_number)
{
	if ( (pin_number >= 1) && (pin_number <= PIN_COUNT) )
	{
		adc_t currentAdc = DataAPI::current_adc[pin_number-1];

		if (currentAdc != DEFAULT_ADC)
		{
			return currentAdc;
		}
	}

	return UNKNOWN_ADC;
}

void DataAPI::setRepetitionsBetweenDispatches(uint32_t repetition)
{
	DataAPI::repetition_count_between_dispatches = repetition;
}

void DataAPI::setDispatchMethod(DispatchMethod_t dispatch_method)
{
	DataAPI::dispatch_method = dispatch_method;
}

void DataAPI::doFullDispatch()
{
	data_dispatch_do_full_dispatch();
}
