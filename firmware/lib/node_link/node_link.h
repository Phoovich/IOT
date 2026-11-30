#pragma once
#include <stddef.h>
#include <stdint.h>

struct LinkState {
  bool cmd_on = false;
  uint32_t cmd_at_ms = 0;
  bool seated = false;
  uint32_t seated_at_ms = 0;
  bool gw_reported_offline = false;
};

void link_apply(LinkState& state, const char* topic, const uint8_t* payload, size_t len, uint32_t now_ms);
