"""Definitions shared by the mcp320x hub and its sensor platform.

Both need the class declarations and the channel-code arithmetic. Keeping them
here rather than in __init__.py avoids a circular import: the hub creates
MCP320XSensor instances for its `channels:`, while the sensor platform needs
MCP320X for its `mcp320x_id:`.
"""

import esphome.codegen as cg
from esphome.components import sensor, spi, voltage_sampler
import esphome.config_validation as cv
from esphome.const import (
    CONF_CHANNEL,
    CONF_ID,
    CONF_MODE,
    CONF_NAME,
    CONF_REFERENCE_VOLTAGE,
    CONF_UPDATE_INTERVAL,
    DEVICE_CLASS_CURRENT,
    STATE_CLASS_MEASUREMENT,
    UNIT_AMPERE,
)

CONF_SAMPLE_DURATION = "sample_duration"
CONF_CENTER = "center"

# A zero-length window or slot validates as a time period but measures
# nothing: ct_clamp publishes NAN for an empty window.
positive_not_null_ms = cv.All(
    cv.positive_not_null_time_period, cv.positive_time_period_milliseconds
)

mcp320x_ns = cg.esphome_ns.namespace("mcp320x")
MCP320XModel = mcp320x_ns.enum("MCP320XModel")
MCP320X = mcp320x_ns.class_("MCP320X", cg.Component, spi.SPIDevice)
MCP320XSensor = mcp320x_ns.class_(
    "MCP320XSensor",
    sensor.Sensor,
    cg.PollingComponent,
    voltage_sampler.VoltageSampler,
    cg.Parented.template(MCP320X),
)

# Declared locally rather than imported from ct_clamp's platform module: this is
# only a MockObjClass, the header comes in via AUTO_LOAD, and it keeps us
# independent of how that platform is organised.
ct_clamp_ns = cg.esphome_ns.namespace("ct_clamp")
CTClampSensor = ct_clamp_ns.class_("CTClampSensor", sensor.Sensor, cg.PollingComponent)

MODELS = {
    "MCP3204": MCP320XModel.MCP320X_MODEL_3204,
    "MCP3208": MCP320XModel.MCP320X_MODEL_3208,
}

CONF_POLARITY = "polarity"

MODE_SINGLE = "single"
MODE_DIFFERENTIAL = "differential"
MODES = (MODE_SINGLE, MODE_DIFFERENTIAL)

POLARITY_NORMAL = "normal"
POLARITY_INVERTED = "inverted"
POLARITIES = (POLARITY_NORMAL, POLARITY_INVERTED)

# Single-ended channels available per model (datasheet tables 5-1 and 5-2).
# Differential pairs are half of that.
CHANNEL_COUNT = {"MCP3204": 4, "MCP3208": 8}

# The mode/polarity options every channel accepts, wherever it is configured.
CHANNEL_MODE_SCHEMA = cv.Schema(
    {
        cv.Optional(CONF_MODE, default=MODE_SINGLE): cv.one_of(*MODES, lower=True),
        cv.Optional(CONF_POLARITY, default=POLARITY_NORMAL): cv.one_of(
            *POLARITIES, lower=True
        ),
    }
)


def channel_code(config, number_key):
    """Return the (D2..D0 selection bits, single_ended) pair for a channel."""
    if config[CONF_MODE] == MODE_SINGLE:
        return config[number_key], True
    # Table 5-2: the pair index selects CHn/CHn+1, the LSB swaps IN+ and IN-.
    return (
        (config[number_key] << 1) | (config[CONF_POLARITY] == POLARITY_INVERTED),
        False,
    )


def validate_channel_number(model, config, number_key):
    """Reject channels the model does not have. Raises cv.Invalid."""
    channels = CHANNEL_COUNT[model]
    number = config[number_key]

    if config[CONF_MODE] == MODE_SINGLE:
        if number >= channels:
            raise cv.Invalid(
                f"The {model} has {channels} single-ended channels, "
                f"so '{number_key}' must be 0..{channels - 1}",
                path=[number_key],
            )
    else:
        pairs = channels // 2
        if number >= pairs:
            raise cv.Invalid(
                f"The {model} has {pairs} differential pairs, "
                f"so '{number_key}' must be 0..{pairs - 1}",
                path=[number_key],
            )


CONF_DEFAULTS = "defaults"
CONF_ADC_ID = "adc_id"

# Keys that must differ per channel and therefore make no sense as a default.
DEFAULTS_FORBIDDEN = (CONF_CHANNEL, CONF_ID, CONF_NAME, CONF_ADC_ID)

# One CT measuring channel. The hub creates two objects from it: an internal
# MCP320XSensor as the sampling source, and the ct_clamp reading it.
CHANNEL_SCHEMA = (
    sensor.sensor_schema(
        CTClampSensor,
        unit_of_measurement=UNIT_AMPERE,
        accuracy_decimals=3,
        device_class=DEVICE_CLASS_CURRENT,
        state_class=STATE_CLASS_MEASUREMENT,
    )
    .extend(
        {
            cv.GenerateID(CONF_ADC_ID): cv.declare_id(MCP320XSensor),
            cv.Required(CONF_CHANNEL): cv.int_range(min=0, max=7),
            cv.Optional(CONF_REFERENCE_VOLTAGE): cv.voltage,
            cv.Optional(CONF_SAMPLE_DURATION, default="200ms"): positive_not_null_ms,
            # Off by default because it shifts the readings near zero: the
            # float error it removes is part of every existing calibration.
            cv.Optional(CONF_CENTER, default=False): cv.boolean,
        }
    )
    .extend(CHANNEL_MODE_SCHEMA)
    .extend(cv.polling_component_schema("60s"))
)


async def _register_channel(hub, config, sequenced=False):
    """Create the ADC sampler and the ct_clamp reading it. Returns the clamp.

    `sequenced` says the hub will drive this channel's update() from a slot.
    """
    adc = cg.new_Pvariable(config[CONF_ADC_ID])
    await cg.register_parented(adc, hub)
    # The clamp drives the sampling through sample(); the ADC sensor must not
    # publish on its own.
    await cg.register_component(adc, {CONF_UPDATE_INTERVAL: cv.update_interval("never")})

    code, single_ended = channel_code(config, CONF_CHANNEL)
    cg.add(adc.set_code(code))
    cg.add(adc.set_single_ended(single_ended))
    cg.add(adc.set_reference_voltage(config[CONF_REFERENCE_VOLTAGE]))
    cg.add(adc.set_raw(False))
    cg.add(adc.set_center(config[CONF_CENTER]))

    clamp = await sensor.new_sensor(config)
    # A sequenced channel is driven by the hub, which stops its poller at
    # setup - so the configured interval never fires. Registering it as
    # "never" makes dump_config say so, instead of printing an interval that
    # looks authoritative and is not. It also closes the small gap between
    # call_setup() and the deferred stop_poller().
    await cg.register_component(
        clamp,
        {**config, CONF_UPDATE_INTERVAL: cv.update_interval("never")}
        if sequenced
        else config,
    )
    cg.add(clamp.set_source(adc))
    cg.add(clamp.set_sample_duration(config[CONF_SAMPLE_DURATION]))
    return clamp
