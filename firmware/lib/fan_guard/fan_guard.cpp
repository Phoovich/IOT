#include "fan_guard.h"

bool fan_guard_allows(const FanGuardInput& in) {
  return in.cmd_on && in.cmd_age_ms < FAN_GUARD_MAX_AGE_MS && in.seated &&
         in.seated_age_ms < FAN_GUARD_MAX_AGE_MS && in.gw_online && in.mqtt_connected;
}
