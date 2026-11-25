#include <Arduino.h>
#include <Wire.h>

void setup() {
  Serial.begin(115200);
  Wire.begin(21, 47, 50000);  // ESP32-S3: SDA=GPIO21, SCL=GPIO47
  Wire.setTimeOut(50);
}

void loop() {
  Serial.print("scan:");
  for (uint8_t addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      Serial.printf(" 0x%02X", addr);
    }
  }
  Serial.println();
  delay(1000);
}
