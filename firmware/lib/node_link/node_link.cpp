#include "node_link.h"

#include <ArduinoJson.h>
#include <string.h>

#include "topics.h"

namespace {

// Reads a 0|1 `*_int` field (backend models.py: Literal[0, 1]). False when the payload is
// not JSON or the field is missing or out of range.
bool read_flag(const uint8_t* payload, size_t len, const char* key, bool& out) {
  JsonDocument doc;
  if (deserializeJson(doc, reinterpret_cast<const char*>(payload), len)) return false;
  JsonVariantConst v = doc[key];
  if (!v.is<int>()) return false;
  const int n = v.as<int>();
  if (n != 0 && n != 1) return false;
  out = n == 1;
  return true;
}

void apply_fan_cmd(LinkState& s, const uint8_t* payload, size_t len, uint32_t now_ms) {
  if (read_flag(payload, len, "fan_on_int", s.cmd_on)) s.cmd_at_ms = now_ms;
}

void apply_desk_env(LinkState& s, const uint8_t* payload, size_t len, uint32_t now_ms) {
  if (read_flag(payload, len, "seated_int", s.seated)) s.seated_at_ms = now_ms;
}

// Plain string, not JSON. Anything but exactly "online" (including an empty payload that
// clears the retained message) counts as offline, so a garbled status never turns the fan on.
void apply_gw_status(LinkState& s, const uint8_t* payload, size_t len, uint32_t) {
  static constexpr char ONLINE[] = "online";
  s.gw_online = len == sizeof(ONLINE) - 1 && memcmp(payload, ONLINE, len) == 0;
}

struct Route {
  const char* topic;
  void (*apply)(LinkState&, const uint8_t*, size_t, uint32_t);
};

constexpr Route ROUTES[] = {
    {TOPIC_FAN_CMD, apply_fan_cmd},
    {TOPIC_DESK_ENV, apply_desk_env},
    {TOPIC_GW_STATUS, apply_gw_status},
};

}  // namespace

void link_apply(LinkState& state, const char* topic, const uint8_t* payload, size_t len, uint32_t now_ms) {
  for (const Route& r : ROUTES) {
    if (strcmp(topic, r.topic) == 0) {
      r.apply(state, payload, len, now_ms);
      return;
    }
  }
}
