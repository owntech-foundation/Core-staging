/*
 * SPDX-License-Identifier: LGPL-2.1
 * Copyright (c) 2026 OWNTECH TECHNOLOGIES
 *
 * @file main.cpp
 * @brief L0-SHD test firmware: step executor over the Shield API (Core-staging#106, tracer bullet of the L0 Shield
 *        module, Core-staging#103).
 *
 * Built with a shield overlay (env SHD: the board_shield / board_shield_version of platformio.ini, Twist 1.4.2).
 * The host writes a step and its arguments over SWD, then increments req_seq; the firmware runs the step from its
 * background task and answers in ret[] and ack_seq:
 *  - POWER_INIT_BUCK (1): shield.power.initBuck(ALL);
 *  - POWER_START (2, arg0 = leg index) / POWER_STOP (3): shield.power.start(leg) / stop(leg);
 *  - SENSOR (4, arg0 = sensor_t value, arg1 = adc_t, arg2 = raw): enableSensor(sensor, adc) into ret0; for a
 *    linear sensor, retrieveStoredParameterValue(gain / offset) into ret1 / ret2 (float bits: the parameters in use,
 *    from the overlay or from NVS); convertRawValue(sensor, raw) into ret4 (float bits); the sensor's name, as the
 *    Shield API's devicetree list gives it, into name[];
 *  - POWER_DUTY (6, arg0 = leg index, arg1 = duty as float bits): shield.power.setDutyCycle(leg, duty);
 *  - NGND (5, arg0 = 1 on, 0 off): shield.ngnd.turnOn() / turnOff(), only when the overlay declares the switch;
 *  - SET_LINEAR (7, arg0 = sensor, arg1 / arg2 = gain / offset float bits): setConversionParametersLinear;
 *  - CONVERT (8, arg0 = sensor, arg1 = raw): convertRawValue into ret0 (float bits), retrieveStoredConversionType
 *    into ret1;
 *  - PARAMS (9, arg0 = sensor): retrieveStoredParameterValue of gain, offset (linear) or r0, b, rdiv, t0 (NTC) into
 *    ret0..ret3 (float bits), retrieveStoredConversionType into ret4;
 *  - SET_NTC (10, arg0 = sensor, arg1..arg4 = r0, b, rdiv, t0 float bits): setConversionParametersNtcThermistor;
 *  - DEFAULT_SENSORS (11, arg0 = 0 enableDefaultSensors, 1 enableDefaultTwistSensors);
 *  - DATA_START (12): spin.data.start(), its return code into ret0;
 *  - NAME (13, arg0 = sensor_t value): the sensor's name into name[], nothing called;
 *  - POWER_CALL (14, arg0 = call, arg1 = leg index, arg2..arg4 = arguments, float bits for a float): one
 *    shield.power call (enum power_call_t below); a getter's result into ret0 (float bits for a float);
 *  - DAC (15, arg0 = DAC 1 or 2, arg1 = 12-bit code): spin.dac.initConstValue (first time) + setConstValue on
 *    channel 1 (DAC1 drives PA4);
 *  - READ (16, arg0 = sensor, arg1 = path): 0 getRawValues (count into ret0, mean raw into ret1, float bits);
 *    1 getValues (count into ret0, mean value into ret2); 2 peekLatestValue into ret3, getLatestValue into ret4 and
 *    its dataValid into x[1];
 *  - TRIGGER_TEMP (17, arg0 = sensor, arg1 = adc_t): triggerTwistTempMeas on a Twist, otherwise
 *    spin.data.triggerAcquisition(adc) (software-triggered ADCs);
 *  - ADC_CONFIG (18, arg0 = adc_t, arg1 = 1 PWM trigger and discontinuous mode 1, 0 software trigger): what
 *    enableDefaultSensors() sets, for a sensor enabled alone;
 *  - OWN_TEMP (19, arg0 = ownverter_temp_sensor_t): setOwnverterTempMeas, on an Ownverter only.
 * DEFAULT_SENSORS takes arg0 = 2 for enableDefaultOwnverterSensors, on an Ownverter only.
 * The firmware judges nothing: the host reads the pins, the HRTIM registers and the scope, and computes every
 * expected value from the compiled devicetree.
 * Only on a bare Spin such as the SPOC CUT: it starts the legs' PWM outputs and drives the driver pins.
 */
