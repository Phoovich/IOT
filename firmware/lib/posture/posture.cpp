#include "posture.h"

#include <math.h>

float tilt_deg(float ax_g, float ay_g, float az_g) {
  return atan2f(ax_g, sqrtf(ay_g * ay_g + az_g * az_g)) * 180.0f / static_cast<float>(M_PI);
}

void PostureWindow::add(float ax_g, float ay_g, float az_g) {
  const float mag = sqrtf(ax_g * ax_g + ay_g * ay_g + az_g * az_g);
  tilt_sum_ += tilt_deg(ax_g, ay_g, az_g);
  n_++;
  const float delta = mag - mag_mean_;
  mag_mean_ += delta / n_;
  mag_m2_ += delta * (mag - mag_mean_);
}

float PostureWindow::mean_tilt_deg() const { return n_ ? tilt_sum_ / n_ : 0.0f; }

float PostureWindow::motion_rms() const {
  return n_ ? sqrtf(mag_m2_ / n_) : 0.0f;
}

void PostureWindow::reset() {
  n_ = 0;
  tilt_sum_ = 0;
  mag_mean_ = 0;
  mag_m2_ = 0;
}
