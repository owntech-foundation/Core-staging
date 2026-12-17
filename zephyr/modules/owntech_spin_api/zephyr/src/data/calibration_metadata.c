/*
 *
 * Copyright (c) 2026 OWNTECH TECHNOLOGIES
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

/**
 * @file calibration_metadata.c
 * @brief The calibration metadata entry and the boot decision. No Zephyr
 *        dependency (tests/l0/calibration_metadata builds it on the host).
 */

#include <string.h>

#include "calibration_metadata.h"

static bool origin_known(int origin)
{
	return origin == CALIBRATION_ORIGIN_UNKNOWN ||
		   origin == CALIBRATION_ORIGIN_FACTORY ||
		   origin == CALIBRATION_ORIGIN_USER;
}

/* Length of a name that fits the entry with its NUL, or -1. */
static int name_length(const char* name)
{
	for (int i = 0 ; i < CALIBRATION_SENSOR_NAME_SIZE ; i++)
	{
		if (name[i] == '\0')
		{
			return (i == 0) ? -1 : i;
		}
	}
	return -1;
}

int calibration_metadata_encode(const calibration_metadata_t* metadata,
								uint8_t* buffer,
								int buffer_size)
{
	if (metadata == NULL || buffer == NULL ||
		buffer_size < CALIBRATION_METADATA_SIZE ||
		!origin_known(metadata->origin))
	{
		return -1;
	}

	int length = name_length(metadata->sensor);
	if (length < 0)
	{
		return -1;
	}

	buffer[0] = CALIBRATION_METADATA_FORMAT;
	buffer[1] = (uint8_t)metadata->origin;
	buffer[2] = 0;
	buffer[3] = 0;
	buffer[4] = (uint8_t)(metadata->date);
	buffer[5] = (uint8_t)(metadata->date >> 8);
	buffer[6] = (uint8_t)(metadata->date >> 16);
	buffer[7] = (uint8_t)(metadata->date >> 24);
	memset(&buffer[8], 0, CALIBRATION_SENSOR_NAME_SIZE);
	memcpy(&buffer[8], metadata->sensor, (size_t)length);

	return CALIBRATION_METADATA_SIZE;
}

int calibration_metadata_decode(const uint8_t* buffer,
								int size,
								calibration_metadata_t* metadata)
{
	if (buffer == NULL || metadata == NULL ||
		size != CALIBRATION_METADATA_SIZE ||
		buffer[0] != CALIBRATION_METADATA_FORMAT ||
		!origin_known(buffer[1]))
	{
		return -1;
	}

	if (name_length((const char*)&buffer[8]) < 0)
	{
		return -1;
	}

	metadata->origin = (calibration_origin_t)buffer[1];
	metadata->date   = (uint32_t)buffer[4]
					 | (uint32_t)buffer[5] << 8
					 | (uint32_t)buffer[6] << 16
					 | (uint32_t)buffer[7] << 24;
	memcpy(metadata->sensor, &buffer[8], CALIBRATION_SENSOR_NAME_SIZE);

	return 0;
}

calibration_status_t calibration_decide(const calibration_stored_t* stored,
										const char* const* channel_sensors,
										int channel_sensor_count)
{
	switch (stored->parameters)
	{
		case 0:
			break;
		case -2:
			return CALIBRATION_OTHER_VERSION;
		case -3:
			return CALIBRATION_UNREADABLE;
		default:
			/* -1, -4: nothing stored. Metadata left alone means nothing. */
			return CALIBRATION_DEVICETREE;
	}

	if (stored->metadata_read == -1)
	{
		return CALIBRATION_STORED_NO_METADATA;
	}
	if (stored->metadata_read != 0)
	{
		return CALIBRATION_UNREADABLE;
	}

	for (int i = 0 ; i < channel_sensor_count ; i++)
	{
		if (channel_sensors[i] != NULL &&
			strncmp(channel_sensors[i], stored->metadata.sensor,
					CALIBRATION_SENSOR_NAME_SIZE) == 0)
		{
			return CALIBRATION_STORED;
		}
	}

	return CALIBRATION_SENSOR_MISMATCH;
}

bool calibration_status_applied(calibration_status_t status)
{
	return status == CALIBRATION_STORED ||
		   status == CALIBRATION_STORED_NO_METADATA;
}
