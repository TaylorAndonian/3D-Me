#pragma once
// =============================================================================
// drivers.h — TMC2209 drivers in STANDALONE step/dir mode (no UART)
//
// The UART link is not used. Each driver runs on its hardware defaults:
//   * microstepping from its MS1/MS2 pins (board v1.0):
//       motor 1 / azimuth (U3): MS1=GND, MS2=GND -> 1/8
//       motor 2 / polar   (U2): MS1=3V3, MS2=GND -> 1/32
//     These are the per-axis defaults az.microsteps 8 / pol.microsteps 32.
//     If the jumpers ever change, SET the matching value, or every angle is wrong.
//   * motor current from each driver's VREF potentiometer
//   * stealthChop (quiet) mode, standstill current reduction via PDN
//
// The old UART TX pin is driven HIGH (the idle level of the UART the earlier
// working firmware ran), which keeps PDN_UART at a defined level.
// =============================================================================
#include "board.h"
#include "settings.h"

class Drivers {
 public:
  void begin() {
    pinMode(PIN_TMC_TX, OUTPUT);
    digitalWrite(PIN_TMC_TX, HIGH);
    pinMode(PIN_TMC_RX, INPUT);
  }

  // There is nothing to check without UART: the drivers are assumed present.
  bool ok() const { return true; }

  String report() const {
    const Settings& s = settings.s;
    return "mode=step_dir az_ustep=" + String(s.az.microsteps) + " pol_ustep=" + String(s.pol.microsteps) +
           " current=VREF_pot";
  }
};

extern Drivers drivers;
