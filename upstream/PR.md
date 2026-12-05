# [mcp3204] Read a conversion in one SPI transaction

> Paste the title above into the PR title field, and everything below into the
> PR body. Target branch: **`dev`**.

---

## What does this implement/fix?

`MCP3204::read_data()` issues three `transfer_byte()` calls to move 24 bits.
On ESP-IDF each `transfer_byte()` is its own `spi_device_polling_start()` /
`spi_device_polling_end()` cycle, so a single conversion costs three
transactions' worth of overhead. That overhead is far larger than the payload
and directly caps how often a `voltage_sampler` consumer such as `ct_clamp`
can sample.

This replaces the three calls with one `transfer_array()` over a 3-byte buffer.

**No behaviour change.** `transfer_array()` is full duplex: it sends the buffer
and overwrites it with what was received, so `buffer[1]` and `buffer[2]` are
exactly the old `b0` and `b1`, and `buffer[0]` holds the response to the
command byte that the current code discards as well. The bits on the wire are
unchanged — `enable()` / `disable()` already held CS low across all three
bytes. No public API, config schema or YAML changes.

## Why it matters

Measured on an ESP32-C5 with eight `ct_clamp` channels on one MCP3208:

| | three transactions | one transaction |
| --- | --- | --- |
| cost per sample | 336 µs | 115 µs |
| one channel sampling | ~3400 SPS | ~8800 SPS |

The per-transaction overhead can be read straight out of the data. When several
`ct_clamp` windows overlapped, each additional concurrent channel cost about
250 µs of loop time per sample. Only ~24 µs of that is the transfer itself at
1 MHz, leaving ~226 µs across three transactions — roughly **75 µs per
transaction**.

The sample rate is not cosmetic for `ct_clamp`: it averages over the window to
remove the mid-rail DC offset before computing the RMS. With too few samples
that average does not converge and the residual offset leaks into the result,
biasing it high. Across 87 readings at otherwise identical configuration, the
correlation between sample rate and reported value was **r = −0.946**.

### Disclosure on the measurements

The numbers above were taken with a separate external component that performs
the same single-transaction read, on the same hardware and against the same
`ct_clamp` consumer — not with this component patched. The change proposed here
is that same change applied to `mcp3204`. I did not have a rig to re-measure
the upstream component itself before and after, and the result is bit-identical
either way, so the figures describe the mechanism rather than this exact diff.

## Types of change

- [x] Bugfix (non-breaking change which fixes an issue)
- [ ] New feature
- [ ] Breaking change
- [ ] Code quality improvement
- [ ] Other

## Test Environment

- [x] ESP32-IDF (compiled: `esp32-c5-devkitm-1`, `framework: esp-idf`)
- [ ] ESP32 (Arduino)
- [ ] ESP8266
- [ ] RP2040

Compiled before and after the change with `mcp3204` feeding a `ct_clamp`
sensor. The existing configs under `tests/components/mcp3204/` are
compile-only and need no changes; this is an internal refactor of one function.

## Example entry for `config.yaml`

Unchanged — no configuration is affected:

```yaml
spi:
  clk_pin: GPIO8
  mosi_pin: GPIO10
  miso_pin: GPIO9

mcp3204:
  - id: adc_hub
    cs_pin: GPIO1
    reference_voltage: 3.3V

sensor:
  - platform: mcp3204
    mcp3204_id: adc_hub
    id: ct_input_0
    number: 0
    internal: true
    update_interval: never

  - platform: ct_clamp
    sensor: ct_input_0
    name: "CT 0"
    sample_duration: 200ms
    update_interval: 5s
```
