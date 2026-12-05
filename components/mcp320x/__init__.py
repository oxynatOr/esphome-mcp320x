import logging

import esphome.codegen as cg
from esphome.components import sensor, spi
from esphome.components.spi import CONF_SPI_MODE
import esphome.config_validation as cv
from esphome.core import CORE
import esphome.final_validate as fv
from esphome.const import (
    CONF_CHANNEL,
    CONF_CHANNELS,
    CONF_COMPONENTS,
    CONF_DATA_RATE,
    CONF_ID,
    CONF_MODE,
    CONF_MODEL,
    CONF_REFERENCE_VOLTAGE,
    CONF_UPDATE_INTERVAL,
    ENTITY_CATEGORY_DIAGNOSTIC,
    STATE_CLASS_MEASUREMENT,
)

from .channel import (  # noqa: F401  (re-exported for the sensor platform)
    CHANNEL_SCHEMA,
    CONF_CENTER,
    CONF_DEFAULTS,
    CONF_SAMPLE_DURATION,
    DEFAULTS_FORBIDDEN,
    MCP320X,
    MCP320XSensor,
    MODE_DIFFERENTIAL,
    MODELS,
    _register_channel,
    mcp320x_ns,
    positive_not_null_ms,
    validate_channel_number,
)

CODEOWNERS = ["@oxynatOr"]
DEPENDENCIES = ["spi"]
MULTI_CONF = True


def AUTO_LOAD() -> list[str]:
    """Pull in ct_clamp only when a hub actually declares channels.

    Without `channels:` this stays a plain ADC component and nothing of
    ct_clamp reaches the build. CORE.raw_config is already populated at this
    point (config.py sets it before the validation steps run), with packages
    and substitutions resolved.
    """
    load = ["sensor", "voltage_sampler"]
    hubs = (CORE.raw_config or {}).get("mcp320x") or []
    if isinstance(hubs, dict):  # MULTI_CONF also accepts a single mapping
        hubs = [hubs]
    if any(isinstance(hub, dict) and hub.get(CONF_CHANNELS) for hub in hubs):
        load.append("ct_clamp")
    return load

_LOGGER = logging.getLogger(__name__)


# Datasheet DS21298E: max. clock 2.0 MHz at VDD = 5 V, 1.0 MHz at VDD = 2.7 V.
# Section 6.2 "Maintaining Minimum Clock Speed": the 12 data bits must be clocked
# out within 1.2 ms after the sample period, i.e. an effective minimum of 10 kHz.
MAX_DATA_RATE = 2_000_000
SAFE_DATA_RATE = 1_000_000
MIN_DATA_RATE = 10_000

# The MCP3204/3208 support SPI modes 0,0 and 1,1 only.
SUPPORTED_SPI_MODES = ("MODE0", "MODE3")

CONF_SEQUENCER = "sequencer"
CONF_SLOT = "slot"
CONF_SETTLE_TIME = "settle_time"
CONF_MAINS_FREQUENCY = "mains_frequency"
CONF_SAMPLES_PER_WINDOW = "samples_per_window"

# Headroom added to the longest measuring window when `slot` is left out. Just
# enough for the scheduler to get around to the next slot without clipping the
# window that is still running.
SLOT_HEADROOM_MS = 50

# Fraction of wall-clock time spent inside a measuring window. Measured on the
# reference build (BENCHMARK.md): 27 % is still workable, 80 % starves Wi-Fi and
# the API. Warn with headroom, because the numbers above are where it gets bad,
# not where it stays comfortable.
DUTY_WARN = 0.25
DUTY_HIGH = 0.80

# A measuring window that is not a whole number of mains periods leaves part of
# a half-cycle in the average, so the DC offset does not cancel and the RMS
# comes out skewed. Half a millisecond of slack covers rounding.
PERIOD_TOLERANCE_MS = 0.5

