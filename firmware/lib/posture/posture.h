#pragma once
#include <stdint.h>

// Tilt of the sensor's x axis away from horizontal, in degrees (docs/plan.md H2).
float tilt_deg(float ax_g, float ay_g, float az_g);

// One reporting window: mean tilt, and the fidget level as the RMS of |a| around its
// window mean (std dev). Subtracting the window mean, not 1 g, cancels the sensor's
// static calibration error, which otherwise reads as motion at some angles.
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
  float mag_mean_ = 0;  // Welford running mean and sum of squared deviations:
  float mag_m2_ = 0;    // stable in float32, unlike E[x^2] - E[x]^2
};