#include <stdint.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/devicetree.h>

#include "ShieldAPI.h"
#include "SpinAPI.h"
#include "TaskAPI.h"
#include "safety_mode.h"

static constexpr uint32_t REPORT_MAGIC = 0x53484431U; /* "SHD1" */
static constexpr uint32_t REPORT_LAYOUT = 3U;
static constexpr uint32_t NAME_WORDS = 6U;

enum step_t : uint32_t {
	STEP_POWER_INIT_BUCK = 1,
	STEP_POWER_START = 2,
	STEP_POWER_STOP = 3,
	STEP_SENSOR = 4,
	STEP_NGND = 5,
	STEP_POWER_DUTY = 6,
	STEP_SET_LINEAR = 7,
	STEP_CONVERT = 8,
	STEP_PARAMS = 9,
	STEP_SET_NTC = 10,
	STEP_DEFAULT_SENSORS = 11,
	STEP_DATA_START = 12,
	STEP_NAME = 13,
	STEP_POWER_CALL = 14,
	STEP_DAC = 15,
	STEP_READ = 16,
	STEP_TRIGGER_TEMP = 17,
	STEP_ADC_CONFIG = 18,
	STEP_OWN_TEMP = 19,
};

enum power_call_t : uint32_t {
	PC_SET_DUTY = 1, PC_SET_DUTY_RAW, PC_CONNECT_CAPACITOR, PC_DISCONNECT_CAPACITOR, PC_CONNECT_DRIVER,
	PC_DISCONNECT_DRIVER, PC_SET_TRIGGER, PC_SET_PHASE, PC_SET_FREQUENCY, PC_GET_FREQUENCY, PC_GET_FREQUENCY_MIN,
	PC_SET_DUTY_MIN, PC_SET_DUTY_MIN_RAW, PC_SET_DUTY_MAX_RAW, PC_SET_DUTY_MAX, PC_GET_DUTY_MAX, PC_GET_DUTY_MAX_RAW,
	PC_GET_DUTY_MIN, PC_GET_DUTY_MIN_RAW, PC_GET_PERIOD, PC_SET_ADC_DECIM, PC_INIT_BOOST, PC_INIT_MODE, PC_INIT_BUCK,
	PC_SET_DEAD_TIME,
};

/* Sensor names in sensor_t order (Sensors.h builds the enum with the same devicetree walk). */
#define SHD_SENSOR_NAME(node_id) DT_PROP(node_id, sensor_name),
static const char *const sensor_names[] = {DT_FOREACH_STATUS_OKAY(shield_sensors, SHD_SENSOR_NAME)};
static constexpr uint32_t SENSOR_COUNT = sizeof(sensor_names) / sizeof(sensor_names[0]);

#if DT_NODE_EXISTS(DT_NODELABEL(ngnd)) && defined(CONFIG_OWNTECH_NGND_DRIVER)
#define SHD_HAS_NGND 1U
#else
#define SHD_HAS_NGND 0U
#endif

struct shd_report_t {
	uint32_t magic;
	uint32_t layout;
	uint32_t sensor_count; /* sensor_t values 1..sensor_count */
	uint32_t has_ngnd;
	uint32_t step;         /* host */
	uint32_t arg[5];       /* host */
	uint32_t req_seq;      /* host: incremented after the step is written */
	uint32_t ack_seq;      /* firmware: req_seq once the step ran */
	uint32_t ret[5];       /* firmware: see the steps above (ret3 = retrieveStoredConversionType for SENSOR) */
	uint32_t name[NAME_WORDS]; /* firmware: sensor name, NUL padded */
	uint32_t x[2];             /* firmware: READ extra (x[1] = getLatestValue dataValid) */
};

__attribute__((used)) volatile shd_report_t g_shd_report;

static uint32_t float_bits(float32_t x)
{
	uint32_t bits;
	memcpy(&bits, &x, sizeof(bits));
	return bits;
}

static float32_t arg_f32(uint32_t i)
{
	float32_t x;
	uint32_t bits = g_shd_report.arg[i];
	memcpy(&x, &bits, sizeof(x));
	return x;
}

