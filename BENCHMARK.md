# MCP3208 + ct_clamp — sample rate benchmarks

Measurements taken on the PV energy monitor (XIAO ESP32-C5, MCP3208 over SPI,
eight `ct_clamp` instances) while working out why the readings were unstable.
The numbers below are what drove the `transfer_array` change and the sequencer.

The figure being measured is the one `ct_clamp` logs at the end of every
measuring window:

```
[D][ct_clamp]: 'PV 0 Strom' - Raw AC Value: 0.002A after 1733 different samples (8665 SPS)
```

It is the sampling rate inside one `sample_duration` window, not SPI bus
throughput. Two details matter when reading it:

- **"different samples".** `ct_clamp` discards a sample whose value equals the
  previous one and does not count it (`CTClampSensor::loop()`). The figure
  is the rate of *distinct* readings, so at low signal levels it understates the
  raw read rate.
- **SPS = num_samples / sample_duration.** 1733 samples in a 200 ms window
  become 8665 SPS.

## Setup

| | |
| --- | --- |
| ADC | MCP3208, VREF = VDD = 3.3 V |
| MCU | ESP32-C5 (Seeed XIAO), ESP-IDF |
| SPI | hardware, mode 0, 1 MHz unless stated |
| Channels | 8 single-ended, SCT-013 clamps on CH1, CH3, CH5 |
| Consumer | `ct_clamp` |
| Load | none — the inverters were idle, so true current was ~0 A |

---

## Why the sample rate matters

`ct_clamp` averages over the window to remove the mid-rail DC offset (1.65 V)
and only then computes the RMS. With too few samples that average does not
converge cleanly, the residual offset leaks into the RMS, and the reading comes
out **systematically high**.

Correlation between SPS and the reported value across 87 measurements at
otherwise identical configuration: **r = −0.946**.

| Sample rate | mean (unloaded) | range |
| --- | --- | --- |
| ≥ 650 SPS (n=50) | 0.796 | 0.677 – 0.865 |
| < 450 SPS (n=15) | 1.120 | 0.950 – 1.318 |

The error is one-sided: too few samples always push the value up, never down.

### Rating scale

At 50 Hz mains, error estimated as 1/√N:

| Rating | SPS (at 500 ms) | Samples | Points per cycle | ~error |
| --- | --- | --- | --- | --- |
| Very good | > 3500 | > 1750 | > 70 | < 2.5 % |
| Good | 2000 – 3500 | 1000 – 1750 | 40 – 70 | 2.5 – 3.5 % |
| Usable | 1000 – 2000 | 500 – 1000 | 20 – 40 | 3.5 – 4.5 % |
| Poor | < 1000 | < 500 | < 20 | > 5 % |

What counts is not the individual figure but its **consistency**: a calibration
curve taken at 4000 SPS is only valid at 4000 SPS.

---

## Series A — 15 s / 500 ms, upstream `mcp3204`

Duty cycle 8 × 500 ms / 15 s = 27 %.

| | |
| --- | --- |
| SPS median | 1781 |
| SPS range | 880 – 3160 |

**Finding:** the spread is not random but **tied to the channel**. CH7 stayed
between 880 and 1022 across all eleven measurements, CH2 sat steadily around
3070. With a fixed poller phase the measuring windows collapse onto each other
in a fixed pattern, and whoever shares a window gets fewer samples every time.

Consequence: each channel would have needed its own calibration curve.

---

## Series B — 5 s / 200 ms, upstream component

Same duty cycle at 27 %.

| | |
| --- | --- |
| SPS median | 1885 |
| SPS range | 760 – 3360 |

**Finding:** essentially equivalent to A. The rate depends on contention, not on
window length. Upside: three times as many measurements per unit time, and the
raw values came out lower (CH6 median 0.0040 instead of 0.0060).

The channel-tied bias remained, only with a different assignment.

---

## Series C — staggered intervals, upstream component, 1 MHz

Each channel gets its own `update_interval` so the windows drift against each
other instead of colliding systematically. 311 measurements:

| CH | median | mean | min | max | < 2000 |
| --- | --- | --- | --- | --- | --- |
| 0 | 3000 | 2813 | 1105 | 3200 | 6 |
| 1 | 3060 | 2772 | 1340 | 3380 | 8 |
| 2 | 3060 | 2821 | 1545 | 3325 | 6 |
| 3 | 3030 | 2838 | 1830 | 3400 | 5 |
| 4 | 3115 | 2867 | 1585 | 3285 | 5 |
| 5 | 3090 | 2893 | 1640 | 3365 | 4 |
| 6 | 2655 | 2384 | 910 | 3010 | 11 |
| 7 | 2815 | 2543 | 855 | 3160 | 7 |

