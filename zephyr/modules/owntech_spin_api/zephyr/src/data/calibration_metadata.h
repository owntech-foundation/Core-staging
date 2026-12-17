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
 * @file calibration_metadata.h
 * @brief What a stored sensor calibration is: its date, its origin and the
 *        sensor it was made for, and whether it may be used at boot.
 *
 * The calibration itself (conversion type and parameters) keeps its storage
 * entry, `ADC_CALIBRATION | adc << 4 | channel`. The metadata is a separate
 * entry beside it, `CALIBRATION_METADATA | adc << 4 | channel`, so the
 * storage version does not change and calibrations stored before the
 * metadata existed (factory calibrations) stay valid.
 *
 * This file has no Zephyr dependency: tests/l0/calibration_metadata builds
 * it on the host.
 */

#ifndef CALIBRATION_METADATA_H_
#define CALIBRATION_METADATA_H_

#include <stdint.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/** Size of a sensor name in the metadata entry, with its final NUL. */
#define CALIBRATION_SENSOR_NAME_SIZE 24

/** Format of the metadata entry. A different value is not read. */
#define CALIBRATION_METADATA_FORMAT 1

/** Size of an encoded metadata entry, in bytes. */
#define CALIBRATION_METADATA_SIZE (8 + CALIBRATION_SENSOR_NAME_SIZE)

/** Who made a stored calibration. */
typedef enum
{
	CALIBRATION_ORIGIN_UNKNOWN = 0, /**< Stored without metadata, or by a caller that did not say. */
	CALIBRATION_ORIGIN_FACTORY = 1, /**< Made when the board was produced. */
	CALIBRATION_ORIGIN_USER    = 2, /**< Made by the board's user. */
} calibration_origin_t;

/** What the conversion of a sensor uses since boot, and why. */
typedef enum
{
	/** Nothing stored for the sensor's channel: the devicetree's values. */
	CALIBRATION_DEVICETREE        = 0,
	/** A stored calibration whose metadata names this sensor: applied. */
	CALIBRATION_STORED            = 1,
	/** A stored calibration without metadata (stored before it existed,
	 *  e.g. a factory calibration): applied, as before. */
	CALIBRATION_STORED_NO_METADATA = 2,
	/** A stored calibration made for another sensor (the sensor moved to
	 *  another channel): not applied, the devicetree's values. */
	CALIBRATION_SENSOR_MISMATCH   = 3,
	/** Stored by another storage version: not applied, the devicetree's values. */
	CALIBRATION_OTHER_VERSION     = 4,
	/** A stored entry that cannot be read: not applied, the devicetree's values. */
	CALIBRATION_UNREADABLE        = 5,
} calibration_status_t;

/** The metadata of one stored calibration. */
typedef struct
{
	calibration_origin_t origin;
	/** When it was made, in seconds since 1970-01-01 UTC; 0 when unknown.
	 *  The board has no clock: the caller gives the date. */
	uint32_t date;
	/** The devicetree name of the sensor it was made for, e.g. "V1_LOW". */
	char sensor[CALIBRATION_SENSOR_NAME_SIZE];
} calibration_metadata_t;

/**
 * @brief Writes the metadata entry's bytes.
 *
 * Layout: format (1 byte), origin (1), two bytes at 0, date (4, little
 * endian), sensor name (24, NUL-padded).
 *
 * @return the number of bytes written (CALIBRATION_METADATA_SIZE), or -1
 *         when the buffer is too small, the origin is not one of
 *         calibration_origin_t, or the name is empty or does not fit.
 */
int calibration_metadata_encode(const calibration_metadata_t* metadata,
								uint8_t* buffer,
								int buffer_size);

/**
 * @brief Reads a metadata entry's bytes.
 *
 * @return 0, or -1 when the size, the format, the origin or the name
 *         (empty, or without a NUL) is not what encode writes.
 */
int calibration_metadata_decode(const uint8_t* buffer,
								int size,
								calibration_metadata_t* metadata);

/** What the storage holds for one channel, as read at boot. */
typedef struct
{
	/** data_conversion_retrieve_channel_parameters_from_nvs() would return:
	 *  0 found, -1 or -4 nothing stored, -2 another storage version,
	 *  -3 unreadable. It is not called before the decision. */
	int8_t parameters;
	/** The metadata entry: 0 read, -1 none, -2 unreadable. */
	int8_t metadata_read;
	/** The metadata, when metadata_read is 0. */
	calibration_metadata_t metadata;
} calibration_stored_t;

/**
 * @brief Decides whether a sensor's stored calibration is applied at boot.
 *
 * A calibration is applied when it is found and either has no metadata or
 * its metadata names a sensor the devicetree places on the same channel.
 * Several sensors may share a channel (the Twist's two temperature sensors
 * behind a multiplexer): a name among them is accepted.
 *
 * @param stored              what the storage holds for the channel
 * @param channel_sensors     the devicetree names of the sensors on the channel
 * @param channel_sensor_count their number
 * @return the sensor's status; the calibration is applied exactly when it is
 *         CALIBRATION_STORED or CALIBRATION_STORED_NO_METADATA.
 */
calibration_status_t calibration_decide(const calibration_stored_t* stored,
										const char* const* channel_sensors,
										int channel_sensor_count);

/** @return true when a sensor with this status uses its stored calibration. */
bool calibration_status_applied(calibration_status_t status);

#ifdef __cplusplus
}
#endif

#endif /* CALIBRATION_METADATA_H_ */
