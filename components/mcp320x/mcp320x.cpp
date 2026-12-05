#include "mcp320x.h"

#include <algorithm>
#include <cinttypes>
#include <cmath>

#include "esphome/core/helpers.h"
#include "esphome/core/log.h"

namespace esphome {
namespace mcp320x {

static const char *const TAG = "mcp320x";

float MCP320X::get_setup_priority() const { return setup_priority::HARDWARE; }

void MCP320X::setup() {
  this->spi_setup();

  // This component sets up before the sensors do (HARDWARE vs DATA priority),
  // and PollingComponent::call_setup() starts the poller. Defer to the first
  // loop() so that stop_poller() actually sticks. That has to happen right
  // away even when settling, otherwise the components keep polling - and
  // colliding - throughout the settle time.
  if (!this->sequenced_.empty())
    this->defer([this]() { this->stop_sequenced_pollers_(); });

  if (this->settle_time_ == 0) {
    if (!this->sequenced_.empty())
      this->defer([this]() { this->start_sequencer_(); });
    return;
  }

  this->settled_ = false;
  this->set_timeout("mcp320x_settle", this->settle_time_, [this]() {
    this->settled_ = true;
    ESP_LOGD(TAG, "Analog chain settled after %" PRIu32 "ms", this->settle_time_);
    if (!this->sequenced_.empty())
      this->start_sequencer_();
  });
}

void MCP320X::stop_sequenced_pollers_() {
  for (auto *component : this->sequenced_)
    component->stop_poller();
}

void MCP320X::start_sequencer_() {
  if (this->cycle_duration_ == 0) {
    // Evenly spaced: a plain interval never drifts.
    this->set_interval("mcp320x_sequencer", this->slot_duration_, [this]() { this->advance_sequencer_(); });
    return;
  }
  // Burst: advance_sequencer_() reschedules itself, so it can insert the idle
  // time once it has worked through the list.
  this->set_timeout("mcp320x_sequencer", this->slot_duration_, [this]() { this->advance_sequencer_(); });
}

void MCP320X::advance_sequencer_() {
  // reads_ has been counting since the PREVIOUS component was triggered, so it
  // is that component's window that just ended - not the one about to start.
  // A round is only complete once that last window has been folded in, which
  // is one call after slot_index_ wrapped.
  const size_t count = this->sequenced_.size();
  const bool round_complete = this->window_open_ && this->slot_index_ == 0;
  if (this->window_open_) {
    this->round_min_reads_ = std::min(this->round_min_reads_, this->reads_);
    // Components can have windows of different lengths, so the counts are only
    // comparable as rates. The window that just ended belongs to the slot
    // before the one about to start.
    const uint32_t window = this->sequenced_windows_[(this->slot_index_ + count - 1) % count];
    if (window != 0)
      this->round_min_rate_ = std::min(this->round_min_rate_, this->reads_ * 1000.0f / window);
  }
  this->reads_ = 0;
  this->window_open_ = true;

  if (round_complete) {
    // With a known window the figure is the leanest RATE, expressed as
    // conversions per the longest window - for uniform windows that is exactly
    // the leanest slot's count. Without one, the raw count is all there is.
    const bool have_rate = std::isfinite(this->round_min_rate_) && this->window_duration_ != 0;
    const float conversions =
        have_rate ? this->round_min_rate_ * this->window_duration_ / 1000.0f : static_cast<float>(this->round_min_reads_);
    if (this->samples_sensor_ != nullptr)
      this->samples_sensor_->publish_state(conversions);
    if (!this->first_round_logged_) {
      this->first_round_logged_ = true;
      if (have_rate) {
        ESP_LOGI(TAG, "Sequencer: %.0f conversions in the leanest window of the first round (%.0f SPS over %" PRIu32
                      "ms)",
                 conversions, this->round_min_rate_, this->window_duration_);
      } else {
        ESP_LOGI(TAG, "Sequencer: %.0f conversions in the leanest window of the first round", conversions);
      }
    }
    this->round_min_reads_ = UINT32_MAX;
    this->round_min_rate_ = INFINITY;
  }

  this->sequenced_[this->slot_index_]->update();
  this->slot_index_ = (this->slot_index_ + 1) % this->sequenced_.size();

  if (this->cycle_duration_ == 0)
    return;  // the interval drives us

  uint32_t delay = this->slot_duration_;
  if (this->slot_index_ == 0) {
    // Just triggered the last component - idle for the rest of the cycle.
    delay = this->cycle_duration_ - this->slot_duration_ * (this->sequenced_.size() - 1);
  }
  this->set_timeout("mcp320x_sequencer", delay, [this]() { this->advance_sequencer_(); });
}

void MCP320X::dump_config() {
  ESP_LOGCONFIG(TAG,
                "MCP320X:\n"
                "  Model: %s",
                this->model_ == MCP320X_MODEL_3208 ? "MCP3208" : "MCP3204");
  LOG_PIN("  CS Pin: ", this->cs_);
  if (this->settle_time_ != 0)
    ESP_LOGCONFIG(TAG, "  Settle Time: %" PRIu32 "ms", this->settle_time_);
  if (!this->sequenced_.empty()) {
    const uint32_t round_time = this->cycle_duration_ != 0
                                    ? this->cycle_duration_
                                    : static_cast<uint32_t>(this->slot_duration_ * this->sequenced_.size());
    const uint32_t burst = static_cast<uint32_t>(this->slot_duration_ * this->sequenced_.size());
    ESP_LOGCONFIG(TAG, "  Sequencer: %u components, %" PRIu32 "ms slot, %" PRIu32 "ms per round (%s)",
                  static_cast<unsigned>(this->sequenced_.size()), this->slot_duration_, round_time,
                  this->cycle_duration_ != 0 ? "burst" : "evenly spaced");
    // Evenly spaced, the rounds run back to back - a "burst" would always read
    // 100 % and say nothing about the measuring load.
    if (this->cycle_duration_ != 0) {
      ESP_LOGCONFIG(TAG, "    Burst: %u x %" PRIu32 "ms = %" PRIu32 "ms every %" PRIu32 "ms (%.0f%% occupied)",
                    static_cast<unsigned>(this->sequenced_.size()), this->slot_duration_, burst, round_time,
                    burst * 100.0f / round_time);
    }
    if (this->window_duration_ != 0) {
      // Whole mains periods matter: a leftover part-cycle keeps the DC offset
      // from averaging out and skews the RMS.
      ESP_LOGCONFIG(TAG, "    Window: %" PRIu32 "ms = %.2f mains periods at %.0fHz", this->window_duration_,
                    this->window_duration_ * this->mains_frequency_ / 1000.0f, this->mains_frequency_);
    }
    // How many conversions that window actually manages is measured, not
    // assumed - it goes to the log at the end of the first round, and to the
    // samples_per_window sensor if one is configured.
  }
}

uint16_t MCP320X::read_raw(uint8_t code, bool single_ended) {
  // Datasheet figure 6-1: five leading zeros, then the start bit, so that the
  // 12 result bits land in the second and third received byte.
  // One transfer_array() is a single SPI transaction; three transfer_byte()
  // calls would be three, and the per-transaction overhead dwarfs the 24 bits
  // of payload. That overhead directly limits how often a voltage_sampler
  // consumer such as ct_clamp can sample.
  uint8_t buffer[3] = {
      static_cast<uint8_t>(0x04 |                          // start bit
                           (single_ended ? 0x02 : 0x00) |  // SGL/DIFF
                           ((code & 0x04) >> 2)),          // D2
      static_cast<uint8_t>((code & 0x03) << 6),            // D1, D0
      0x00,
  };

  this->enable();
  this->transfer_array(buffer, sizeof(buffer));
  this->disable();
  // Counts every conversion, including any sensor polling outside the
  // sequencer - those share the same loop time, so they belong in the figure.
  this->reads_++;

  return encode_uint16(buffer[1] & 0x0F, buffer[2]);
}

}  // namespace mcp320x
}  // namespace esphome
