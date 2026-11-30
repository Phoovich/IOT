#include <Arduino.h>
#include <PubSubClient.h>
#include <WiFi.h>

#include "config.h"
#include "debounce.h"
#include "fan_guard.h"
#include "mpu.h"
#include "node_link.h"
#include "posture.h"
#include "topics.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#endif

WiFiClient wifi;
PubSubClient mqtt(wifi);
LinkState link_state;

PostureWindow posture;
uint32_t ldr_sum = 0;
uint16_t ldr_count = 0;
uint32_t i2c_errors = 0;
uint32_t last_sample_ms = 0;
uint32_t last_report_ms = 0;
uint32_t last_mqtt_attempt_ms = 0;

Debouncer hall(true, HALL_DEBOUNCE_MS);  // re-read from the pin in setup()

static bool phone_docked() { return hall.level() == HALL_DOCKED_LEVEL; }

static void sample_sensors(uint32_t now) {
  if (now - last_sample_ms < MPU_SAMPLE_PERIOD_MS) return;
  last_sample_ms = now;
  const MpuSample s = mpu_read();
  if (s.ok) {
    posture.add(s.ax_g, s.ay_g, s.az_g);
  } else {
    i2c_errors++;
  }
  ldr_sum += analogRead(PIN_LDR);
  ldr_count++;
}

// Topic 1 once per window. A window with no MPU sample is not published: a made-up tilt
// would land in InfluxDB, while a gap shows up as STALE on the backend.
static void report_window(uint32_t now) {
  if (now - last_report_ms < PUBLISH_PERIOD_MS) return;
  last_report_ms = now;
  const uint16_t ldr_raw = ldr_count ? ldr_sum / ldr_count : 0;
  const int light = light_ok(ldr_raw) ? 1 : 0;
  Serial.printf("mpu tilt=%.2f rms=%.4f n=%u err=%lu ldr_raw=%u light_ok=%d wifi=%d mqtt=%d\n",
                posture.mean_tilt_deg(), posture.motion_rms(), posture.count(),
                static_cast<unsigned long>(i2c_errors), ldr_raw, light, WiFi.isConnected(), mqtt.connected());
  if (posture.count() && mqtt.connected()) {
    char payload[128];
    snprintf(payload, sizeof(payload),
             "{\"chair_tilt_deg\":%.2f,\"motion_rms\":%.4f,\"ldr_raw\":%u,\"light_ok_int\":%d}",
             posture.mean_tilt_deg(), posture.motion_rms(), ldr_raw, light);
    mqtt.publish(TOPIC_POSTURE_LIGHT, payload);
  }
  posture.reset();
  ldr_sum = 0;
  ldr_count = 0;
}

// Retained so a subscriber that joins later gets the current state. PubSubClient publishes
// QoS 0 only, so connect_mqtt() republishes this on every (re)connect.
static void publish_dock() {
  mqtt.publish(TOPIC_DOCK, phone_docked() ? "{\"phone_docked_int\":1}" : "{\"phone_docked_int\":0}", true);
}

static void sample_dock(uint32_t now) {
  if (!hall.update(digitalRead(PIN_HALL) == HIGH, now)) return;
  Serial.printf("docked=%d\n", phone_docked() ? 1 : 0);  // H4 counts these lines
  if (mqtt.connected()) publish_dock();
}

static void on_message(char* topic, byte* payload, unsigned int len) {
  link_apply(link_state, topic, payload, len, millis());
}

// One connect attempt; blocks at most MQTT_SOCKET_TIMEOUT_S for TCP plus the same for CONNACK.
static void connect_mqtt() {
  if (!mqtt.connect(MQTT_CLIENT_ID, TOPIC_NODE_STATUS, 1, true, "offline")) {
    Serial.printf("mqtt connect failed state=%d\n", mqtt.state());
    return;
  }
  mqtt.publish(TOPIC_NODE_STATUS, "online", true);
  mqtt.subscribe(TOPIC_FAN_CMD, 1);
  mqtt.subscribe(TOPIC_DESK_ENV, 1);
  mqtt.subscribe(TOPIC_GW_STATUS, 1);
  publish_dock();
  Serial.println("mqtt connected");
}

static void maintain_mqtt(uint32_t now) {
  if (mqtt.connected() || !WiFi.isConnected()) return;
  if (now - last_mqtt_attempt_ms < MQTT_RETRY_MS) return;
  last_mqtt_attempt_ms = now;
  connect_mqtt();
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
  pinMode(PIN_HALL, INPUT_PULLUP);  // KY-003 runs from 3.3 V (§1.2), so the pull-up is safe
  hall = Debouncer(digitalRead(PIN_HALL) == HIGH, HALL_DEBOUNCE_MS);
  analogReadResolution(12);
  if (!mpu_begin()) {
    Serial.println("mpu begin failed");
  }
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  wifi.setTimeout(MQTT_SOCKET_TIMEOUT_S);
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setKeepAlive(MQTT_KEEPALIVE_S);
  mqtt.setSocketTimeout(MQTT_SOCKET_TIMEOUT_S);
  mqtt.setBufferSize(MQTT_BUFFER_BYTES);
  mqtt.setCallback(on_message);
}

void loop() {
  apply_fan_guard();  // first, so the relay drops the moment MQTT does, even if a connect then blocks
  maintain_mqtt(millis());
  mqtt.loop();
  const uint32_t now = millis();
  sample_sensors(now);
  report_window(now);
  sample_dock(now);
}
