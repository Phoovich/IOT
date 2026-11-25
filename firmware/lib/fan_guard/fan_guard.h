#pragma once
#include <stdint.h>

constexpr uint32_t FAN_GUARD_MAX_AGE_MS = 15000;

struct FanGuardInput {
  bool cmd_on;
  uint32_t cmd_age_ms;
  bool seated;
  uint32_t seated_age_ms;
  bool gw_online;
  bool mqtt_connected;
};

// docs/plan.md §1.4: relay HIGH only when every condition holds
bool fan_guard_allows(const FanGuardInput& in);
