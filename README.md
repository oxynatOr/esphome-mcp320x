<div align="center">

# ⚡ esphome-mcp320x

**Eight CT clamps on one SPI chip. Every channel at full speed. No fighting for the bus.**

ESPHome external component for the Microchip **MCP3208 / MCP3204** 12-bit ADC,
built for current clamps that have to be *right*, not just plausible.

![ESPHome](https://img.shields.io/badge/ESPHome-external%20component-000000?logo=esphome&logoColor=white)
![ADC](https://img.shields.io/badge/ADC-MCP3208%20%7C%20MCP3204-0b7285)
![Resolution](https://img.shields.io/badge/resolution-12%20bit-5f3dc4)
![SPS](https://img.shields.io/badge/~8800%20SPS-per%20channel-2f9e44)
![Tested](https://img.shields.io/badge/built%20on-ESP32--C5%20%C2%B7%20ESP--IDF-e8590c)

[Quick start](#-quick-start) · [Why it exists](#-why-it-exists) · [Features](#-features) ·
[Sequencer](#-the-sequencer) · [Calibration](#-calibration-toolchain) ·
[Reference](docs/REFERENCE.md) · [Docs](#-docs)

<br>

<img src="docs/benchmark-sps.svg" alt="Sample rate per channel: 1781 SPS median with the upstream component, 8782 SPS with mcp320x and the sequencer" width="880">

</div>

---

## 🔥 Why it exists

Put eight `ct_clamp` sensors on one ADC and they quietly **fight for the loop**.
Each one reads on every iteration, the windows overlap at random, and every channel
gets a fraction of the sample rate. Short windows then leave a residual DC offset in
the RMS, so an idle clamp reports a few milliamps instead of zero.

This component fixes the cause, not the symptom.

| | Stock `mcp3204` + 8× `ct_clamp` | **esphome-mcp320x** |
| --- | --- | --- |
| Median rate per channel | 1781 SPS | **8782 SPS** |
| Slowest channel | 880 SPS | **> 8000 SPS** |
| Channel-to-channel bias | yes, fixed pattern | **gone** |
| SPI per conversion | 3 transactions | **1 transaction** |

> **2.9× the sample rate**, measured on a real PV monitor. The reading depends on the
> rate (r = −0.946 over 87 readings), so this is accuracy, not a benchmark trophy.
> Method and raw numbers: [BENCHMARK.md](BENCHMARK.md).

---

## 🚀 Quick start

```yaml
external_components:
  - source: github://oxynatOr/esphome-mcp320x
    components: [mcp320x]

spi:
  clk_pin: GPIO8
  mosi_pin: GPIO10
  miso_pin: GPIO9

mcp320x:
  - id: adc
    model: MCP3208
    cs_pin: GPIO1
    settle_time: 3s            # nothing is measured while the bias rail charges
    sequencer:
      slot: 450ms              # one channel at a time, full rate each
      update_interval: 15s     # measure in a burst, then idle
    defaults:
      sample_duration: 400ms   # 20 whole mains periods at 50 Hz
    channels:
      - channel: 0
        name: "Solar 1"
      - channel: 1
        name: "Solar 2"
        filters:
          - calibrate_linear:
              - 0.0 -> 0.0
              - 1.0 -> 21.13
```

That is the whole setup: the hub creates the ADC sampler and the `ct_clamp` for every
channel and puts them in the sequencer itself. Filters, `on_value:` and `device_id:` work
on a channel as on any sensor.

Prefer a plain voltage reading?

```yaml
sensor:
  - platform: mcp320x
    mcp320x_id: adc
    name: "Poti"
    number: 0
```

---

## 🔌 Wiring

| MCP3204/3208 | ESP | Notes |
| --- | --- | --- |
| `VDD` | 3.3 V / 5 V | 1 µF bypass right at the pin |
| `VREF` | reference | may be tied to `VDD`, sets the full-scale range |
| `AGND` / `DGND` | GND | analog ground plane |
| `CLK` | `clk_pin` | SPI clock |
| `DIN` | `mosi_pin` | MCU → ADC |
| `DOUT` | `miso_pin` | ADC → MCU |
| `CS/SHDN` | `cs_pin` | any free GPIO |
| `CH0..CH7` | your signals | |

Datasheet: [DS21298E](https://ww1.microchip.com/downloads/en/DeviceDoc/21298e.pdf) ·
layout note: [AN688](https://ww1.microchip.com/downloads/en/AppNotes/00688b.pdf).
Every option of the hub, the sensor platform, the channels and the sequencer is in the
[reference](docs/REFERENCE.md).

---

## ✨ Features

- 🧠 **Sequencer**: one measuring window at a time, evenly spaced or as a burst
- 🧩 **CT channels on the hub**: no sampler/clamp pairs to keep in sync, `defaults:` for shared settings
- ⏱️ **Settle time**: no values published until the analog chain is ready
- 📈 **Measured, not assumed**: logs and publishes the sample rate each slot really achieved
- 🛡️ **Config-time safety net**: refuses what cannot work, warns about what measures badly
- 🔌 **MCP3204 and MCP3208**, single-ended and pseudo-differential, both polarities
- 🎚️ **Volts or raw counts** per sensor, `reference_voltage` per hub or channel
- 🔗 **`voltage_sampler`** implementation, so other consumers can use it too
- 🧮 **`center`** option against float32 precision loss near zero in `ct_clamp`

---

## 🎯 The sequencer

<p align="center">
  <img src="docs/sequencer.svg" alt="Without the sequencer the measuring windows of three channels overlap and each gets a third of the reads; with it, one channel measures at a time in 450 ms slots at the full rate, then the bus idles until the 15 s cycle is up" width="880">
</p>

Every component gets the bus to itself for one `slot`. Pick **evenly spaced** for a flat
CPU load, or add `update_interval` for a **burst** so all channels are sampled close
together and can be compared against each other.

At boot the component tells you what it worked out:

```
Sequencer: 6 components, 450ms slot, 15000ms per round (burst)
  Burst: 6 x 450ms = 2700ms every 15000ms (18% occupied)
  Window: 400ms = 20.00 mains periods at 50Hz
Sequencer: 3520 conversions in the leanest window of the first round (8800 SPS over 400ms)
```

### Checked before it ever flashes

| ❌ Refused | ⚠️ Warned |
| --- | --- |
| `slot` shorter than a `sample_duration` | window not a whole number of mains periods |
| `update_interval` shorter than one round | measuring occupies > 25 % (80 % starves Wi-Fi) |
| SPI mode other than 0 or 3, clock outside 10 kHz – 2 MHz | `data_rate` above 1 MHz needs VDD = 5 V |
| `center` on a differential channel | |

---

## 🧰 Calibration toolchain

Turning raw Vrms into amperes is a measurement session, and it has its own tools in
[`kalibrierung-tools/`](kalibrierung-tools/): export from Home Assistant, fit a line per
channel, check residuals per load band, and print the finished YAML block, plus the filter
comparison for the reactive current of inverters.

```text
HA export ──► cal_from_csv.py ──► per-channel fit ──► paste-ready YAML
                    │
                    └──► residuals per load band · idle current · reference cross-check
```

Step by step: [KALIBRIERUNG.md](KALIBRIERUNG.md).

---

## 🔬 Hardware notes

- **Clock:** 1 MHz is safe down to 2.7 V, 2 MHz needs 5 V. The datasheet also sets a *minimum* of about 10 kHz.
- **Source impedance:** above ~1 kΩ the sample capacitor no longer charges in time. Lower the clock or buffer the input.
- **Differential mode is pseudo-differential:** IN− within ±100 mV of VSS, and IN+ ≤ IN− reads 0.
- **5 V chip, 3.3 V ESP:** DOUT swings 5 V. Run the chip at 3.3 V or use a level shifter.
- **Layout:** 1 µF at the pin, analog ground plane, nothing routed under the chip.

---

## 📚 Docs

| | |
| --- | --- |
| [docs/REFERENCE.md](docs/REFERENCE.md) | every option, table and timing rule |
| [BENCHMARK.md](BENCHMARK.md) | five test series, method, where the overhead sat |
| [KALIBRIERUNG.md](KALIBRIERUNG.md) | calibration, step by step (German) |
| [examples/](examples/) | PV monitor with eight channels, plain ADC, built-in `mcp3204` variant |
| [upstream/](upstream/) | single-transaction patch for ESPHome's own `mcp3204` |
| [DS21298E](https://ww1.microchip.com/downloads/en/DeviceDoc/21298e.pdf) · [AN688](https://ww1.microchip.com/downloads/en/AppNotes/00688b.pdf) | Microchip datasheet and layout note |

---

<div align="center">

Made at a workbench with a lot of clamp meters.
Datasheet equation 4-1 does the rest: `VIN = code × VREF / 4096`.

</div>