static void write_name(uint32_t index)
{
	char name[NAME_WORDS * 4U] = {0};
	if (index >= 1U && index <= SENSOR_COUNT) {
		strncpy(name, sensor_names[index - 1U], sizeof(name) - 1U);
	}
	for (uint32_t i = 0; i < NAME_WORDS; i++) {
		uint32_t w;
		memcpy(&w, &name[4U * i], sizeof(w));
		g_shd_report.name[i] = w;
	}
}

static void power_call(uint32_t call)
{
	leg_t leg = static_cast<leg_t>(g_shd_report.arg[1]);
	uint32_t a = g_shd_report.arg[2];
	volatile uint32_t *ret = &g_shd_report.ret[0];
	switch (call) {
	case PC_SET_DUTY: shield.power.setDutyCycle(leg, arg_f32(2)); break;
	case PC_SET_DUTY_RAW: shield.power.setDutyCycleRaw(leg, static_cast<uint16_t>(a)); break;
#ifdef CONFIG_SHIELD_TWIST
	case PC_CONNECT_CAPACITOR: shield.power.connectCapacitor(leg); break;
	case PC_DISCONNECT_CAPACITOR: shield.power.disconnectCapacitor(leg); break;
#endif
	case PC_CONNECT_DRIVER: shield.power.connectDriver(leg); break;
	case PC_DISCONNECT_DRIVER: shield.power.disconnectDriver(leg); break;
	case PC_SET_TRIGGER: shield.power.setTriggerValue(leg, arg_f32(2)); break;
	case PC_SET_PHASE: shield.power.setPhaseShift(leg, static_cast<int16_t>(static_cast<int32_t>(a))); break;
	case PC_SET_FREQUENCY: shield.power.setFrequency(a); break;
	case PC_GET_FREQUENCY: *ret = shield.power.getFrequency(); break;
	case PC_GET_FREQUENCY_MIN: *ret = shield.power.getFrequencyMin(); break;
	case PC_SET_DUTY_MIN: shield.power.setDutyCycleMin(leg, arg_f32(2)); break;
	case PC_SET_DUTY_MIN_RAW: shield.power.setDutyCycleMinRaw(leg, static_cast<uint16_t>(a)); break;
	case PC_SET_DUTY_MAX_RAW: shield.power.setDutyCycleMaxRaw(leg, static_cast<uint16_t>(a)); break;
	case PC_SET_DUTY_MAX: shield.power.setDutyCycleMax(leg, arg_f32(2)); break;
	case PC_GET_DUTY_MAX: *ret = float_bits(shield.power.getDutyCycleMax(leg)); break;
	case PC_GET_DUTY_MAX_RAW: *ret = shield.power.getDutyCycleMaxRaw(leg); break;
	case PC_GET_DUTY_MIN: *ret = float_bits(shield.power.getDutyCycleMin(leg)); break;
	case PC_GET_DUTY_MIN_RAW: *ret = shield.power.getDutyCycleMinRaw(leg); break;
	case PC_GET_PERIOD: *ret = shield.power.getPeriod(leg); break;
	case PC_SET_ADC_DECIM: shield.power.setAdcDecim(leg, static_cast<uint16_t>(a)); break;
	case PC_INIT_BOOST: shield.power.initBoost(leg); break;
	case PC_INIT_MODE:
		shield.power.initMode(leg, static_cast<hrtim_switch_convention_t>(a),
				      static_cast<hrtim_pwm_mode_t>(g_shd_report.arg[3]));
		break;
	case PC_INIT_BUCK: shield.power.initBuck(leg); break;
	case PC_SET_DEAD_TIME:
		shield.power.setDeadTime(leg, static_cast<uint16_t>(a), static_cast<uint16_t>(g_shd_report.arg[3]));
		break;
	default: break;
	}
}