# Components that sample in loop() (ct_clamp and friends) issue one SPI read per
# loop iteration. Running several at once divides the achievable sample rate
# between them, which biases short-window RMS measurements. The sequencer takes
# those components off their own pollers and gives each an exclusive slot.
SEQUENCER_SCHEMA = cv.Schema(
    {
        # Optional: derived from the longest channel window plus a little
        # headroom when left out. Only possible when the hub owns the
        # channels - see _derive_slot.
        cv.Optional(CONF_SLOT): positive_not_null_ms,
        # Optional and deliberately without a default: leaving it out keeps the
        # evenly spaced behaviour, where a round simply takes slot * channels.
        cv.Optional(CONF_UPDATE_INTERVAL): positive_not_null_ms,
        # Optional: a hub with `channels:` enrols those automatically. Listing
        # components here as well appends them after the hub's own channels.
        cv.Optional(CONF_COMPONENTS): cv.ensure_list(cv.use_id(cg.PollingComponent)),
    }
)




def _derive_slot(config):
    """Fill in `slot` from the channels when it was left out.

    Deliberately only from the hub's own channels: a component listed by id
    lives elsewhere in the config and its sample_duration is not readable here,
    so guessing would risk a slot shorter than the window it has to hold.
    """
    sequencer = config.get(CONF_SEQUENCER)
    if not sequencer or CONF_SLOT in sequencer:
        return config

    channels = config.get(CONF_CHANNELS) or []
    if not channels:
        raise cv.Invalid(
            "'slot' can only be left out when the hub declares 'channels:' - "
            "components listed by id keep their sample_duration elsewhere, so "
            "there is nothing here to derive it from",
            path=[CONF_SEQUENCER, CONF_SLOT],
        )

    longest = max(
        channel[CONF_SAMPLE_DURATION].total_milliseconds for channel in channels
    )
    sequencer[CONF_SLOT] = cv.positive_time_period_milliseconds(
        f"{int(longest) + SLOT_HEADROOM_MS}ms"
    )
    _LOGGER.info(
        "mcp320x: no slot given, using %s - the longest channel window plus %dms",
        sequencer[CONF_SLOT],
        SLOT_HEADROOM_MS,
    )
    return config


def _merge_channel_defaults(config):
    """Fold `defaults:` into every channel.

    Runs on the raw dict, before CHANNEL_SCHEMA fills in its own defaults -
    afterwards a user-supplied value could no longer be told apart from one the
    schema inserted.
    """
    if not isinstance(config, dict):
        return config
    defaults = config.get(CONF_DEFAULTS)
    if not isinstance(defaults, dict):
        return config

    for key in DEFAULTS_FORBIDDEN:
        if key in defaults:
            raise cv.Invalid(
                f"'{key}' has to be unique per channel, so it cannot be a default",
                path=[CONF_DEFAULTS, key],
            )

    channels = config.get(CONF_CHANNELS)
    if isinstance(channels, dict):  # a single mapping is accepted as a list of one
        channels = config[CONF_CHANNELS] = [channels]
    if isinstance(channels, list):
        for channel in channels:
            if isinstance(channel, dict):
                for key, value in defaults.items():
                    channel.setdefault(key, value)
    return config


def _validate_channels(config):
    """Check the hub's own channels against the model and the sequencer slot."""
    channels = config.get(CONF_CHANNELS)
    if not channels:
        return config

    model = str(config[CONF_MODEL])
    for index, channel in enumerate(channels):
        try:
            validate_channel_number(model, channel, CONF_CHANNEL)
        except cv.Invalid as err:
            raise cv.Invalid(
                str(err), path=[CONF_CHANNELS, index, CONF_CHANNEL]
            ) from err
        # The chip clips a differential result at 0 whenever IN+ <= IN-, so
        # there is no mid-scale to shift by - the shift would only add 2048
        # counts of nonsense.
        if channel[CONF_CENTER] and channel[CONF_MODE] == MODE_DIFFERENTIAL:
            raise cv.Invalid(
                "'center' only works single-ended: a differential result is "
                "clipped at 0 when IN+ <= IN-, so there is no mid-scale to "
                "shift by",
                path=[CONF_CHANNELS, index, CONF_CENTER],
            )

    if sequencer := config.get(CONF_SEQUENCER):
        for index, channel in enumerate(channels):
            if sequencer[CONF_SLOT] < channel[CONF_SAMPLE_DURATION]:
                raise cv.Invalid(
                    f"slot ({sequencer[CONF_SLOT]}) is shorter than the "
                    f"sample_duration ({channel[CONF_SAMPLE_DURATION]}) of channel "
                    f"{channel[CONF_CHANNEL]}, which would restart its measurement "
                    "window before it ends",
                    path=[CONF_SEQUENCER, CONF_SLOT],
                )
    return config