| | |
| --- | --- |
| SPS median overall | 2980 |
| ≥ 3000 SPS | 46.0 % |
| ≥ 2500 SPS | 76.5 % |

**Finding:** the channel-tied bias has largely gone. CH7 went from a median of
964 in series A to 2800. **One shared calibration curve** now suffices.

Note how this differs from series A: with staggered intervals a single channel's
figures cover the full range rather than sitting at a fixed value. The bias in
series A was an artefact of the fixed phase relationship, not of the channels
themselves.

Residual bias on CH6/CH7 — see the note on unpopulated channels below.

---

## Series D — as C, but 2 MHz SPI

239 measurements:

| CH | median | mean | < 2000 |
| --- | --- | --- | --- |
| 0 | 3030 | 2841 | 1 |
| 1 | 3170 | 2950 | 4 |
| 2 | 3162 | 2923 | 3 |
| 3 | 3215 | 2967 | 3 |
| 4 | 3150 | 2895 | 2 |
| 5 | 3170 | 2823 | 4 |
| 6 | 2950 | 2672 | 7 |
| 7 | 2938 | 2774 | 3 |

| | 1 MHz | 2 MHz |
| --- | --- | --- |
| Median | 2980 | 3085 |
| Mean | 2743 | 2858 |
| ≥ 3000 SPS | 46.0 % | 56.5 % |
| ≥ 2000 SPS | — | 88.7 % |

**Finding:** only 3.5 % gain in the median — and the arithmetic says exactly why.

| | µs per sample |
| --- | --- |
| 1 MHz | 335.6 |
| 2 MHz | 324.1 |
| difference | **11.5** |

24 bits take 24 µs at 1 MHz and 12 µs at 2 MHz. The 12 µs saved is the entire
gain, to within measurement error. The SPI transfer was never the bottleneck —
it is 7 % of the loop. Everything else is component overhead.

**Caveat:** 2 MHz is out of spec for the MCP3208 at 3.3 V. The datasheet gives
2 MHz at VDD = 5 V and 1 MHz at 2.7 V; interpolated, 3.3 V allows roughly
1.2 MHz. The internal sample-and-hold gets less settling time, which can corrupt
individual conversions. Poor trade for 3.5 % more rate — the component warns
above 1 MHz for this reason.

---

## Series E — the `mcp320x` component

Replacement for upstream `mcp3204`. 70 measurements, `sample_duration` 200 ms,
`slot: 250ms`:

| CH | SPS median | raw median | clamp fitted |
| --- | --- | --- | --- |
| 0 | 8615 | 0.0090 | no |
| 1 | 9020 | 0.0030 | yes |
| 2 | 8560 | 0.0100 | no |
| 3 | 9002 | 0.0020 | yes |
| 4 | 8605 | 0.0090 | no |
| 5 | 9050 | 0.0020 | yes |
| 6 | 8350 | 0.0100 | no |
| 7 | 8705 | 0.0100 | no |

| | |
| --- | --- |
| SPS median | **8782** |
| SPS range | 8040 – 9495 |
| Standard deviation | 304 |
| ≥ 8000 SPS | **100 %** |
| Samples per window | ~1750 |
| Points per mains cycle | **175** |

**Finding:** a factor of 2.9 over the upstream component, and for the first time
without outliers — against 855 – 3520 SPS before. No channel bias left.

The sample rate question is settled: one curve covers every channel and stays
valid even when Wi-Fi or the API generate load.

---

## Overall comparison

| Series | Configuration | SPS median | Range | Channel bias |
| --- | --- | --- | --- | --- |
| A | 15 s / 500 ms, upstream | 1781 | 880 – 3160 | strong |
| B | 5 s / 200 ms, upstream | 1885 | 760 – 3360 | strong |
| C | staggered, 1 MHz, upstream | 2980 | 855 – 3400 | weak |
| D | staggered, 2 MHz, upstream | 3085 | 1080 – 3520 | weak |
| E | `mcp320x` + sequencer | **8782** | 8040 – 9495 | **none** |

---

