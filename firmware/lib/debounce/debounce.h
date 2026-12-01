#pragma once
#include <stdint.h>

class Debouncer {
 public:
  Debouncer(bool initial_level, uint32_t hold_ms)
      : stable_(initial_level), candidate_(initial_level), hold_ms_(hold_ms) {}

  bool level_changed(bool raw_level, uint32_t now_ms);
  bool level() const { return stable_; }

 private:
  bool stable_;
  bool candidate_;
  uint32_t candidate_since_ms_ = 0;
  uint32_t hold_ms_;
};
