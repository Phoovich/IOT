#pragma once
#include <stdint.h>

// A digital input that changes its stable level only after the raw level has held
// for hold_ms. Starts stable at initial_level, so boot does not report a change.
class Debouncer {
 public:
  Debouncer(bool initial_level, uint32_t hold_ms)
      : stable_(initial_level), candidate_(initial_level), hold_ms_(hold_ms) {}

  // Feed one raw reading; true when this reading changed the stable level.
  bool update(bool raw_level, uint32_t now_ms);
  bool level() const { return stable_; }

 private:
  bool stable_;
  bool candidate_;
  uint32_t candidate_since_ms_ = 0;
  uint32_t hold_ms_;
};
