#include <Arduino.h>
#include <Wire.h>

constexpr uint8_t SDA_PIN = 21;
constexpr uint8_t SCL_PIN = 47;

// Idle I2C lines must read HIGH (GY-521 has on-board pull-ups). LOW means unwired, unpowered, or shorted.
static void print_line_levels() {
  pinMode(SDA_PIN, INPUT);
  pinMode(SCL_PIN, INPUT);
  delay(5);
  Serial.printf("idle: SDA(GPIO%u)=%d SCL(GPIO%u)=%d\n", SDA_PIN, digitalRead(SDA_PIN), SCL_PIN,
                digitalRead(SCL_PIN));
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  print_line_levels();
  Wire.begin(SDA_PIN, SCL_PIN, 50000);
  Wire.setTimeOut(50);
}

void loop() {
  const uint32_t t0 = millis();
  Serial.print("scan:");
  for (uint8_t addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      Serial.printf(" 0x%02X", addr);
    }
  }
  Serial.printf("  (%lu ms)\n", static_cast<unsigned long>(millis() - t0));
  delay(1000);
}
