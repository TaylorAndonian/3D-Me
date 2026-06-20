#pragma once
#include <Wire.h>
#include "pins.h"

// =============================================================================
// io_expander.h — PCF8574 GPIO expander driver
//
// Port layout:
//   P0–P3  unused inputs  (kept HIGH)
//   P4     ENDSTOP_2      (input, active LOW = triggered)
//   P5     ENDSTOP_1      (input, active LOW = triggered)
//   P6     LED_RED        (output, active LOW = ON)
//   P7     LED_GREEN      (output, active LOW = ON)
// =============================================================================

class IOExpander {
public:
    bool begin() {
        Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);

        // Check chip is present
        Wire.beginTransmission(PCF8574_ADDR);
        if (Wire.endTransmission() != 0) {
            Serial.println("[IO] PCF8574 not found at 0x20 — check wiring");
            _ok = false;
            return false;
        }

        // Initial state: all inputs high, both LEDs off
        _port = PCF_INPUT_MASK | (1 << EXP_BIT_LED_RED) | (1 << EXP_BIT_LED_GREEN);
        _write(_port);
        _ok = true;
        Serial.println("[IO] PCF8574 OK");
        return true;
    }

    bool ok() const { return _ok; }

    // --- Endstops -----------------------------------------------------------
    // Returns true if endstop is triggered (switch closed = pin pulled LOW)
    bool endstop1() { return !_readBit(EXP_BIT_ENDSTOP_1); }
    bool endstop2() { return !_readBit(EXP_BIT_ENDSTOP_2); }

    // Read fresh byte from chip and return both endstop states atomically
    void readEndstops(bool &es1, bool &es2) {
        uint8_t val = _read();
        es1 = !(val & (1 << EXP_BIT_ENDSTOP_1));
        es2 = !(val & (1 << EXP_BIT_ENDSTOP_2));
    }

    // --- LEDs ---------------------------------------------------------------
    void setLedRed(bool on)   { _setBit(EXP_BIT_LED_RED,   !on); }  // active low
    void setLedGreen(bool on) { _setBit(EXP_BIT_LED_GREEN, !on); }

    // --- Named status patterns ----------------------------------------------
    void statusIdle()    { setLedGreen(true);  setLedRed(false); }   // green
    void statusMoving()  { setLedGreen(false); setLedRed(false);
                           // blink is handled externally if desired
                           setLedGreen(true); }                       // green solid during move
    void statusHoming()  { setLedGreen(true);  setLedRed(true);  }   // both = busy
    void statusError()   { setLedGreen(false); setLedRed(true);  }   // red
    void statusOff()     { setLedGreen(false); setLedRed(false); }

private:
    bool    _ok    = false;
    uint8_t _port  = 0xFF;   // last written value

    void _write(uint8_t val) {
        _port = val;
        Wire.beginTransmission(PCF8574_ADDR);
        Wire.write(val);
        Wire.endTransmission();
    }

    uint8_t _read() {
        if (!_ok) return 0xFF;
        Wire.requestFrom((uint8_t)PCF8574_ADDR, (uint8_t)1);
        return Wire.available() ? Wire.read() : 0xFF;
    }

    bool _readBit(uint8_t bit) {
        return (_read() >> bit) & 1;
    }

    void _setBit(uint8_t bit, bool high) {
        if (!_ok) return;
        uint8_t val = _port;
        if (high) val |=  (1 << bit);
        else      val &= ~(1 << bit);
        // Always keep input pins high
        val |= PCF_INPUT_MASK;
        _write(val);
    }
};
