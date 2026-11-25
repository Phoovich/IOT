#pragma once
#include <stdint.h>

// Tilt of the sensor's x axis away from horizontal, in degrees (docs/plan.md H2).
float tilt_deg(float ax_g, float ay_g, float az_g);

// One reporting window: mean tilt and RMS of (|a| - 1 g), the fidget level.
class PostureWindow {
 public:
  void add(float ax_g, float ay_g, float az_g);
  uint16_t count() const { return n_; }
  float mean_tilt_deg() const;
  float motion_rms() const;
  void reset();

 private:
  uint16_t n_ = 0;
  float tilt_sum_ = 0;
  float dev_sq_sum_ = 0;
};
