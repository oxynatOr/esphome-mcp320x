#pragma once

#include "esphome/components/sensor/sensor.h"
#include "esphome/components/voltage_sampler/voltage_sampler.h"
#include "esphome/core/component.h"

#include "mcp320x.h"

namespace esphome {
namespace mcp320x {

class MCP320XSensor : public PollingComponent,
                      public sensor::Sensor,
                      public voltage_sampler::VoltageSampler,
                      public Parented<MCP320X> {
 public:
  void set_code(uint8_t code) { this->code_ = code; }
  void set_single_ended(bool single_ended) { this->single_ended_ = single_ended; }
  void set_reference_voltage(float reference_voltage) { this->reference_voltage_ = reference_voltage; }
  void set_raw(bool raw) { this->raw_ = raw; }
  /// Report sample() relative to mid-scale instead of to ground. Only for
  /// consumers that compute a variance (ct_clamp): they are blind to the
  /// shift, but their float sums lose far less precision near zero.
  void set_center(bool center) { this->center_ = center; }

  void update() override;
  void dump_config() override;
  float get_setup_priority() const override;

  /// Always returns volts - this is the VoltageSampler contract.
  float sample() override;

 protected:
  uint8_t code_{0};
  bool single_ended_{true};
  bool raw_{false};
  bool center_{false};
  float reference_voltage_{3.3f};
};

}  // namespace mcp320x
}  // namespace esphome