def _validate_sequencer_sources(config):
    """The sequencer needs something to drive - channels, components, or both."""
    sequencer = config.get(CONF_SEQUENCER)
    if not sequencer:
        return config
    if not config.get(CONF_CHANNELS) and not sequencer.get(CONF_COMPONENTS):
        raise cv.Invalid(
            "the sequencer has nothing to drive: define 'channels:' on the hub "
            "or list existing components under 'sequencer: components:'",
            path=[CONF_SEQUENCER],
        )
    return config


def _validate_cycle(config):
    """A cycle shorter than one full round would restart it before it finishes."""
    sequencer = config.get(CONF_SEQUENCER)
    if not sequencer or CONF_UPDATE_INTERVAL not in sequencer:
        return config

    count = len(sequencer.get(CONF_COMPONENTS) or []) + len(
        config.get(CONF_CHANNELS) or []
    )
    slot_ms = sequencer[CONF_SLOT].total_milliseconds
    cycle_ms = sequencer[CONF_UPDATE_INTERVAL].total_milliseconds
    minimum = slot_ms * count
    if cycle_ms < minimum:
        raise cv.Invalid(
            f"update_interval ({cycle_ms}ms) is shorter than one full round of "
            f"{count} components at {slot_ms}ms each ({minimum}ms), so the next "
            "round would start before this one ends",
            path=[CONF_SEQUENCER, CONF_UPDATE_INTERVAL],
        )
    return config


def _sequenced_durations(config, full_config):
    """sample_duration in ms of everything the sequencer drives.

    The hub's own channels carry it directly; components listed by id live
    elsewhere in the config, which is why this needs the final-validation view.
    """
    out = [
        channel[CONF_SAMPLE_DURATION].total_milliseconds
        for channel in config.get(CONF_CHANNELS) or []
    ]
    sequencer = config.get(CONF_SEQUENCER) or {}
    for component_id in sequencer.get(CONF_COMPONENTS) or []:
        path = full_config.get_path_for_id(component_id)[:-1]
        sample_duration = full_config.get_config_for_path(path).get(CONF_SAMPLE_DURATION)
        if sample_duration is not None:
            out.append(sample_duration.total_milliseconds)
    return out


def _duty_cycle(config, durations):
    """Return (duty, description) for the configured measuring load, or None.

    Two different sums, because the sequencer changes what "at once" means:

      no sequencer  - every channel polls itself, so the windows add up and can
                      overlap; the load is the sum of sample_duration over each
                      channel's own update_interval
      sequencer     - only ever one channel measures. With update_interval the
                      whole round is a burst inside that cycle; without it the
                      rounds run back to back and the load is sample_duration
                      over slot, permanently.
    """
    channels = config.get(CONF_CHANNELS) or []
    sequencer = config.get(CONF_SEQUENCER)

    if not sequencer:
        if not channels:
            return None
        duty = sum(
            channel[CONF_SAMPLE_DURATION].total_milliseconds
            / channel[CONF_UPDATE_INTERVAL].total_milliseconds
            for channel in channels
        )
        return duty, (
            f"{len(channels)} channels each measuring on their own poller"
        )

    count = len(sequencer.get(CONF_COMPONENTS) or []) + len(channels)
    if not count:
        return None
    slot_ms = sequencer[CONF_SLOT].total_milliseconds

    if CONF_UPDATE_INTERVAL in sequencer:
        cycle_ms = sequencer[CONF_UPDATE_INTERVAL].total_milliseconds
        burst_ms = slot_ms * count
        return burst_ms / cycle_ms, (
            f"a burst of {count} x {slot_ms}ms = {burst_ms}ms "
            f"every {cycle_ms}ms"
        )

    if not durations:
        # Nothing whose measuring window we could resolve - better to say
        # nothing than to guess at the slot and report a made-up number.
        return None
    longest = max(durations)
    return longest / slot_ms, (
        f"rounds running back to back, {longest}ms of measuring per {slot_ms}ms slot"
    )


