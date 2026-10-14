#pragma once
// =============================================================================
// drivers.h — TMC2209 configuration over the shared single-wire UART
//
// IMPORTANT: on board v1.0 the MS1/MS2 pins set the UART address, so they
// also set a *different* default microstep mode on each driver (addr 0 -> 1/8,
// addr 1 -> 1/32). Microstepping is therefore always programmed over UART and
// read back. If that check fails, motion is refused (ERR TMC) because the
// step->degree conversion would be wrong on one axis.
// =============================================================================
#include <TMCStepper.h>
#include "board.h"
#include "settings.h"

struct DriverStatus {
  bool ok = false;
  uint8_t version = 0;
  uint16_t microsteps = 0;
  String error;
};

class Drivers {
 public:
  TMC2209Stepper az{&Serial1, TMC_R_SENSE, TMC_AZ_ADDR};
  TMC2209Stepper pol{&Serial1, TMC_R_SENSE, TMC_POL_ADDR};
  DriverStatus stAz, stPol;

  void begin() {
    Serial1.begin(TMC_BAUD, SERIAL_8N1, PIN_TMC_RX, PIN_TMC_TX);
    delay(20);
    configure();
  }

  bool ok() const { return stAz.ok && stPol.ok; }

  // (Re)apply settings to both drivers. Safe to call any time the motors are idle.
  void configure() {
    stAz = configureOne(az);
    stPol = configureOne(pol);
  }

  String report() {
    return "az=" + describe(az, stAz) + " pol=" + describe(pol, stPol);
  }

  String stallguard() {
    return "az_sg=" + String(az.SG_RESULT()) + " az_tstep=" + String(az.TSTEP()) +
           " pol_sg=" + String(pol.SG_RESULT()) + " pol_tstep=" + String(pol.TSTEP());
  }

 private:
  DriverStatus configureOne(TMC2209Stepper& d) {
    DriverStatus st;
    const Settings& s = settings.s;
    d.begin();
    st.version = d.version();
    if (st.version != 0x21) {
      st.error = "no_reply";
      return st;
    }
    d.pdn_disable(true);          // UART on PDN_UART, not power-down
    d.mstep_reg_select(true);     // microsteps from register, not MS pins
    d.I_scale_analog(false);
    d.toff(4);
    d.blank_time(24);
    d.rms_current(s.currentMa, s.holdPct / 100.0f);
    d.iholddelay(8);
    d.TPOWERDOWN(40);             // ~0.9 s before dropping to hold current
    d.microsteps(s.microsteps);
    d.en_spreadCycle(!s.stealth);
    d.pwm_autoscale(true);
    d.pwm_autograd(true);
    d.TPWMTHRS(0);
    st.microsteps = d.microsteps();
    if (st.microsteps != s.microsteps) {
      st.error = "ustep_readback";
      return st;
    }
    st.ok = true;
    return st;
  }

  String describe(TMC2209Stepper& d, const DriverStatus& st) {
    if (!st.ok) return "FAIL(" + st.error + ")";
    String r = "OK(ver=0x" + String(st.version, HEX) + ",ustep=" + String(d.microsteps()) +
               ",ma=" + String(d.rms_current());
    uint32_t drv = d.DRV_STATUS();
    if (drv & (1UL << 1)) r += ",overtemp";
    if (drv & (1UL << 0)) r += ",warn_temp";
    if (drv & ((1UL << 2) | (1UL << 3))) r += ",short_gnd";
    if (drv & ((1UL << 6) | (1UL << 7))) r += ",open_load";
    return r + ")";
  }
};

extern Drivers drivers;
