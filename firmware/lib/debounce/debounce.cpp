#include "debounce.h"

bool Debouncer::level_changed(bool raw_level, uint32_t now_ms) {
  if (raw_level != candidate_) {
    candidate_ = raw_level;
    candidate_since_ms_ = now_ms;
  }
  if (candidate_ == stable_ || now_ms - candidate_since_ms_ < hold_ms_) return false;
  stable_ = candidate_;
  return true;
}