def _validate_timing(config, full_config):
    """Warn about timing that will work but measure badly.

    Everything here is a judgement call, not a misconfiguration, so none of it
    raises - the hard errors (slot vs sample_duration, cycle vs round) are
    checked elsewhere.
    """
    period_ms = 1000.0 / config[CONF_MAINS_FREQUENCY]
    odd = sorted(
        {
            duration
            for duration in _sequenced_durations(config, full_config)
            if abs(duration - round(duration / period_ms) * period_ms)
            > PERIOD_TOLERANCE_MS
        }
    )
    for duration in odd:
        _LOGGER.warning(
            "mcp320x: sample_duration %dms is not a whole number of mains periods "
            "at %gHz (%.4gms each). The leftover part-cycle keeps the DC offset "
            "from averaging out, which skews the RMS. Nearest whole counts: "
            "%dms or %dms.",
            duration,
            config[CONF_MAINS_FREQUENCY],
            period_ms,
            round(duration // period_ms * period_ms),
            round((duration // period_ms + 1) * period_ms),
        )

    durations = _sequenced_durations(config, full_config)
    if (result := _duty_cycle(config, durations)) is not None:
        duty, description = result
        if duty >= DUTY_HIGH:
            _LOGGER.warning(
                "mcp320x: measuring occupies %.0f%% of the time (%s). Above %.0f%% "
                "Wi-Fi, the API and anything else in loop() get starved. Raise "
                "update_interval, shorten sample_duration, or drop channels.",
                duty * 100,
                description,
                DUTY_HIGH * 100,
            )
        elif duty > DUTY_WARN:
            _LOGGER.warning(
                "mcp320x: measuring occupies %.0f%% of the time (%s). That still "
                "works, but leaves little room - keep it under %.0f%% (roughly "
                "update_interval >= 4 x the burst) if the device does anything "
                "else.",
                duty * 100,
                description,
                DUTY_WARN * 100,
            )
    return config


def _validate_sequencer(config, full_config):
    """A slot shorter than a consumer's sample_duration would retrigger it mid-window.

    Only for externally listed components - the hub's own channels carry their
    sample_duration right next to the slot and are checked in _validate_channels.
    """
    sequencer = config.get(CONF_SEQUENCER)
    if not sequencer:
        return config

    slot = sequencer[CONF_SLOT]
    for component_id in sequencer.get(CONF_COMPONENTS) or []:
        path = full_config.get_path_for_id(component_id)[:-1]
        sample_duration = full_config.get_config_for_path(path).get(CONF_SAMPLE_DURATION)
        if sample_duration is not None and slot < sample_duration:
            raise cv.Invalid(
                f"slot ({slot}) is shorter than the sample_duration ({sample_duration}) of "
                f"'{component_id}', which would restart its measurement window before it ends",
                path=[CONF_SEQUENCER, CONF_SLOT],
            )
    return config


def _final_validate(config):
    """Everything that needs to look up components declared elsewhere."""
    full_config = fv.full_config.get()
    _validate_sequencer(config, full_config)
    _validate_timing(config, full_config)
    return config


FINAL_VALIDATE_SCHEMA = _final_validate


def _validate_spi(config):
    data_rate = float(config[CONF_DATA_RATE])
    if data_rate > MAX_DATA_RATE:
        raise cv.Invalid(
            f"The MCP3204/3208 supports a maximum clock of {MAX_DATA_RATE / 1e6:.0f} MHz",
            path=[CONF_DATA_RATE],
        )
    if data_rate < MIN_DATA_RATE:
        raise cv.Invalid(
            f"The MCP3204/3208 needs a clock of at least {MIN_DATA_RATE / 1e3:.0f} kHz, "
            "otherwise charge bleeds off the sample capacitor during conversion "
            "(datasheet section 6.2)",
            path=[CONF_DATA_RATE],
        )
    if data_rate > SAFE_DATA_RATE:
        _LOGGER.warning(
            "MCP320X data_rate of %.1f MHz requires VDD = 5 V. At VDD = 2.7 V the "
            "maximum clock is 1 MHz",
            data_rate / 1e6,
        )

    spi_mode = str(config[CONF_SPI_MODE])
    if spi_mode not in SUPPORTED_SPI_MODES:
        raise cv.Invalid(
            "The MCP3204/3208 only supports SPI modes 0,0 and 1,1 - "
            f"use one of {', '.join(SUPPORTED_SPI_MODES)}",
            path=[CONF_SPI_MODE],
        )
    return config


CONFIG_SCHEMA = cv.All(
    _merge_channel_defaults,
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(MCP320X),
            cv.Required(CONF_MODEL): cv.enum(MODELS, upper=True),
            cv.Optional(CONF_REFERENCE_VOLTAGE, default="3.3V"): cv.voltage,
            # Zero keeps the previous behaviour: start measuring right away.
            cv.Optional(
                CONF_SETTLE_TIME, default="0s"
            ): cv.positive_time_period_milliseconds,
            # Only used to check that sample_duration covers whole mains
            # periods; nothing is generated from it.
            cv.Optional(CONF_MAINS_FREQUENCY, default="50Hz"): cv.All(
                cv.frequency, cv.Range(min=40, max=70)
            ),
            cv.Optional(CONF_SEQUENCER): SEQUENCER_SCHEMA,
            # Diagnostic: the leanest slot of the last full round, in
            # conversions. The calculated rate is an assumption; this is what
            # the hardware actually managed.
            cv.Optional(CONF_SAMPLES_PER_WINDOW): sensor.sensor_schema(
                accuracy_decimals=0,
                state_class=STATE_CLASS_MEASUREMENT,
                entity_category=ENTITY_CATEGORY_DIAGNOSTIC,
                icon="mdi:counter",
            ),
            # Validated through CHANNEL_SCHEMA after the defaults are folded in.
            cv.Optional(CONF_DEFAULTS): cv.Schema({}, extra=cv.ALLOW_EXTRA),
            cv.Optional(CONF_CHANNELS): cv.ensure_list(CHANNEL_SCHEMA),
        }
    ).extend(
        spi.spi_device_schema(
            cs_pin_required=True,
            default_data_rate=SAFE_DATA_RATE,
            default_mode="MODE0",
        )
    ),
    _validate_spi,
    _derive_slot,
    _validate_channels,
    _validate_sequencer_sources,
    _validate_cycle,
)




async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    await spi.register_spi_device(var, config)

    cg.add(var.set_model(config[CONF_MODEL]))
    cg.add(var.set_settle_time(config[CONF_SETTLE_TIME]))
    cg.add(var.set_mains_frequency(config[CONF_MAINS_FREQUENCY]))

    if (samples := config.get(CONF_SAMPLES_PER_WINDOW)) is not None:
        cg.add(var.set_samples_sensor(await sensor.new_sensor(samples)))

    sequenced = CONF_SEQUENCER in config
    clamps = []
    for channel in config.get(CONF_CHANNELS, []):
        # VREF falls back to the hub's, same as for the sensor platform.
        channel.setdefault(CONF_REFERENCE_VOLTAGE, config[CONF_REFERENCE_VOLTAGE])
        clamps.append(await _register_channel(var, channel, sequenced=sequenced))

    # Measuring window of every sequenced component in ms, 0 where it cannot be
    # read. The sequencer needs it to compare slots as rates.
    windows = [
        int(channel[CONF_SAMPLE_DURATION].total_milliseconds)
        for channel in config.get(CONF_CHANNELS, [])
    ]
    sequencer = config.get(CONF_SEQUENCER)
    external = []
    for component_id in (sequencer or {}).get(CONF_COMPONENTS) or []:
        path = CORE.config.get_path_for_id(component_id)[:-1]
        duration = CORE.config.get_config_for_path(path).get(CONF_SAMPLE_DURATION)
        external.append(int(duration.total_milliseconds) if duration is not None else 0)

    # Only for the derived numbers in dump_config and the rate log; nothing is
    # timed by it. The longest window is the honest one - it is what the slot
    # has to hold.
    if longest := max(windows + external, default=0):
        cg.add(var.set_window_duration(longest))

    if sequencer:
        cg.add(var.set_slot_duration(sequencer[CONF_SLOT]))
        if (cycle := sequencer.get(CONF_UPDATE_INTERVAL)) is not None:
            cg.add(var.set_cycle_duration(cycle))
        # The hub's own channels come first, in the order they are declared.
        for clamp, window in zip(clamps, windows, strict=True):
            cg.add(var.add_sequenced_component(clamp, window))
        for component_id, window in zip(
            sequencer.get(CONF_COMPONENTS) or [], external, strict=True
        ):
            component = await cg.get_variable(component_id)
            cg.add(var.add_sequenced_component(component, window))
