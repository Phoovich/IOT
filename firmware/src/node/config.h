#pragma once
#include <stdint.h>

// ESP32-S3-N16R8: avoid GPIO 19/20 (USB), 26-37 (flash + octal PSRAM), 0/3/45/46 (strapping), 43/44 (UART0)
constexpr uint8_t PIN_I2C_SDA = 21;
constexpr uint8_t PIN_I2C_SCL = 47;
constexpr uint8_t PIN_LDR = 4;  // ADC1_CH3
constexpr uint8_t PIN_HALL = 18;
constexpr uint8_t PIN_RELAY = 5;

constexpr uint32_t I2C_CLOCK_HZ = 50000;
constexpr uint16_t I2C_TIMEOUT_MS = 50;
constexpr uint8_t MPU_ADDR = 0x68;

constexpr uint32_t PUBLISH_PERIOD_MS = 1000;
constexpr uint32_t MPU_SAMPLE_PERIOD_MS = 20;  // 50 Hz; one PostureWindow per publish period
constexpr uint32_t HALL_DEBOUNCE_MS = 300;
constexpr bool HALL_DOCKED_LEVEL = false;  // KY-003 is active-LOW: magnet over the sensor reads LOW

// Fixed, so a reconnect takes over the broker's half-open old session at once instead of
// that session's LWT "offline" landing ~22 s later on top of the new "online".
constexpr char MQTT_CLIENT_ID[] = "focusdesk-node";
constexpr uint16_t MQTT_KEEPALIVE_S = 15;
constexpr uint16_t MQTT_SOCKET_TIMEOUT_S = 2;  // TCP connect and CONNACK wait, each (PubSubClient default 15)
constexpr uint32_t MQTT_RETRY_MS = 2000;
constexpr uint16_t MQTT_BUFFER_BYTES = 512;

// Set in H3 from measured covered vs lit readings. If H3 finds the KY-018 reads lower in
// brighter light, flip the comparison in light_ok(); nothing else reads LIGHT_OK_MIN.
constexpr uint16_t LIGHT_OK_MIN = 1500;
inline bool light_ok(uint16_t ldr_raw) { return ldr_raw >= LIGHT_OK_MIN; }