static void run_step(uint32_t step)
{
	for (uint32_t i = 0; i < 5U; i++) {
		g_shd_report.ret[i] = 0U;
	}
	switch (step) {
	case STEP_POWER_INIT_BUCK:
		shield.power.initBuck(ALL);
		break;
	case STEP_POWER_START:
		shield.power.start(static_cast<leg_t>(g_shd_report.arg[0]));
		break;
	case STEP_POWER_STOP:
		shield.power.stop(static_cast<leg_t>(g_shd_report.arg[0]));
		break;
	case STEP_POWER_DUTY: {
		float32_t duty;
		uint32_t bits = g_shd_report.arg[1];
		memcpy(&duty, &bits, sizeof(duty));
		shield.power.setDutyCycle(static_cast<leg_t>(g_shd_report.arg[0]), duty);
		break;
	}
	case STEP_SENSOR: {
		sensor_t sensor = static_cast<sensor_t>(g_shd_report.arg[0]);
		adc_t adc = static_cast<adc_t>(g_shd_report.arg[1]);
		int8_t rc = shield.sensors.enableSensor(sensor, adc);
		g_shd_report.ret[0] = static_cast<uint32_t>(static_cast<int32_t>(rc));
		if (shield.sensors.retrieveStoredConversionType(sensor) == conversion_linear) {
			g_shd_report.ret[1] = float_bits(shield.sensors.retrieveStoredParameterValue(sensor, gain));
			g_shd_report.ret[2] = float_bits(shield.sensors.retrieveStoredParameterValue(sensor, offset));
		}
		g_shd_report.ret[3] = static_cast<uint32_t>(static_cast<int32_t>(
			shield.sensors.retrieveStoredConversionType(sensor)));
		g_shd_report.ret[4] = float_bits(
			shield.sensors.convertRawValue(sensor, static_cast<uint16_t>(g_shd_report.arg[2])));
		write_name(g_shd_report.arg[0]);
		break;
	}
	case STEP_SET_LINEAR:
		shield.sensors.setConversionParametersLinear(static_cast<sensor_t>(g_shd_report.arg[0]), arg_f32(1),
							     arg_f32(2));
		break;
	case STEP_SET_NTC:
		shield.sensors.setConversionParametersNtcThermistor(static_cast<sensor_t>(g_shd_report.arg[0]),
								    arg_f32(1), arg_f32(2), arg_f32(3), arg_f32(4));
		break;
	case STEP_CONVERT: {
		sensor_t sensor = static_cast<sensor_t>(g_shd_report.arg[0]);
		g_shd_report.ret[0] = float_bits(
			shield.sensors.convertRawValue(sensor, static_cast<uint16_t>(g_shd_report.arg[1])));
		g_shd_report.ret[1] = static_cast<uint32_t>(static_cast<int32_t>(
			shield.sensors.retrieveStoredConversionType(sensor)));
		break;
	}
	case STEP_PARAMS: {
		sensor_t sensor = static_cast<sensor_t>(g_shd_report.arg[0]);
		conversion_type_t type = shield.sensors.retrieveStoredConversionType(sensor);
		static const parameter_t linear[] = {gain, offset};
		static const parameter_t ntc[] = {r0, b, rdiv, t0};
		if (type == conversion_linear) {
			for (uint32_t i = 0; i < 2U; i++) {
				g_shd_report.ret[i] = float_bits(shield.sensors.retrieveStoredParameterValue(sensor, linear[i]));
			}
		} else if (type == conversion_therm) {
			for (uint32_t i = 0; i < 4U; i++) {
				g_shd_report.ret[i] = float_bits(shield.sensors.retrieveStoredParameterValue(sensor, ntc[i]));
			}
		}
		g_shd_report.ret[4] = static_cast<uint32_t>(static_cast<int32_t>(type));
		break;
	}
	case STEP_DEFAULT_SENSORS:
#ifdef CONFIG_SHIELD_TWIST
		if (g_shd_report.arg[0] == 1U) {
			shield.sensors.enableDefaultTwistSensors();
			break;
		}
#endif
#ifdef CONFIG_SHIELD_OWNVERTER
		if (g_shd_report.arg[0] == 2U) {
			shield.sensors.enableDefaultOwnverterSensors();
			break;
		}
#endif
		shield.sensors.enableDefaultSensors();
		break;
	case STEP_DATA_START:
		g_shd_report.ret[0] = static_cast<uint32_t>(static_cast<int32_t>(spin.data.start()));
		break;
	case STEP_POWER_CALL:
		power_call(g_shd_report.arg[0]);
		break;
	case STEP_DAC: {
		static bool dac_init[3];
		uint32_t dac = g_shd_report.arg[0];
		if (dac >= 1U && dac <= 2U) {
			if (!dac_init[dac]) {
				spin.dac.initConstValue(static_cast<uint8_t>(dac));
				dac_init[dac] = true;
			}
			spin.dac.setConstValue(static_cast<uint8_t>(dac), 1, g_shd_report.arg[1]);
		}
		break;
	}
	case STEP_READ: {
		/* arg1 = path: 0 getRawValues, 1 getValues, 2 peekLatestValue + getLatestValue (one path per step: the
		 * first two return what was acquired since the last fetch). */
		sensor_t sensor = static_cast<sensor_t>(g_shd_report.arg[0]);
		uint32_t n = 0;
		if (g_shd_report.arg[1] == 0U) {
			uint16_t *raw = shield.sensors.getRawValues(sensor, n);
			float32_t mean = 0.0f;
			for (uint32_t i = 0; i < n; i++) {
				mean += raw[i];
			}
			g_shd_report.ret[0] = n;
			g_shd_report.ret[1] = float_bits(n ? mean / n : -1.0f);
		} else if (g_shd_report.arg[1] == 1U) {
			float32_t *v = shield.sensors.getValues(sensor, n);
			float32_t mean = 0.0f;
			for (uint32_t i = 0; i < n; i++) {
				mean += v[i];
			}
			g_shd_report.ret[0] = n;
			g_shd_report.ret[2] = float_bits(n ? mean / n : -1.0f);
		} else {
			g_shd_report.ret[3] = float_bits(shield.sensors.peekLatestValue(sensor));
			uint8_t valid = 0xFF;
			g_shd_report.ret[4] = float_bits(shield.sensors.getLatestValue(sensor, &valid));
			g_shd_report.x[1] = valid;
		}
		break;
	}
	case STEP_TRIGGER_TEMP:
#ifdef CONFIG_SHIELD_TWIST
		shield.sensors.triggerTwistTempMeas(static_cast<sensor_t>(g_shd_report.arg[0]));
#else
		spin.data.triggerAcquisition(static_cast<adc_t>(g_shd_report.arg[1]));
#endif
		break;
	case STEP_OWN_TEMP:
#ifdef CONFIG_SHIELD_OWNVERTER
		shield.sensors.setOwnverterTempMeas(static_cast<ownverter_temp_sensor_t>(g_shd_report.arg[0]));
#endif
		break;
	case STEP_ADC_CONFIG: {
		adc_t adc = static_cast<adc_t>(g_shd_report.arg[0]);
		if (g_shd_report.arg[1] == 1U) {
			spin.data.configureTriggerSource(adc, TRIG_PWM);
			spin.data.configureDiscontinuousMode(adc, 1);
		} else {
			spin.data.configureTriggerSource(adc, TRIG_SOFTWARE);
		}
		break;
	}
	case STEP_NAME:
		write_name(g_shd_report.arg[0]);
		break;
	case STEP_NGND:
#if SHD_HAS_NGND
		if (g_shd_report.arg[0] != 0U) {
			shield.ngnd.turnOn();
		} else {
			shield.ngnd.turnOff();
		}
#endif
		break;
	default:
		break;
	}
}

void loop_background_task()
{
	if (g_shd_report.req_seq != g_shd_report.ack_seq) {
		run_step(g_shd_report.step);
		g_shd_report.ack_seq = g_shd_report.req_seq;
	}
	task.suspendBackgroundMs(10);
}

int main(void)
{
	/* The Safety API is not under test here (app.overlay): its trips stay unarmed, before any PWM output. */
	(void)safety_disarm();
	g_shd_report.layout = REPORT_LAYOUT;
	g_shd_report.sensor_count = SENSOR_COUNT;
	g_shd_report.has_ngnd = SHD_HAS_NGND;
	g_shd_report.req_seq = 0U;
	g_shd_report.ack_seq = 0U;
	g_shd_report.magic = REPORT_MAGIC;
	uint32_t background = task.createBackground(loop_background_task);
	task.startBackground(background);
	return 0;
}
