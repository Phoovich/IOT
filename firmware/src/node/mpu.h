#pragma once
#include <Wire.h>

#include "config.h"

struct MpuSample {
  float ax_g;
  float ay_g;
  float az_g;
  bool ok;
};

constexpr uint8_t MPU_REG_CONFIG = 0x1A;
constexpr uint8_t MPU_REG_ACCEL_XOUT_H = 0x3B;
constexpr uint8_t MPU_REG_PWR_MGMT_1 = 0x6B;
constexpr float MPU_LSB_PER_G = 16384.0f;  // +-2 g full scale (power-on default)

inline bool mpu_write(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

inline bool mpu_begin() {
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, I2C_CLOCK_HZ);
  Wire.setTimeOut(I2C_TIMEOUT_MS);
  return mpu_write(MPU_REG_PWR_MGMT_1, 0x00)  // wake from sleep
         && mpu_write(MPU_REG_CONFIG, 0x03);  // DLPF 44 Hz: steadier tilt
}

inline MpuSample mpu_read() {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(MPU_REG_ACCEL_XOUT_H);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(MPU_ADDR, static_cast<uint8_t>(6)) != 6) {
    return MpuSample{0, 0, 0, false};
  }
  int16_t raw[3];
  for (int16_t& r : raw) {
    r = static_cast<int16_t>((Wire.read() << 8) | Wire.read());
  }
  return MpuSample{raw[0] / MPU_LSB_PER_G, raw[1] / MPU_LSB_PER_G, raw[2] / MPU_LSB_PER_G, true};
}
