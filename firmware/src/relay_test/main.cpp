// H5 bench test: hold the KY-019 relay on GPIO5 HIGH for HOLD_MS, then toggle it at 1 Hz, 50 times.
// The hold gives time to press a fan's own power button, which resets each time power is cut;
// such a fan stops at the first LOW, so judge the toggles by the click and the module LED.
// Pass: fan spins during the hold, 50 clicks with the LED following, and exactly one BOOT line in serial.
#include <Arduino.h>
#include <esp_system.h>

#include "../node/config.h"

constexpr int TOGGLES = 50;
constexpr uint32_t HOLD_MS = 15000;

void setup() {
  pinMode(PIN_RELAY, OUTPUT);
  digitalWrite(PIN_RELAY, LOW);
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 5000) {
  }
  delay(3000);  // time to open the monitor
  Serial.printf("BOOT reset_reason=%d\n", static_cast<int>(esp_reset_reason()));

  digitalWrite(PIN_RELAY, HIGH);
  Serial.printf("HOLD HIGH %lu s: press the fan's switch now\n", static_cast<unsigned long>(HOLD_MS / 1000));
  delay(HOLD_MS);
  digitalWrite(PIN_RELAY, LOW);
  Serial.println("HOLD done, relay LOW");
  delay(1000);

  for (int i = 1; i <= TOGGLES; ++i) {
    digitalWrite(PIN_RELAY, HIGH);
    Serial.printf("toggle %d/%d HIGH\n", i, TOGGLES);
    delay(500);
    digitalWrite(PIN_RELAY, LOW);
    Serial.printf("toggle %d/%d LOW\n", i, TOGGLES);
    delay(500);
  }
  Serial.println("DONE relay LOW");
}

void loop() {}