## Where the time went

Two separate problems, with separate fixes.

### Overlapping windows

Components that sample in `loop()` issue one SPI read per loop iteration for the
whole measuring window. ESPHome gives every `PollingComponent` a random start
offset at boot (`scheduler.cpp:145-148`), so the windows overlap in an arbitrary
but fixed pattern — which is what produced the channel-tied bias in series A.

The rates divide cleanly. Whenever several windows ended within milliseconds of
each other, every channel involved was slow at once:

```
23:19:12.978  PV 7:  855 SPS
23:19:12.983  PV 6:  910 SPS
23:19:12.987  PV 0: 1105 SPS
```

One channel alone reaches ~3400 SPS, two overlapping get ~1700 each, three get
~1100. Staggering the intervals by hand (series C) makes the windows drift, which
spreads the loss around. The `sequencer:` removes it instead: it takes the
components off their own pollers and gives each an exclusive slot.

### Transaction overhead

On ESP-IDF every `transfer_byte()` is its own
`spi_device_polling_start`/`_end` cycle (`spi_esp_idf.cpp:159`). Three of them
per conversion meant three transactions for 24 bits of payload.

From the 1/n split, each additional concurrent channel cost ~250 µs of loop
time. Only 24 µs of that is the transfer itself, leaving ~226 µs of
per-transaction overhead — roughly 75 µs per transaction. Collapsing three into
one accounts for the drop from 336 µs to 115 µs per sample, and is where the
bulk of the factor 2.9 comes from.

---

## Note on unpopulated channels

In series E the raw values separate perfectly: every channel **without** a clamp
sits at 0.009 – 0.010, every channel **with** one at 0.002 – 0.003.

An open input hangs off the mid rail through 100 kΩ only and acts as a
high-impedance antenna for mains hum. A fitted clamp loads that node with its own
few hundred ohms and damps the pickup away.

For calibration only the **populated** channels count. Derive `noise_floor` from
their values (0.002 – 0.003), not from those of the open inputs.

Unpopulated channels should be commented out — they contribute nothing but
interference and consume loop time.

The plug detection in `examples/mcp3208-ct-x.yaml` is derived from exactly this
separation, so mind the direction: a channel **with** a clamp reads **lower**
than an open one. The bands there are `0 … connected_max` → connected/idle,
`connected_max … detached_max` → no clamp, above that → active.

> This also explains the residual bias on CH6/CH7 in series C and D: both are
> unpopulated, and a larger noise signal changes value more often between reads,
> which interacts with the deduplication in `ct_clamp`.

---

## Duty cycle

Without the sequencer:

```
Duty = N_channels × sample_duration / update_interval
```

| Configuration | Duty |
| --- | --- |
| 8 × 500 ms / 5 s | 80 % — Wi-Fi, API and PID starve |
| 8 × 500 ms / 15 s | 27 % — workable |
| 8 × 200 ms / 5 s | 27 % — workable |

Each instance blocks the high-frequency loop for its `sample_duration`, and
staggered `update_interval` values per channel keep the windows from colliding
systematically.

With the sequencer this calculation no longer applies. Only ever one channel
measures at a time, and the effective rate follows from `slot × channel count` —
eight channels at 250 ms means every channel is read every 2 s, at a duty cycle
of `sample_duration / slot` for that one channel rather than for all eight at
once.

---

## Reproducing

1. `logger:` at `DEBUG` with `ct_clamp: DEBUG` — the rate line is `ESP_LOGD`.
2. Run for several minutes. A single round says little, because what varies is
   the overlap pattern.
3. To tell overlap from signal level apart: reboot. The poller offsets are
   re-randomised, so an overlap-driven pattern reshuffles while a level-driven
   one stays put.
4. Cross-check by setting every channel but one to `update_interval: never`. If
   the remaining one jumps, the others were taking its samples.

## Caveats

- One board, one set of clamps, at zero load. Absolute figures will differ on
  other MCUs — an ESP32-C5 is single-core RISC-V and slower than a classic
  ESP32.
- Series A to D were recorded with the upstream component, i.e. before
  `transfer_array`.
- The ~75 µs per transaction is derived from the 1/n split, not measured
  directly with a logic analyser.
- The mid-rail settling time is not part of these numbers. Readings taken before
  the coupling capacitor has charged are invalid regardless of sample rate;
  `settle_time:` on the hub holds the sequencer off until then.
