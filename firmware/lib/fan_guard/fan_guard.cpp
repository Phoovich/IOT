#include "fan_guard.h"

bool fan_guard_allows(const FanGuardInput& in) {
  (void)in;
  return false;  // TODO(M2): implement §1.4; fail-safe OFF until then
}
