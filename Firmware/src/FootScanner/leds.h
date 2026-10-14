#pragma once
// =============================================================================
// leds.h — status LEDs on the PCF8574 (P6 red, P7 green, both active LOW)
//
//   green solid        ready (position referenced, idle)
//   green fast blink   moving
//   green slow blink   position restored from flash (run ZERO to be certain)
//   red slow blink     not referenced: jog to the zero pose and send ZERO
//   red solid          fault (TMC2209 UART check failed)
//   red+green          WiFi setup access point active (overlay blink)
// =============================================================================
#include <Wire.h>
#include "board.h"

enum class LedMode : uint8_t { Auto, ForceOn, ForceOff };

class Leds {
 public:
  bool present = false;
  LedMode red = LedMode::Auto, green = LedMode::Auto;

  void begin() {
    Wire.begin(PIN_SDA, PIN_SCL);
    Wire.setClock(100000);
    Wire.beginTransmission(PCF8574_ADDR);
    present = (Wire.endTransmission() == 0);
    write(false, false);
  }

  // state inputs are evaluated by the caller every loop
  void update(bool moving, int ref /*0 none,1 restored,2 set*/, bool fault, bool apMode) {
    if (!present) return;
    uint32_t t = millis();
    bool slow = (t / 500) % 2, fast = (t / 120) % 2;
    bool r = false, g = false;
    if (fault)            r = true;
    else if (moving)      g = fast;
    else if (ref == 2)    g = true;
    else if (ref == 1)    g = slow;
    else                  r = slow;
    if (apMode && ((t / 2000) % 2) && !moving) { r = slow; g = !slow; }
    if (red == LedMode::ForceOn) r = true;  else if (red == LedMode::ForceOff) r = false;
    if (green == LedMode::ForceOn) g = true; else if (green == LedMode::ForceOff) g = false;
    if (r != _r || g != _g) write(r, g);
  }

 private:
  bool _r = true, _g = true;
  void write(bool r, bool g) {
    uint8_t v = 0xFF;                      // inputs/unused stay high (quasi-bidirectional)
    if (r) v &= ~(1 << PCF_BIT_LED_RED);
    if (g) v &= ~(1 << PCF_BIT_LED_GREEN);
    Wire.beginTransmission(PCF8574_ADDR);
    Wire.write(v);
    present = (Wire.endTransmission() == 0);
    _r = r; _g = g;
  }
};

extern Leds leds;
