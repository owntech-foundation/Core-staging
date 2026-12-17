!!! note ""
    Shield sensors is an API that allows to access sensors from a Spin shield easily.
    Acquiring data without a shield is done using [Data API](spin_dataAPI.md), but Shield sensors API builds on Data API to provide access to sensors by name as well as automatically configuring the parameters for the raw data conversion.

## Quick start with Shield sensor API

To enable the Twist Shield channels, indicate which shield you are using by editing the file ``platformio.ini`` to define the ``board_shield=`` and ``board_shield_version=`` commands. From there, the Shield sensors API will be available simply by including ``ShieldAPI.h`` in your code.

Using shield sensor API is done quite similarly to the [Data API](spin_dataAPI.md). The difference is that you do not have to know which pin a sensor is connected to.

For example, if you want to access the V1_LOW sensor from the Twist shield using Data API, you would have to consult the pinout of the shield and identify that it is connected to pin 29 of the Spin, then write:
```
spin.data.enableAcquisition(29);
```
However, using Shield sensor API, you just have to write:
```
shield.sensors.enableSensor(V1_LOW, ADC_1);
```

Note that ``enableSensor()`` takes the ADC explicitly: each sensor of the shield can be read by one or more ADCs (``V1_LOW`` on Twist can use ``ADC_1`` or ``ADC_2``).

Everything else should be used similarly as Data API, just replace ``spin.data`` by ``shield.sensors`` in your code, then use the sensor name instead of the pin number as a parameter for the functions:
```
shield.sensors.getLatestValue(V1_LOW);
shield.sensors.setConversionParametersLinear(V1_LOW, gain, offset);
```
A few functions have a different name than their Data API counterpart: ``convertRawValue()``, ``storeParametersInMemory()`` and ``retrieveParametersFromMemory()``.

## Auto-configuration of the API

Moreover, as Shield sensor API is aware of what sensors are available on the shield you use, it provides an auto-configuration that enables acquisition for all the sensors from the shield.

The function is named ``shield.sensors.enableDefaultSensors()``. Just call this function then start the API, and you're ready to go!

!!! Note Compatibility with older function calls
    Previous existing functions calls are still supported but are deprecated: 
    ``shield.sensors.enableDefaultTwistSensors()`` and ``shield.sensors.enableDefaultOwnverterSensors()``. 
    Both rewire to the new ``shield.sensors.enableDefaultSensors()``. 

## Stored calibration: date, origin and sensor

A calibration stored with ``storeParametersInMemory()`` keeps, beside its parameters, who made it, when, and the name of the sensor it was made for:
```
shield.sensors.setConversionParametersLinear(V1_LOW, gain, offset);
shield.sensors.storeParametersInMemory(V1_LOW, CALIBRATION_ORIGIN_USER, date);   // date: seconds since 1970-01-01 UTC
```
The board has no clock: the date comes from the caller (``0`` when unknown). The one-argument ``storeParametersInMemory(V1_LOW)`` stores the origin ``CALIBRATION_ORIGIN_UNKNOWN`` and the date ``0``.

When the sensor list is built, each stored calibration is checked against the devicetree before it is used:

| ``getCalibrationStatus()`` | Meaning | Used |
|---|---|---|
| ``CALIBRATION_DEVICETREE`` | nothing stored for the sensor's channel | the devicetree's values |
| ``CALIBRATION_STORED`` | stored for this sensor | yes |
| ``CALIBRATION_STORED_NO_METADATA`` | stored before the metadata existed, such as a factory calibration | yes, as before |
| ``CALIBRATION_SENSOR_MISMATCH`` | stored for another sensor: the sensor moved to another channel | no: the devicetree's values |
| ``CALIBRATION_OTHER_VERSION`` | stored by another storage version | no: the devicetree's values |
| ``CALIBRATION_UNREADABLE`` | stored, but cannot be read | no: the devicetree's values |

``getCalibrationOrigin()`` and ``getCalibrationDate()`` describe the calibration in use (unknown and ``0`` without metadata). ``getDefaultParameterValue()`` gives a parameter as the devicetree defines it, whatever is in use. ``forgetParametersInMemory()`` deletes the stored calibration: the sensor keeps the values in use until the next boot, then uses the devicetree's.

The metadata has its own storage entry (``CALIBRATION_METADATA``), so the storage version does not change and calibrations stored before it stay valid.

## API Reference
::: doxy.powerAPI.class
name: SensorsAPI
