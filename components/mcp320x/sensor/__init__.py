import esphome.codegen as cg
from esphome.components import sensor
import esphome.config_validation as cv
from esphome.const import (
    CONF_ACCURACY_DECIMALS,
    CONF_DEVICE_CLASS,
    CONF_ID,
    CONF_MODEL,
    CONF_NUMBER,
    CONF_RAW,
    CONF_REFERENCE_VOLTAGE,
    CONF_UNIT_OF_MEASUREMENT,
    DEVICE_CLASS_VOLTAGE,
    STATE_CLASS_MEASUREMENT,
    UNIT_VOLT,
)
from esphome.core import CORE
import esphome.final_validate as fv

from ..channel import (
    CHANNEL_MODE_SCHEMA,
    MCP320X,
    MCP320XSensor,
    channel_code,
    validate_channel_number,
)

AUTO_LOAD = ["voltage_sampler"]
DEPENDENCIES = ["mcp320x"]

CONF_MCP320X_ID = "mcp320x_id"

_SENSOR_SCHEMA = (
    sensor.sensor_schema(
        MCP320XSensor,
        unit_of_measurement=UNIT_VOLT,
        accuracy_decimals=3,
        device_class=DEVICE_CLASS_VOLTAGE,
        state_class=STATE_CLASS_MEASUREMENT,
    )
    .extend(
        {
            cv.GenerateID(CONF_MCP320X_ID): cv.use_id(MCP320X),
            cv.Required(CONF_NUMBER): cv.int_range(min=0, max=7),
            cv.Optional(CONF_REFERENCE_VOLTAGE): cv.voltage,
            cv.Optional(CONF_RAW, default=False): cv.boolean,
        }
    )
    .extend(CHANNEL_MODE_SCHEMA)
    .extend(cv.polling_component_schema("60s"))
)


def _apply_raw(config):
    """A raw sensor reports 0..4095 counts, not volts - drop the voltage metadata."""
    if not config[CONF_RAW]:
        return config
    config = dict(config)
    config[CONF_UNIT_OF_MEASUREMENT] = ""
    config[CONF_ACCURACY_DECIMALS] = 0
    config.pop(CONF_DEVICE_CLASS, None)
    return config


CONFIG_SCHEMA = cv.All(_SENSOR_SCHEMA, _apply_raw)


def _final_validate(config):
    full_config = fv.full_config.get()
    hub_path = full_config.get_path_for_id(config[CONF_MCP320X_ID])[:-1]
    hub_config = full_config.get_config_for_path(hub_path)
    validate_channel_number(str(hub_config[CONF_MODEL]), config, CONF_NUMBER)
    return config


FINAL_VALIDATE_SCHEMA = _final_validate


def _reference_voltage(config):
    """Per-sensor VREF, falling back to the one configured on the hub."""
    if (reference_voltage := config.get(CONF_REFERENCE_VOLTAGE)) is not None:
        return reference_voltage
    hub_path = CORE.config.get_path_for_id(config[CONF_MCP320X_ID])[:-1]
    return CORE.config.get_config_for_path(hub_path)[CONF_REFERENCE_VOLTAGE]


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_parented(var, config[CONF_MCP320X_ID])
    await cg.register_component(var, config)
    await sensor.register_sensor(var, config)

    code, single_ended = channel_code(config, CONF_NUMBER)
    cg.add(var.set_code(code))
    cg.add(var.set_single_ended(single_ended))
    cg.add(var.set_reference_voltage(_reference_voltage(config)))
    cg.add(var.set_raw(config[CONF_RAW]))
