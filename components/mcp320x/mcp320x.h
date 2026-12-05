#pragma once

#include <cmath>
#include <vector>

#include "esphome/components/sensor/sensor.h"
#include "esphome/components/spi/spi.h"
#include "esphome/core/component.h"
#include "esphome/core/hal.h"

namespace esphome {
namespace mcp320x {

enum MCP320XModel : uint8_t {
  MCP320X_MODEL_3204 = 0,
  MCP320X_MODEL_3208 = 1,
};

/// Full-scale count of the 12-bit result. Datasheet equation 4-1:
/// digital output code = 4096 * VIN / VREF.
static const float MCP320X_FULL_SCALE = 4096.0f;
/// Mid-scale code, VREF / 2 - where a CT's bias divider sits.
static const int32_t MCP320X_MID_SCALE = 2048;

class MCP320X : public Component,
                public spi::SPIDevice<spi::BIT_ORDER_MSB_FIRST, spi::CLOCK_POLARITY_LOW, spi::CLOCK_PHASE_LEADING,
                                      spi::DATA_RATE_1MHZ> {  // 1 MHz is safe down to VDD = 2.7V, 2 MHz needs 5V
 public:
  void setup() override;
  void dump_config() override;
  float get_setup_priority() const override;

  void set_model(MCP320XModel model) { this->model_ = model; }

  /// Run one conversion and return the raw 12-bit result (0..4095).
  /// @param code the D2..D0 channel selection bits
  /// @param single_ended the SGL/DIFF bit
  uint16_t read_raw(uint8_t code, bool single_ended);

  /// Take over the polling of a component so that it gets a measurement window
  /// to itself. Components that sample in loop() (ct_clamp and friends) each
  /// add an SPI read per loop iteration, so running several at once divides the
  /// achievable sample rate between them. Giving each one an exclusive slot
  /// keeps every channel at the full rate.
  ///
  /// @param window the component's measuring window in ms, or 0 if unknown.
  /// Only used to turn the conversions counted in its slot into a rate, so
  /// that components with different windows can be compared fairly.
  void add_sequenced_component(PollingComponent *component, uint32_t window = 0) {
    this->sequenced_.push_back(component);
    this->sequenced_windows_.push_back(window);
  }
  void set_slot_duration(uint32_t slot_duration) { this->slot_duration_ = slot_duration; }

  /// Length of one full round. Zero - the default - keeps the slots evenly
  /// spaced, so a round simply takes slot_duration * component count. A larger
  /// value turns the sequencer into a burst: every component is triggered
  /// slot_duration apart, then it idles until the cycle is up. Useful when the
  /// channels are compared against each other and should be sampled close
  /// together. On the YAML side this is the sequencer's update_interval.
  void set_cycle_duration(uint32_t cycle_duration) { this->cycle_duration_ = cycle_duration; }

  /// Time the analog chain needs after boot before readings are meaningful -
  /// a coupling capacitor charging through the divider, for instance. Until it
  /// has passed the sequencer stays idle and sample() reports NAN, so nothing
  /// publishes a settling value as if it were a measurement. Zero disables it.
  void set_settle_time(uint32_t settle_time) { this->settle_time_ = settle_time; }
  bool is_settled() const { return this->settled_; }

  /// Length of a consumer's measuring window and the mains frequency, both
  /// only used to report the derived numbers - nothing is timed by them.
  void set_window_duration(uint32_t window_duration) { this->window_duration_ = window_duration; }
  void set_mains_frequency(float mains_frequency) { this->mains_frequency_ = mains_frequency; }

  /// Optional diagnostic: the smallest number of conversions any single slot
  /// of the last full round managed. The expected rate is a calculation; this
  /// is the measurement, and the two parting company is worth seeing.
  void set_samples_sensor(sensor::Sensor *samples_sensor) { this->samples_sensor_ = samples_sensor; }

 protected:
  void stop_sequenced_pollers_();
  void start_sequencer_();
  void advance_sequencer_();

  MCP320XModel model_{MCP320X_MODEL_3208};
  std::vector<PollingComponent *> sequenced_;
  /// Measuring window of each sequenced component, 0 where unknown.
  std::vector<uint32_t> sequenced_windows_;
  uint32_t slot_duration_{0};
  uint32_t cycle_duration_{0};
  uint32_t settle_time_{0};
  size_t slot_index_{0};
  bool settled_{true};

  uint32_t window_duration_{0};
  float mains_frequency_{50.0f};

  sensor::Sensor *samples_sensor_{nullptr};
  /// Conversions since the current slot was triggered.
  uint32_t reads_{0};
  /// Smallest slot count seen so far in the round being assembled. Only the
  /// fallback for when no component's window is known.
  uint32_t round_min_reads_{UINT32_MAX};
  /// Lowest conversion rate (per second) of the round being assembled, over
  /// the slots whose window is known. Zero windows are skipped: a slot whose
  /// length is unknown cannot be compared with the others.
  float round_min_rate_{INFINITY};
  /// False until a slot has actually been triggered - the count before that
  /// belongs to the settle time, not to a measuring window.
  bool window_open_{false};
  bool first_round_logged_{false};
};

}  // namespace mcp320x
}  // namespace esphome
