// H5 bench test: toggle the KY-019 relay on GPIO5 at 1 Hz, 50 times.
// Pass: 50 clicks, fan (or module LED) follows, and exactly one BOOT line in serial.
#include <Arduino.h>
#include <esp_system.h>

#include "../node/config.h"

constexpr int TOGGLES = 50;

void setup() {
  pinMode(PIN_RELAY, OUTPUT);
  digitalWrite(PIN_RELAY, LOW);
  Serial.begin(115200);
  const uint32_t t0 = millis();
  while (!Serial && millis() - t0 < 5000) {
  }
  delay(3000);  // time to open the monitor
  Serial.printf("BOOT reset_reason=%d\n", static_cast<int>(esp_reset_reason()));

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
