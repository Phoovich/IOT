#include "node_link.h"

#include <ArduinoJson.h>
#include <string.h>

#include "topics.h"

namespace {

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

void apply_gw_status(LinkState& s, const uint8_t* payload, size_t len, uint32_t) {
  static constexpr char OFFLINE[] = "offline";
  s.gw_reported_offline = len == sizeof(OFFLINE) - 1 && memcmp(payload, OFFLINE, len) == 0;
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

}

void link_apply(LinkState& state, const char* topic, const uint8_t* payload, size_t len, uint32_t now_ms) {
  for (const Route& r : ROUTES) {
    if (strcmp(topic, r.topic) == 0) {
      r.apply(state, payload, len, now_ms);
      return;
    }
  }
}
