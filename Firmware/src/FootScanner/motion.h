#pragma once
// =============================================================================
// motion.h — two-axis motion in *axis degrees* using FastAccelStepper (RMT
// hardware step generation, so WiFi traffic cannot cause missed steps).
//
// No endstops: the position reference comes from ZERO (the arm is placed at the
// zero pose by hand or with JOG) or is restored from flash after a reboot.
// =============================================================================
#include <FastAccelStepper.h>
#include "board.h"
#include "settings.h"

enum class RefState : uint8_t { None = 0, Restored = 1, Set = 2 };

struct Axis {
  FastAccelStepper* st = nullptr;
  const AxisSettings* cfg = nullptr;

  float stepsPerDeg() const {
    const Settings& s = settings.s;
    return (float)s.stepsPerRev * cfg->microsteps * cfg->ratio / 360.0f;
  }
  int32_t toSteps(float deg) const { return lroundf(deg * stepsPerDeg()); }
  float toDeg(int32_t steps) const { return steps / stepsPerDeg(); }
  float pos() const { return toDeg(st->getCurrentPosition()); }
  bool running() const { return st->isRunning(); }
  bool inLimits(float deg) const { return deg >= cfg->minDeg - 1e-3f && deg <= cfg->maxDeg + 1e-3f; }
};

class Motion {
 public:
  Axis az, pol;
  RefState ref = RefState::None;
  bool enabled = false;
  float targetAz = 0, targetPol = 0;

  bool begin() {
    engine.init();
    az.st = engine.stepperConnectToPin(PIN_AZ_STEP);
    pol.st = engine.stepperConnectToPin(PIN_POL_STEP);
    if (!az.st || !pol.st) return false;
    az.cfg = &settings.s.az;
    pol.cfg = &settings.s.pol;
    applyConfig();
    az.st->setEnablePin(PIN_AZ_EN, true);
    pol.st->setEnablePin(PIN_POL_EN, true);
    az.st->setAutoEnable(false);
    pol.st->setAutoEnable(false);

    float a, p;
    if (settings.s.restorePos && settings.loadPosition(a, p)) {
      setPosition(a, p);
      ref = RefState::Restored;
    }
    enable();
    return true;
  }

  // Re-read direction / limits after SET. Only call while idle.
  void applyConfig() {
    az.st->setDirectionPin(PIN_AZ_DIR, !settings.s.az.invert);
    pol.st->setDirectionPin(PIN_POL_DIR, !settings.s.pol.invert);
  }

  bool moving() const { return az.running() || pol.running(); }
  bool referenced() const { return ref != RefState::None; }

  void enable() { az.st->enableOutputs(); pol.st->enableOutputs(); enabled = true; }

  void release() {
    estop();
    az.st->disableOutputs(); pol.st->disableOutputs();
    enabled = false;
    ref = RefState::None;                  // motors are free: position no longer trusted
    settings.savePosition(az.pos(), pol.pos(), false);
  }

  void setPosition(float a, float p) {
    az.st->setCurrentPosition(az.toSteps(a));
    pol.st->setCurrentPosition(pol.toSteps(p));
    targetAz = a; targetPol = p;
  }

  void zero(float a, float p) {
    estop();
    setPosition(a, p);
    ref = RefState::Set;
    settings.savePosition(a, p, true);
    dirty = false;
  }

  // Coordinated move: both axes start together and arrive together.
  // Returns "" on success or an error token for the CLI.
  String moveTo(float a, float p, bool checkLimits = true) {
    if (checkLimits) {
      if (!az.inLimits(a))  return "LIMIT az " + String(az.cfg->minDeg, 1) + ".." + String(az.cfg->maxDeg, 1);
      if (!pol.inLimits(p)) return "LIMIT pol " + String(pol.cfg->minDeg, 1) + ".." + String(pol.cfg->maxDeg, 1);
    }
    if (!enabled) enable();
    const Settings& s = settings.s;
    float da = fabsf(a - az.pos()), dp = fabsf(p - pol.pos());
    float dmax = max(max(da, dp), 1e-6f);
    // scale speed and acceleration of the shorter axis so the motion is a straight
    // line in angle space (both finish at the same time)
    setDynamics(az, s.speedDps * max(da / dmax, 0.02f), s.accelDps2 * max(da / dmax, 0.02f));
    setDynamics(pol, s.speedDps * max(dp / dmax, 0.02f), s.accelDps2 * max(dp / dmax, 0.02f));
    targetAz = a; targetPol = p;
    int ra = (int)az.st->moveTo(az.toSteps(a));
    int rp = (int)pol.st->moveTo(pol.toSteps(p));
    if (ra != 0 || rp != 0) return "MOTION code=" + String(ra) + "," + String(rp);
    dirty = true;
    return "";
  }

  void stop() { az.st->stopMove(); pol.st->stopMove(); }
  void estop() { az.st->forceStop(); pol.st->forceStop(); }

  // Call every loop: persists the position once the arm has come to rest.
  void update() {
    bool m = moving();
    if (wasMoving && !m) restSince = millis();
    wasMoving = m;
    if (!m && dirty && millis() - restSince > 500) {
      settings.savePosition(az.pos(), pol.pos(), referenced());
      dirty = false;
    }
  }

 private:
  FastAccelStepperEngine engine;
  bool dirty = false, wasMoving = false;
  uint32_t restSince = 0;

  void setDynamics(Axis& ax, float dps, float dps2) {
    uint32_t hz = (uint32_t)max(1.0f, dps * ax.stepsPerDeg());
    ax.st->setSpeedInHz(hz);
    ax.st->setAcceleration((int32_t)max(1.0f, dps2 * ax.stepsPerDeg()));
  }
};

extern Motion motion;
