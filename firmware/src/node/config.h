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
constexpr uint32_t SAMPLE_PERIOD_MS = 20;  // 50 Hz MPU + LDR samples; one window per publish period
constexpr uint32_t HALL_DEBOUNCE_MS = 300;
constexpr uint16_t MQTT_KEEPALIVE_S = 15;
constexpr uint16_t MQTT_BUFFER_BYTES = 512;

// Set in H3 from measured covered vs lit readings
constexpr uint16_t LIGHT_OK_MIN = 1500;
