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
 * @file test_calibration_metadata.cpp
 * @brief L0-CMD: the calibration metadata entry and the boot decision, on the host.
 *
 * Expected values come from calibration_metadata.h (layout, statuses, the
 * rule "applied when found and without metadata or naming a sensor on the
 * channel"), never from the implementation.
 */

#include <cstring>
#include <cstdint>

#include "check.h"
#include "calibration_metadata.h"

static calibration_metadata_t make(calibration_origin_t origin, uint32_t date, const char *sensor)
{
    calibration_metadata_t m;
    std::memset(&m, 0, sizeof m);
    m.origin = origin;
    m.date = date;
    std::strncpy(m.sensor, sensor, sizeof m.sensor - 1);
    return m;
}

static calibration_stored_t stored(int8_t parameters, int8_t metadata_read, const char *sensor = "V1_LOW")
{
    calibration_stored_t s;
    std::memset(&s, 0, sizeof s);
    s.parameters = parameters;
    s.metadata_read = metadata_read;
    if (metadata_read == 0) s.metadata = make(CALIBRATION_ORIGIN_USER, 1765400000u, sensor);
    return s;
}

int main()
{
    const char *v1[] = {"V1_LOW"};
    const char *temps[] = {"TEMP_SENSOR_1", "TEMP_SENSOR_2"};

    {
        tc::Criterion c("L0-CMD-01", "An entry encodes to the documented 32-byte layout");
        calibration_metadata_t m = make(CALIBRATION_ORIGIN_FACTORY, 0x11223344u, "V1_LOW");
        uint8_t buf[64];
        std::memset(buf, 0xA5, sizeof buf);
        int n = calibration_metadata_encode(&m, buf, sizeof buf);
        c.check("returns 32", n == 32 && CALIBRATION_METADATA_SIZE == 32);
        c.check("format byte 1", buf[0] == 1);
        c.check("origin byte factory = 1", buf[1] == 1);
        c.check("two zero bytes", buf[2] == 0 && buf[3] == 0);
        c.check("date little endian", buf[4] == 0x44 && buf[5] == 0x33 && buf[6] == 0x22 && buf[7] == 0x11);
        c.check("name then NUL padding", std::memcmp(&buf[8], "V1_LOW", 6) == 0 && buf[14] == 0 && buf[31] == 0);
        c.check("nothing written past 32", buf[32] == 0xA5);
    }
    {
        tc::Criterion c("L0-CMD-02", "A decoded entry gives back what was encoded");
        calibration_metadata_t m = make(CALIBRATION_ORIGIN_USER, 1765400000u, "TEMP_SENSOR_2");
        uint8_t buf[CALIBRATION_METADATA_SIZE];
        calibration_metadata_encode(&m, buf, sizeof buf);
        calibration_metadata_t back;
        std::memset(&back, 0xA5, sizeof back);
        c.check("decode returns 0", calibration_metadata_decode(buf, sizeof buf, &back) == 0);
        c.check("origin", back.origin == CALIBRATION_ORIGIN_USER);
        c.check("date", back.date == 1765400000u);
        c.check("name", std::strcmp(back.sensor, "TEMP_SENSOR_2") == 0);
    }
    {
        tc::Criterion c("L0-CMD-03", "Encode refuses a small buffer, an unknown origin, an empty or too long name");
        uint8_t buf[CALIBRATION_METADATA_SIZE];
        calibration_metadata_t m = make(CALIBRATION_ORIGIN_USER, 1, "V1_LOW");
        c.check("buffer of 31", calibration_metadata_encode(&m, buf, 31) == -1);
        calibration_metadata_t bad = m;
        bad.origin = (calibration_origin_t)7;
        c.check("origin 7", calibration_metadata_encode(&bad, buf, sizeof buf) == -1);
        calibration_metadata_t empty = make(CALIBRATION_ORIGIN_USER, 1, "");
        c.check("empty name", calibration_metadata_encode(&empty, buf, sizeof buf) == -1);
        calibration_metadata_t full = m;
        std::memset(full.sensor, 'X', sizeof full.sensor);   // no NUL: does not fit
        c.check("24 characters", calibration_metadata_encode(&full, buf, sizeof buf) == -1);
    }
    {
        tc::Criterion c("L0-CMD-04", "Decode refuses another size, another format, an unknown origin, a name without NUL");
        calibration_metadata_t m = make(CALIBRATION_ORIGIN_USER, 1, "V1_LOW");
        uint8_t buf[CALIBRATION_METADATA_SIZE];
        calibration_metadata_t out;
        calibration_metadata_encode(&m, buf, sizeof buf);
        c.check("size 31", calibration_metadata_decode(buf, 31, &out) == -1);
        uint8_t f[CALIBRATION_METADATA_SIZE];
        std::memcpy(f, buf, sizeof f); f[0] = 2;
        c.check("format 2", calibration_metadata_decode(f, sizeof f, &out) == -1);
        std::memcpy(f, buf, sizeof f); f[1] = 9;
        c.check("origin 9", calibration_metadata_decode(f, sizeof f, &out) == -1);
        std::memcpy(f, buf, sizeof f); std::memset(&f[8], 'X', CALIBRATION_SENSOR_NAME_SIZE);
        c.check("no NUL", calibration_metadata_decode(f, sizeof f, &out) == -1);
        std::memcpy(f, buf, sizeof f); std::memset(&f[8], 0, CALIBRATION_SENSOR_NAME_SIZE);
        c.check("empty name", calibration_metadata_decode(f, sizeof f, &out) == -1);
    }
    {
        tc::Criterion c("L0-CMD-05", "A calibration stored before the metadata existed (factory) is applied");
        calibration_stored_t s = stored(0, -1);
        calibration_status_t st = calibration_decide(&s, v1, 1);
        c.check("status STORED_NO_METADATA", st == CALIBRATION_STORED_NO_METADATA);
        c.check("applied", calibration_status_applied(st));
    }
    {
        tc::Criterion c("L0-CMD-06", "A calibration whose metadata names the channel's sensor is applied");
        calibration_stored_t s = stored(0, 0, "V1_LOW");
        calibration_status_t st = calibration_decide(&s, v1, 1);
        c.check("status STORED", st == CALIBRATION_STORED);
        c.check("applied", calibration_status_applied(st));
    }
    {
        tc::Criterion c("L0-CMD-07", "A calibration made for another sensor (moved channel) is not applied");
        calibration_stored_t s = stored(0, 0, "V2_LOW");
        calibration_status_t st = calibration_decide(&s, v1, 1);
        c.check("status SENSOR_MISMATCH", st == CALIBRATION_SENSOR_MISMATCH);
        c.check("not applied", !calibration_status_applied(st));
        calibration_stored_t none = stored(0, 0, "V1_LOW");
        c.check("no sensor on the channel: mismatch", calibration_decide(&none, nullptr, 0) == CALIBRATION_SENSOR_MISMATCH);
    }
    {
        tc::Criterion c("L0-CMD-08", "On a shared channel, a name among its sensors is accepted");
        calibration_stored_t s1 = stored(0, 0, "TEMP_SENSOR_1");
        calibration_stored_t s2 = stored(0, 0, "TEMP_SENSOR_2");
        calibration_stored_t s3 = stored(0, 0, "TEMP_SENSOR");   // a prefix is not a name
        c.check("TEMP_SENSOR_1", calibration_decide(&s1, temps, 2) == CALIBRATION_STORED);
        c.check("TEMP_SENSOR_2", calibration_decide(&s2, temps, 2) == CALIBRATION_STORED);
        c.check("TEMP_SENSOR refused", calibration_decide(&s3, temps, 2) == CALIBRATION_SENSOR_MISMATCH);
    }
    {
        tc::Criterion c("L0-CMD-09", "Nothing stored, another version or an unreadable entry: the devicetree's values");
        calibration_stored_t a = stored(-1, -1), b = stored(-4, 0), v = stored(-2, 0), u = stored(-3, -1), m = stored(0, -2);
        c.check("-1: DEVICETREE", calibration_decide(&a, v1, 1) == CALIBRATION_DEVICETREE);
        c.check("-4, metadata left: DEVICETREE", calibration_decide(&b, v1, 1) == CALIBRATION_DEVICETREE);
        c.check("-2: OTHER_VERSION", calibration_decide(&v, v1, 1) == CALIBRATION_OTHER_VERSION);
        c.check("-3: UNREADABLE", calibration_decide(&u, v1, 1) == CALIBRATION_UNREADABLE);
        c.check("metadata unreadable: UNREADABLE", calibration_decide(&m, v1, 1) == CALIBRATION_UNREADABLE);
        c.check("none applied", !calibration_status_applied(CALIBRATION_DEVICETREE) &&
                                !calibration_status_applied(CALIBRATION_OTHER_VERSION) &&
                                !calibration_status_applied(CALIBRATION_UNREADABLE));
    }
    return tc::finish();
}
