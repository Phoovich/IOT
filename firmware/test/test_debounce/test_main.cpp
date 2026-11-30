#include <unity.h>

#include "debounce.h"

void setUp() {}
void tearDown() {}

constexpr uint32_t HOLD_MS = 300;  // HALL_DEBOUNCE_MS, docs/plan.md §1.2
constexpr uint32_t STEP_MS = 5;    // how often the loop polls the pin

struct Count {
  int rises = 0;
  int falls = 0;
};

// Polls the debouncer every STEP_MS from `t` while the raw level is `level`, for `ms`.
static void hold(Debouncer& d, uint32_t& t, bool level, uint32_t ms, Count& c) {
  for (const uint32_t end = t + ms; t < end; t += STEP_MS) {
    if (d.update(level, t)) (d.level() ? c.rises : c.falls)++;
  }
}

void test_boot_reports_no_change() {
  Debouncer d(true, HOLD_MS);
  Count c;
  uint32_t t = 0;
  hold(d, t, true, 2000, c);
  TEST_ASSERT_EQUAL(0, c.rises + c.falls);
  TEST_ASSERT_TRUE(d.level());
}

void test_chatter_shorter_than_hold_gives_no_change() {
  Debouncer d(true, HOLD_MS);
  Count c;
  uint32_t t = 0;
  for (int i = 0; i < 50; i++) {
    hold(d, t, false, HOLD_MS - STEP_MS, c);
    hold(d, t, true, 20, c);
  }
  TEST_ASSERT_EQUAL(0, c.rises + c.falls);
  TEST_ASSERT_TRUE(d.level());
}

void test_level_held_for_hold_gives_one_change() {
  Debouncer d(true, HOLD_MS);
  uint32_t t = 1000;
  TEST_ASSERT_FALSE(d.update(false, t));
  TEST_ASSERT_FALSE(d.update(false, t + HOLD_MS - 1));
  TEST_ASSERT_TRUE(d.update(false, t + HOLD_MS));
  TEST_ASSERT_FALSE(d.level());
  TEST_ASSERT_FALSE(d.update(false, t + HOLD_MS + 1));
  TEST_ASSERT_FALSE(d.update(false, t + 10 * HOLD_MS));
}

// The H4 check: 20 dock/lift cycles → exactly 20 docked and 20 lifted transitions.
void test_twenty_clean_cycles_give_twenty_each_way() {
  Debouncer d(true, HOLD_MS);
  Count c;
  uint32_t t = 0;
  for (int i = 0; i < 20; i++) {
    hold(d, t, false, 1500, c);
    hold(d, t, true, 1500, c);
  }
  TEST_ASSERT_EQUAL(20, c.falls);
  TEST_ASSERT_EQUAL(20, c.rises);
}

void test_twenty_cycles_with_edge_bounce_give_twenty_each_way() {
  Debouncer d(true, HOLD_MS);
  Count c;
  uint32_t t = 0;
  for (int i = 0; i < 20; i++) {
    for (int b = 0; b < 4; b++) {  // magnet passing the sensor's threshold
      hold(d, t, false, 30, c);
      hold(d, t, true, 30, c);
    }
    hold(d, t, false, 1500, c);
    for (int b = 0; b < 4; b++) {
      hold(d, t, true, 30, c);
      hold(d, t, false, 30, c);
    }
    hold(d, t, true, 1500, c);
  }
  TEST_ASSERT_EQUAL(20, c.falls);
  TEST_ASSERT_EQUAL(20, c.rises);
}

void test_millis_wraparound() {
  Debouncer d(true, HOLD_MS);
  const uint32_t t = 0xFFFFFFFFu - 100;
  TEST_ASSERT_FALSE(d.update(false, t));
  TEST_ASSERT_FALSE(d.update(false, t + 150));  // wrapped past 0
  TEST_ASSERT_TRUE(d.update(false, t + HOLD_MS));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_boot_reports_no_change);
  RUN_TEST(test_chatter_shorter_than_hold_gives_no_change);
  RUN_TEST(test_level_held_for_hold_gives_one_change);
  RUN_TEST(test_twenty_clean_cycles_give_twenty_each_way);
  RUN_TEST(test_twenty_cycles_with_edge_bounce_give_twenty_each_way);
  RUN_TEST(test_millis_wraparound);
  return UNITY_END();
}
