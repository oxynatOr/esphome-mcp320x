# Reference

[← back to the README](../README.md)

Every option, table and timing rule of `esphome-mcp320x` in one place.

ESPHome external component for the **Microchip MCP3208** (8-channel) and **MCP3204** (4-channel)
12-bit SAR A/D converters with SPI interface.

Both chips share the same command format, so one component covers them — pick the chip with
`model:`. Each channel can be read single-ended or as a pseudo-differential pair, and the result
is published either as a voltage or as raw 0..4095 counts.

Datasheet: [DS21298E](https://ww1.microchip.com/downloads/en/DeviceDoc/21298e.pdf). Layout guidance: [AN688](https://ww1.microchip.com/downloads/en/AppNotes/00688b.pdf).

## Features

- MCP3204 (4 single-ended / 2 differential) and MCP3208 (8 single-ended / 4 differential)
- Single-ended and pseudo-differential measurements, both polarities
- Voltage output (`reference_voltage`) or raw counts (`raw: true`)
- Implements `voltage_sampler`, so channels can feed components like `ct_clamp`
- Clock and SPI mode validated against the datasheet limits
- Optional sequencer that stops several sampling consumers from starving each other
- Declares CT clamp channels directly on the hub, with inheritable defaults
- Optional settling time after boot, before any reading counts

## Installation

```yaml
external_components:
  - source: github://oxynatOr/esphome-mcp320x
    components: [mcp320x]
```

Or from a local checkout:

```yaml
external_components:
  - source:
      type: local
      path: components
    components: [mcp320x]
```

## Wiring

| MCP3204/3208 | ESP        | Notes                                              |
| ------------ | ---------- | -------------------------------------------------- |
| `VDD`        | 3.3 V / 5 V | 1 µF bypass capacitor right at the pin             |
| `VREF`       | reference   | May be tied to `VDD`; sets the full-scale range    |
| `AGND`/`DGND`| GND         | Analog ground plane                                |
| `CLK`        | `clk_pin`   | SPI clock                                          |
| `DIN`        | `mosi_pin`  | MCU → ADC                                          |
| `DOUT`       | `miso_pin`  | ADC → MCU                                          |
| `CS/SHDN`    | `cs_pin`    | Any free GPIO                                      |
| `CH0..CH7`   | your signals |                                                   |

Note that a 5 V MCP3208 will drive `DOUT` at 5 V — use a level shifter or run the chip at 3.3 V
when connecting it to an ESP.

## Configuration

### Hub

```yaml
spi:
  clk_pin: GPIO18
  mosi_pin: GPIO23
  miso_pin: GPIO19

mcp320x:
  - id: adc1
    model: MCP3208
    cs_pin: GPIO27
    data_rate: 1MHz
    reference_voltage: 3.3V
```

| Option              | Default  | Description                                                                 |
| ------------------- | -------- | --------------------------------------------------------------------------- |
| `model`             | required | `MCP3204` or `MCP3208`                                                      |
| `cs_pin`            | required | Chip select                                                                 |
| `data_rate`         | `1MHz`   | SPI clock, `10kHz` .. `2MHz` (see below)                                     |
| `spi_mode`          | `MODE0`  | `MODE0` (0,0) or `MODE3` (1,1) — the chip supports no others                 |
| `reference_voltage` | `3.3V`   | Voltage at the `VREF` pin; used by every sensor that does not override it   |
| `settle_time`       | `0s`     | Time the analog chain needs after boot before readings count, see below     |
| `mains_frequency`   | `50Hz`   | Only used to check `sample_duration` against whole mains periods            |
| `samples_per_window`| —        | Optional diagnostic sensor, see below                                       |
| `sequencer`         | —        | Serialises sampling consumers, see below                                    |
| `channels`          | —        | CT channels the hub creates itself, see below                               |
| `defaults`          | —        | Values applied to every entry in `channels`                                 |

`mcp320x` is `MULTI_CONF`, so several chips can share one SPI bus with different `cs_pin`s.

### Sensor

```yaml
sensor:
  - platform: mcp320x
    mcp320x_id: adc1
    name: "Poti CH0"
    number: 0
    update_interval: 5s
```

| Option              | Default    | Description                                                              |
| ------------------- | ---------- | ------------------------------------------------------------------------ |
| `number`            | required   | Channel (single) or pair index (differential), see tables below          |
| `mode`              | `single`   | `single` or `differential`                                               |
| `polarity`          | `normal`   | `differential` only: `normal` = lower channel is IN+, `inverted` swaps   |
| `reference_voltage` | from hub   | Per-sensor override of the hub's `VREF`                                  |
| `raw`               | `false`    | Publish 0..4095 counts instead of volts                                  |

With `raw: true` the sensor reports counts, so the component clears `unit_of_measurement` and
`device_class` and sets `accuracy_decimals: 0`.

#### Channels

| `mode: single` | MCP3204     | MCP3208     |
| -------------- | ----------- | ----------- |
| `number`       | `0` .. `3`  | `0` .. `7`  |

| `mode: differential` | `number` | `polarity: normal` | `polarity: inverted` |
| -------------------- | -------- | ------------------ | -------------------- |
| both models          | `0`      | CH0 = IN+, CH1 = IN− | CH0 = IN−, CH1 = IN+ |
| both models          | `1`      | CH2 = IN+, CH3 = IN− | CH2 = IN−, CH3 = IN+ |
| MCP3208 only         | `2`      | CH4 = IN+, CH5 = IN− | CH4 = IN−, CH5 = IN+ |
| MCP3208 only         | `3`      | CH6 = IN+, CH7 = IN− | CH6 = IN−, CH7 = IN+ |

### Settling after boot

An analog front end rarely delivers valid readings the instant the chip powers up — a coupling
capacitor charging through a divider is the usual reason. `settle_time` tells the component to
hold off:

```yaml
mcp320x:
  - id: adc1
    model: MCP3208
    cs_pin: GPIO27
    settle_time: 3s
```

Until it has elapsed the sequencer stays idle and `sample()` returns NAN, so sensors publish
*unknown* rather than a settling value dressed up as a measurement. `ct_clamp` skips NAN samples
on its own. Afterwards a line appears in the log:

```
[D][mcp320x:035]: Analog chain settled after 3000ms
```

This replaces the usual workaround of a `globals:` flag set from `on_boot` and a filter lambda on
every channel discarding values until it flips — and it does better, because nothing is measured
in the first place instead of measured and thrown away.

Default is `0s`, which starts measuring immediately.

### Sequencer

Components that sample in `loop()` — `ct_clamp` is the common one — issue one SPI read per
loop iteration for the whole duration of their measurement window. ESPHome gives every poller a
random start offset at boot, so those windows overlap in an arbitrary but fixed pattern, and
**n overlapping consumers divide the achievable sample rate by n**. On a starved channel the
short window biases `rms = sqrt(mean(x²) − mean(x)²)` upwards: an idle CT clamp then reports a
few milliamps instead of zero.

The sequencer takes the listed components off their own pollers and calls each one's `update()`
in its own slot, so every channel gets the full rate:

```yaml
mcp320x:
  - id: adc1
    model: MCP3208
    cs_pin: GPIO27
    sequencer:
      slot: 250ms          # must be >= the consumers' sample_duration
      components:
        - ct_pv0
        - ct_pv1
        - ct_pv2
```

| Option            | Description                                                                        |
| ----------------- | ---------------------------------------------------------------------------------- |
| `slot`            | Time given to each component. Pick it slightly above their `sample_duration`.      |
| `components`      | IDs of the polling components to serialise, in the order they should be triggered. |
| `update_interval` | Optional. Length of one full round — see below.                                    |

The `update_interval` of the listed components is ignored once the sequencer takes over. Any
`PollingComponent` can be listed, not just `ct_clamp`.

#### Evenly spaced or burst

Without `update_interval` the slots are evenly spaced and a round simply takes
`slot × len(components)` — eight channels at 250 ms means every channel is read every 2 s. To read
less often, raise `slot`: the interval per channel is `slot × len(components)`, so 1250 ms gives
10 s per channel. This keeps the CPU load evenly spread.

With `update_interval` the sequencer turns into a burst: each component is still triggered `slot`
apart, but after the last one it idles until the interval is up.

```yaml
    sequencer:
      slot: 250ms
      update_interval: 30s   # 8 × 250 ms of measuring, then ~28 s idle
```

Use the burst when the channels are compared against each other and should be sampled close
together — with evenly spaced slots and a 30 s round, the first and last channel are almost 26 s
apart, which shows up as a difference that isn't real. `update_interval` must be at least
`slot × len(components)`; a shorter value is rejected.

### CT channels on the hub

For current clamps there is a shorter route: let the hub declare the channels. It creates the
internal ADC sampler and the `ct_clamp` for each one, and enrols them in the sequencer itself —
no `components:` list to keep in sync.

```yaml
mcp320x:
  - id: adc_hub
    model: MCP3208
    cs_pin: GPIO1
    reference_voltage: 3.3V

    sequencer:
      slot: 250ms
      update_interval: 30s

    defaults:                 # applied to every channel below
      sample_duration: 200ms
      accuracy_decimals: 3

    channels:
      - channel: 0
        id: ct0_current
        name: "PV 0"
      - channel: 1
        id: ct1_current
        name: "PV 1"
        sample_duration: 500ms       # overrides the default
        filters:
          - calibrate_linear:
              - 0.0 -> 0.0
              - 0.1768 -> 10.0
```

A channel takes everything `ct_clamp` takes — including `filters:` and `on_value:`, so
calibration and a coupled power sensor fit right in. On top of that it accepts the ADC options
`mode`, `polarity` and `reference_voltage` (the last one falling back to the hub’s).

| Option            | Description                                                              |
| ----------------- | ------------------------------------------------------------------------ |
| `channel`         | Required. Channel number, or pair index when `mode: differential`.        |
| `sample_duration` | Measuring window, default `200ms`. The sequencer’s `slot` must not be shorter. |
| `center`          | Default `false`. Hand `ct_clamp` the voltage relative to `VREF / 2`, see below. Single-ended only - rejected with `mode: differential`. |
| `defaults`        | On the hub. Any channel key except `channel`, `id`, `name` and `adc_id`.  |

`center: true` fixes a precision problem in `ct_clamp`, not in the ADC. `ct_clamp` adds up
every sample and its square in single-precision `float` and takes `E[x²] − E[x]²` at the
end. Around a 1.65 V mid rail both terms are about 2.7 V², while a small current is a few
µV², so most of the precision cancels out. Simulated for 400 ms windows (1600–3200 samples)
at no load, the result came out anywhere from 0.7 mV too low to 6.7 mV too high, depending
on where the bias sits; at around 12 mV AC it was still ±0.5 mV off. Centered on mid-scale
the sums stay near zero and the result matched exact arithmetic to about 0.01 mV.

The variance does not change when every sample moves by the same amount, so nothing else
changes: the readings near zero just become accurate. Because of that, switching it on
**moves the values an existing calibration was taken with**. The slope barely changes,
but the zero point, any idle-current correction and thresholds such as "clamp connected"
do. It is off by default for that reason; check those values before relying on it.

The `id` you give a channel is the `ct_clamp`’s — that is what `power_id:` and `on_value:`
elsewhere in your config refer to. Channels and a `components:` list can be combined; the hub’s
own channels are triggered first, the listed components after them.

Use the `sensor:` platform below instead when you want a plain voltage reading without a clamp.
Without `channels:` nothing of `ct_clamp` reaches the build — the component then loads only
`sensor` and `voltage_sampler`, so a plain ADC setup stays exactly that.

### Use as a voltage sampler

```yaml
sensor:
  - platform: mcp320x
    mcp320x_id: adc1
    id: ct_input
    number: 0
    internal: true

  - platform: ct_clamp
    id: ct_pv0
    sensor: ct_input
    name: "Current"
    sample_duration: 200ms
```

With more than one `ct_clamp` on the same chip, list them under `sequencer` as shown above.

## Hardware notes

These come straight from the datasheet and are easy to get wrong:

- **Clock rate.** Maximum 2 MHz at VDD = 5 V, 1 MHz at VDD = 2.7 V (hence the `1MHz` default).
  There is also a *minimum*: all 12 bits must be clocked out within 1.2 ms of the sample period
  (section 6.2), which works out to roughly 10 kHz. The component rejects anything outside
  10 kHz .. 2 MHz and warns above 1 MHz.
- **Source impedance.** Above ~1 kΩ the sampling capacitor no longer charges fully within the
  1.5-clock sample window; either lower `data_rate` (figure 4-2) or buffer the input with an
  op-amp (section 6.3).
- **Pseudo-differential inputs.** IN− must stay within ±100 mV of VSS; IN+ may range from IN− to
  VREF + IN−. If IN+ ≤ IN− the result is 0 (section 4.1). This mode cancels common-mode noise,
  it is not a true differential input.
- **Layout.** 1 µF bypass right at the pin, an analog ground plane, analog and digital traces
  kept apart with no traces under the chip, and a star VDD distribution (section 6.4 and AN688).

## Measured performance

Eight CT channels on one MCP3208 went from a median of 1781 SPS per channel
(upstream component, 880–3160 spread) to 8782 SPS with none below 8000 — a
factor of 2.9 with the channel-to-channel bias gone. That matters because the
reading itself depends on the rate: too few samples leave a residual DC offset
in the RMS, measured at r = −0.946 across 87 readings.

See [BENCHMARK.md](../BENCHMARK.md) for the five test series, the method and where
the overhead actually sat.

## SPI efficiency

Each conversion is a single 3-byte `transfer_array()`, not three `transfer_byte()` calls. On
ESP-IDF every `transfer_byte()` is its own `spi_device_polling_start`/`_end` cycle, and that
per-transaction overhead is far larger than the 24 bits of payload — it directly caps how often
a `voltage_sampler` consumer can sample.

## Calibration

Turning the raw Vrms a channel reports into amperes needs a measurement session,
and that session has its own toolchain in [`kalibrierung-tools/`](../kalibrierung-tools/):
it reads the Home Assistant history export, fits a line per channel, checks the
residuals per load band, and prints the finished YAML block.
[`KALIBRIERUNG.md`](../KALIBRIERUNG.md) is the step-by-step.

**A note on language.** The component, the examples and everything the toolchain
*writes* are English — the emitted YAML goes straight into a device
configuration, so it has to be. The guide and the printed protocol are still
German, because they are read and filled in at a workbench by hand. That is a
transitional state, not a design: see [`TODO-ENGLISH.md`](../TODO-ENGLISH.md) for
what is left and why the form comes last.

## Upstream

The single-transaction read is not specific to this component — ESPHome's own
`mcp3204` still issues three `transfer_byte()` calls per conversion. A patch and
a ready-to-paste pull request live in [`upstream/`](../upstream/); nothing else
here belongs upstream, and applying it means swapping no components.

## Timing checks

Two things are refused outright, because they cannot work:

- a `slot` shorter than a consumer's `sample_duration` — the window would be restarted
  before it ends
- an `update_interval` shorter than one full round (`slot × components`) — the next round
  would begin before this one finishes

Two more are only warned about, because they run but measure badly:

- **`sample_duration` that is not a whole number of mains periods.** The leftover
  part-cycle keeps the DC offset from averaging out, which skews the RMS. At 50 Hz that
  means multiples of 20 ms; set `mains_frequency: 60Hz` and it checks against 16.67 ms
  instead.
- **Measuring occupying too much of the wall clock.** Above 25 % there is little room
  left, and by 80 % Wi-Fi and the API start to starve. The sum depends on the setup:
  without a sequencer every channel polls itself, so their windows add up; with one and
  an `update_interval` the whole round is a burst inside that cycle; with one and no
  `update_interval` the rounds run back to back at `sample_duration / slot` for good.

A rule of thumb for the last one: `update_interval ≥ 4 × burst`.

`slot` may be left out when the hub declares `channels:` — it is then the longest channel
window plus 50 ms, and the derived value goes to the log. With only components listed by
`id` there is nothing to derive it from, since their `sample_duration` lives elsewhere in
the config, and leaving it out is an error.

At boot the component prints what it worked out:

```
[C][mcp320x:110]:   Sequencer: 6 components, 450ms slot, 15000ms per round (burst)
[C][mcp320x:113]:     Burst: 6 x 450ms = 2700ms every 15000ms (18% occupied)
[C][mcp320x:119]:     Window: 400ms = 20.00 mains periods at 50Hz
```

### Measuring the rate instead of assuming it

How many conversions a window actually manages is a property of the board, the framework
and the SPI driver — so the component counts them rather than quoting a number. At the end
of the first round it logs the leanest slot:

```
[I][mcp320x:075]: Sequencer: 3520 conversions in the leanest window of the first round (8800 SPS over 400ms)
```

For a continuous view, add the optional sensor. It publishes the smallest slot of every
completed round, so a starved channel shows up as a dip:

```yaml
mcp320x:
  - id: adc1
    model: MCP3208
    cs_pin: GPIO27
    samples_per_window:
      name: "ADC samples per window"
```

This counts raw conversions. `ct_clamp` logs its own figure at DEBUG, which is lower: it
drops samples equal to the previous one and does not count those, so at low signal levels
it understates the rate.

When the sequenced components have different `sample_duration`s, the slots are compared as
rates and the figure is expressed per the longest window, so a short window is not mistaken
for a starved one. The window of a component listed under `components:` is read from its
`sample_duration`; where it has none, that slot is left out of the comparison, because its
conversion count says nothing about a window of unknown length. A component that does not
sample in `loop()` therefore should not carry a `sample_duration` it does not use.

## Conversion

The raw 12-bit code follows datasheet equation 4-1:

```
code = 4096 × VIN / VREF      →      VIN = code × VREF / 4096
```

## Example

- [`examples/pve-energy-monitor.yaml`](../examples/pve-energy-monitor.yaml) — eight CT channels on one
  MCP3208: hub with `channels:`, `defaults:`, `settle_time:` and the sequencer.
- [`examples/mcp3208-ct-x.yaml`](../examples/mcp3208-ct-x.yaml) — the per-channel package it includes,
  adding power, daily energy and clamp status on top of a hub channel. The status is a numeric code
  (`0` no clamp, `1` connected idle, `2` active); the text sensor derived from it is translated
  through substitutions, so automations keep working in any language.
- [`examples/mcp3208-ct.yaml`](../examples/mcp3208-ct.yaml) — the same readout built on ESPHome's
  built-in `mcp3204` component instead, for anyone who would rather not add an external component.
  It creates the ADC sampler and the `ct_clamp` itself, and trades the sequencer for staggered
  update intervals — which costs roughly two thirds of the sample rate, so its thresholds have to
  be measured separately.
- [`examples/mcp320x.yaml`](../examples/mcp320x.yaml) — plain voltage measuring, no CT clamps.
