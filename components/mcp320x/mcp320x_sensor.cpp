#include "mcp320x_sensor.h"

#include <cmath>

#include "esphome/core/log.h"

namespace esphome {
namespace mcp320x {

static const char *const TAG = "mcp320x.sensor";

float MCP320XSensor::get_setup_priority() const { return setup_priority::DATA; }

void MCP320XSensor::dump_config() {
  LOG_SENSOR("", "MCP320X Sensor", this);
  if (this->single_ended_) {
    ESP_LOGCONFIG(TAG, "  Channel: CH%u (single-ended)", this->code_);
  } else {
    const uint8_t low = static_cast<uint8_t>(this->code_ & 0xFE);
    const bool inverted = (this->code_ & 0x01) != 0;
    ESP_LOGCONFIG(TAG, "  Channel: CH%u/CH%u (differential, IN+ = CH%u)", low, low + 1,
                  inverted ? low + 1 : low);
  }
  ESP_LOGCONFIG(TAG,
                "  Reference Voltage: %.2fV\n"
                "  Raw: %s",
                this->reference_voltage_, YESNO(this->raw_));
  if (this->center_)
    ESP_LOGCONFIG(TAG, "  Centered on mid-scale: YES");
  LOG_UPDATE_INTERVAL(this);
}

float MCP320XSensor::sample() {
  // Still settling: report nothing rather than a value that only looks like a
  // measurement. ct_clamp skips NAN samples, and a sensor publishing NAN shows
  // as unknown instead of a wrong reading.
  if (!this->parent_->is_settled())
    return NAN;

  const uint16_t raw = this->parent_->read_raw(this->code_, this->single_ended_);
  // ct_clamp sums x and x^2 in float and takes E[x^2] - E[x]^2. Around the
  // 1.65 V mid rail both terms are ~2.7 V^2 while a small current is a few
  // uV^2, so most of the precision cancels out. Shifting by mid-scale leaves
  // the variance as it is and keeps the sums near zero.
  const int32_t counts = this->center_ ? static_cast<int32_t>(raw) - MCP320X_MID_SCALE : raw;
  // Datasheet equation 4-1: code = 4096 * VIN / VREF
  return counts * this->reference_voltage_ / MCP320X_FULL_SCALE;
}

void MCP320XSensor::update() {
  if (!this->parent_->is_settled()) {
    this->publish_state(NAN);
    return;
  }
  if (this->raw_) {
    this->publish_state(this->parent_->read_raw(this->code_, this->single_ended_));
    return;
  }
  this->publish_state(this->sample());
}

}  // namespace mcp320x
}  // namespace esphome
