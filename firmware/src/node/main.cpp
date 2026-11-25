#include <Arduino.h>
#include <ArduinoJson.h>
#include <PubSubClient.h>
#include <WiFi.h>

#include "config.h"
#include "fan_guard.h"
#include "mpu.h"
#include "posture.h"
#include "topics.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#endif

WiFiClient wifi;
PubSubClient mqtt(wifi);

struct LinkState {
  bool cmd_on = false;
  uint32_t cmd_at_ms = 0;
  bool seated = false;
  uint32_t seated_at_ms = 0;
  bool gw_online = false;
};
LinkState link_state;

PostureWindow posture;
uint32_t i2c_errors = 0;
uint32_t last_sample_ms = 0;
uint32_t last_report_ms = 0;

static void sample_posture(uint32_t now) {
  if (now - last_sample_ms < MPU_SAMPLE_PERIOD_MS) return;
  last_sample_ms = now;
  const MpuSample s = mpu_read();
  if (s.ok) {
    posture.add(s.ax_g, s.ay_g, s.az_g);
  } else {
    i2c_errors++;
  }
}

// H2 serial report; M2 replaces the print with the TOPIC_POSTURE_LIGHT publish
static void report_posture(uint32_t now) {
  if (now - last_report_ms < PUBLISH_PERIOD_MS) return;
  last_report_ms = now;
  Serial.printf("mpu tilt=%.2f rms=%.4f n=%u err=%lu\n", posture.mean_tilt_deg(), posture.motion_rms(),
                posture.count(), static_cast<unsigned long>(i2c_errors));
  posture.reset();
}

static void on_message(char* topic, byte* payload, unsigned int len) {
  // TODO(M2): parse TOPIC_FAN_CMD, TOPIC_DESK_ENV, TOPIC_GW_STATUS into link_state
}

static void ensure_connected() {
  // TODO(M2): WiFi + MQTT connect with LWT TOPIC_NODE_STATUS "offline" (QoS 1, retained),
  // publish "online", subscribe TOPIC_FAN_CMD, TOPIC_DESK_ENV, TOPIC_GW_STATUS
}

static void apply_fan_guard() {
  const uint32_t now = millis();
  FanGuardInput in{link_state.cmd_on, now - link_state.cmd_at_ms, link_state.seated,
                   now - link_state.seated_at_ms, link_state.gw_online, mqtt.connected()};
  digitalWrite(PIN_RELAY, fan_guard_allows(in) ? HIGH : LOW);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_RELAY, OUTPUT);
  digitalWrite(PIN_RELAY, LOW);
  pinMode(PIN_HALL, INPUT);
  analogReadResolution(12);
  if (!mpu_begin()) {
    Serial.println("mpu begin failed");
  }
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setKeepAlive(MQTT_KEEPALIVE_S);
  mqtt.setBufferSize(MQTT_BUFFER_BYTES);
  mqtt.setCallback(on_message);
}

void loop() {
  ensure_connected();
  mqtt.loop();
  const uint32_t now = millis();
  sample_posture(now);
  report_posture(now);
  // TODO(H3, H4, M2): sample LDR and Hall; publish TOPIC_POSTURE_LIGHT and TOPIC_DOCK
  apply_fan_guard();
}
