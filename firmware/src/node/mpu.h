#pragma once
#include <Wire.h>
#include "config.h"

struct MpuSample {
  float ax_g;
  float ay_g;
  float az_g;
  bool ok;
};

// H2: wake (0x6B <- 0x00), burst-read 6 bytes from 0x3B, scale 16384 LSB/g
inline bool mpu_begin() {
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, I2C_CLOCK_HZ);
  Wire.setTimeOut(I2C_TIMEOUT_MS);
  return false;  // TODO(H2)
}

inline MpuSample mpu_read() {
  return MpuSample{0, 0, 0, false};  // TODO(H2)
}
