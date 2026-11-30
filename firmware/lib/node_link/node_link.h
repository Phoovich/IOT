#pragma once
#include <stddef.h>
#include <stdint.h>

// What the node knows about the rest of the system, from the topics it subscribes to
// (docs/plan.md §1.3: 3, 7, C1). Boot state has no command and nobody seated, so the fan guard starts OFF.
struct LinkState {
  bool cmd_on = false;
  uint32_t cmd_at_ms = 0;
  bool seated = false;
  uint32_t seated_at_ms = 0;
  bool gw_online = true;  // §1.4 blocks the fan only on an explicit "offline"
};

// Folds one inbound MQTT message into the state. A malformed payload or a missing field
// leaves the state and its timestamps unchanged; an unknown topic is a no-op.
void link_apply(LinkState& state, const char* topic, const uint8_t* payload, size_t len, uint32_t now_ms);
