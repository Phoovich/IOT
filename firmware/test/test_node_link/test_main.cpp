#include <string.h>
#include <unity.h>

#include "node_link.h"

void setUp() {}
void tearDown() {}

// Topic literals, not the TOPIC_* macros: these are the §1.3 names the gateway and backend send.
static void apply(LinkState& s, const char* topic, const char* payload, uint32_t now_ms) {
  link_apply(s, topic, reinterpret_cast<const uint8_t*>(payload), strlen(payload), now_ms);
}

static void assert_state(const LinkState& want, const LinkState& got) {
  TEST_ASSERT_EQUAL(want.cmd_on, got.cmd_on);
  TEST_ASSERT_EQUAL_UINT32(want.cmd_at_ms, got.cmd_at_ms);
  TEST_ASSERT_EQUAL(want.seated, got.seated);
  TEST_ASSERT_EQUAL_UINT32(want.seated_at_ms, got.seated_at_ms);
  TEST_ASSERT_EQUAL(want.gw_online, got.gw_online);
}

void test_boot_state_has_no_cmd_and_nobody_seated() {
  LinkState s;
  TEST_ASSERT_FALSE(s.cmd_on);
  TEST_ASSERT_FALSE(s.seated);
  TEST_ASSERT_TRUE(s.gw_online);
}

void test_fan_cmd_sets_cmd_and_time() {
  LinkState s;
  apply(s, "desk/fan/cmd", "{\"fan_on_int\":1,\"reason\":\"DROWSY\"}", 5000);
  TEST_ASSERT_TRUE(s.cmd_on);
  TEST_ASSERT_EQUAL_UINT32(5000, s.cmd_at_ms);
  apply(s, "desk/fan/cmd", "{\"fan_on_int\":0,\"reason\":\"AWAY\"}", 6000);
  TEST_ASSERT_FALSE(s.cmd_on);
  TEST_ASSERT_EQUAL_UINT32(6000, s.cmd_at_ms);
}

void test_desk_env_sets_seated_and_time() {
  LinkState s;
  apply(s, "desk/gw/desk_env", "{\"dist_cm\":54.2,\"seated_int\":1,\"too_close_int\":0,\"temp_c\":31.1}", 7000);
  TEST_ASSERT_TRUE(s.seated);
  TEST_ASSERT_EQUAL_UINT32(7000, s.seated_at_ms);
  TEST_ASSERT_FALSE(s.cmd_on);
}

void test_desk_env_with_null_fields_still_reads_seated() {
  LinkState s;
  apply(s, "desk/gw/desk_env", "{\"dist_cm\":null,\"seated_int\":1,\"too_close_int\":0,\"temp_c\":null}", 7000);
  TEST_ASSERT_TRUE(s.seated);
}

void test_gw_status_offline_then_online() {
  LinkState s;
  apply(s, "desk/gw/status", "online", 1000);
  TEST_ASSERT_TRUE(s.gw_online);
  apply(s, "desk/gw/status", "offline", 2000);
  TEST_ASSERT_FALSE(s.gw_online);
  apply(s, "desk/gw/status", "online", 3000);
  TEST_ASSERT_TRUE(s.gw_online);
}

void test_gw_status_only_offline_blocks() {
  LinkState s;
  apply(s, "desk/gw/status", "offline", 1000);
  apply(s, "desk/gw/status", "", 2000);  // retained message cleared
  TEST_ASSERT_TRUE(s.gw_online);
  apply(s, "desk/gw/status", "offline", 3000);
  apply(s, "desk/gw/status", "\"offline\"", 4000);  // JSON-quoted is not the plain string
  TEST_ASSERT_TRUE(s.gw_online);
}

void test_malformed_json_leaves_state_untouched() {
  LinkState s;
  apply(s, "desk/fan/cmd", "{\"fan_on_int\":1}", 1000);
  apply(s, "desk/gw/desk_env", "{\"seated_int\":1}", 1000);
  const LinkState before = s;
  apply(s, "desk/fan/cmd", "not json", 2000);
  apply(s, "desk/fan/cmd", "{\"fan_on_int\":0", 2000);
  apply(s, "desk/gw/desk_env", "\xff\xfe", 2000);
  assert_state(before, s);
}

void test_missing_fan_on_int_leaves_state_untouched() {
  LinkState s;
  apply(s, "desk/fan/cmd", "{\"fan_on_int\":1}", 1000);
  const LinkState before = s;
  apply(s, "desk/fan/cmd", "{\"reason\":\"OFF\"}", 2000);
  assert_state(before, s);
}

void test_out_of_range_or_wrong_type_leaves_state_untouched() {
  LinkState s;
  apply(s, "desk/gw/desk_env", "{\"seated_int\":1}", 1000);
  const LinkState before = s;
  apply(s, "desk/gw/desk_env", "{\"seated_int\":2}", 2000);
  apply(s, "desk/gw/desk_env", "{\"seated_int\":\"0\"}", 2000);
  apply(s, "desk/gw/desk_env", "{\"seated_int\":null}", 2000);
  assert_state(before, s);
}

void test_unknown_topic_is_noop() {
  LinkState s;
  apply(s, "desk/fan/cmd", "{\"fan_on_int\":1}", 1000);
  const LinkState before = s;
  apply(s, "desk/vision/state", "{\"fan_on_int\":0,\"seated_int\":1}", 2000);
  apply(s, "desk/fan/cmd/extra", "{\"fan_on_int\":0}", 2000);
  apply(s, "desk/gw/status/x", "offline", 2000);
  assert_state(before, s);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_boot_state_has_no_cmd_and_nobody_seated);
  RUN_TEST(test_fan_cmd_sets_cmd_and_time);
  RUN_TEST(test_desk_env_sets_seated_and_time);
  RUN_TEST(test_desk_env_with_null_fields_still_reads_seated);
  RUN_TEST(test_gw_status_offline_then_online);
  RUN_TEST(test_gw_status_only_offline_blocks);
  RUN_TEST(test_malformed_json_leaves_state_untouched);
  RUN_TEST(test_missing_fan_on_int_leaves_state_untouched);
  RUN_TEST(test_out_of_range_or_wrong_type_leaves_state_untouched);
  RUN_TEST(test_unknown_topic_is_noop);
  return UNITY_END();
}
