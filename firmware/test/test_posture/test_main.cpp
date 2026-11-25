#include <math.h>
#include <unity.h>

#include "posture.h"

void setUp() {}
void tearDown() {}

static float rad(float deg) { return deg * static_cast<float>(M_PI) / 180.0f; }

void test_flat_is_zero_tilt() { TEST_ASSERT_FLOAT_WITHIN(0.01f, 0.0f, tilt_deg(0, 0, 1)); }

void test_twenty_degree_tilt() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 20.0f, tilt_deg(sinf(rad(20)), 0, cosf(rad(20))));
}

void test_negative_tilt() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, -15.0f, tilt_deg(sinf(rad(-15)), 0, cosf(rad(-15))));
}

void test_still_sensor_has_no_motion() {
  PostureWindow w;
  for (int i = 0; i < 50; i++) w.add(sinf(rad(10)), 0, cosf(rad(10)));
  TEST_ASSERT_FLOAT_WITHIN(1e-4f, 0.0f, w.motion_rms());
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 10.0f, w.mean_tilt_deg());
}

void test_still_sensor_with_calibration_error_has_no_motion() {
  PostureWindow w;
  for (int i = 0; i < 50; i++) w.add(sinf(rad(20)) * 1.03f, 0, cosf(rad(20)) * 1.03f);
  TEST_ASSERT_FLOAT_WITHIN(1e-3f, 0.0f, w.motion_rms());
}

void test_shaking_sensor_has_motion() {
  PostureWindow w;
  for (int i = 0; i < 50; i++) w.add(0, 0, i % 2 ? 1.2f : 0.8f);
  TEST_ASSERT_FLOAT_WITHIN(1e-3f, 0.2f, w.motion_rms());
}

void test_reset_clears_window() {
  PostureWindow w;
  w.add(0, 0, 1.5f);
  w.reset();
  TEST_ASSERT_EQUAL_UINT16(0, w.count());
  TEST_ASSERT_FLOAT_WITHIN(1e-6f, 0.0f, w.motion_rms());
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_flat_is_zero_tilt);
  RUN_TEST(test_twenty_degree_tilt);
  RUN_TEST(test_negative_tilt);
  RUN_TEST(test_still_sensor_has_no_motion);
  RUN_TEST(test_still_sensor_with_calibration_error_has_no_motion);
  RUN_TEST(test_shaking_sensor_has_motion);
  RUN_TEST(test_reset_clears_window);
  return UNITY_END();
}
