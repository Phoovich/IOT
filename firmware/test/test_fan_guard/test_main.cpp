#include <unity.h>

#include "fan_guard.h"

void setUp() {}
void tearDown() {}

static FanGuardInput all_good() { return FanGuardInput{true, 1000, true, 1000, true, true}; }

void test_boot_state_is_off() {
  FanGuardInput in{false, 0xFFFFFFFF, false, 0xFFFFFFFF, false, false};
  TEST_ASSERT_FALSE(fan_guard_allows(in));
}

void test_stale_cmd_is_off() {
  FanGuardInput in = all_good();
  in.cmd_age_ms = FAN_GUARD_MAX_AGE_MS + 1000;
  TEST_ASSERT_FALSE(fan_guard_allows(in));
}

void test_away_is_off() {
  FanGuardInput in = all_good();
  in.seated = false;
  TEST_ASSERT_FALSE(fan_guard_allows(in));
}

void test_gw_offline_is_off() {
  FanGuardInput in = all_good();
  in.gw_online = false;
  TEST_ASSERT_FALSE(fan_guard_allows(in));
}

void test_mqtt_down_is_off() {
  FanGuardInput in = all_good();
  in.mqtt_connected = false;
  TEST_ASSERT_FALSE(fan_guard_allows(in));
}

// TODO(M2): add test_all_good_is_on once fan_guard_allows is implemented

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_boot_state_is_off);
  RUN_TEST(test_stale_cmd_is_off);
  RUN_TEST(test_away_is_off);
  RUN_TEST(test_gw_offline_is_off);
  RUN_TEST(test_mqtt_down_is_off);
  return UNITY_END();
}
