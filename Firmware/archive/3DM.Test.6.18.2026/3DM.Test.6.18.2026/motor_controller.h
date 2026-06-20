#pragma once
#include <AccelStepper.h>
#include <TMCStepper.h>
#include "pins.h"
#include "io_expander.h"

// =============================================================================
// motor_controller.h — Non-blocking stepper control with TMC2209 UART
//
// Key fixes over previous version:
//   1. TMC2209Stepper objects are CLASS MEMBERS (persistent, not local vars)
//   2. All moves are NON-BLOCKING — call update() every loop iteration
//   3. STOP actually works — sets AccelStepper target = current position
//   4. Homing is a proper state machine stepped through update()
//   5. Serial1 initialized with explicit GPIO pins for XIAO ESP32C3
// =============================================================================

// Homing / calibration state machine states
enum MotorState {
    MS_IDLE,
    MS_MOVING,
    MS_HOMING_APPROACH,   // moving toward endstop quickly
    MS_HOMING_BACKOFF,    // backing away from endstop
    MS_HOMING_SLOW,       // slow final approach
    MS_SCAN_MOVE,         // moving to next scan position
    MS_SCAN_SETTLE,       // waiting for settle time before photo trigger
    MS_ERROR
};

// Which axis is being homed (or BOTH)
enum HomeTarget { HOME_M1, HOME_M2, HOME_BOTH };

class MotorController {
public:
    // -------------------------------------------------------------------------
    // Constructor — TMC objects MUST be initialized here as member initializers
    // so they exist for the lifetime of this object.
    // -------------------------------------------------------------------------
    MotorController(IOExpander *io)
        : _io(io),
          _tmc1(&Serial1, TMC_R_SENSE, TMC_M1_ADDR),
          _tmc2(&Serial1, TMC_R_SENSE, TMC_M2_ADDR),
          _m1(AccelStepper::DRIVER, PIN_M1_STEP, PIN_M1_DIR),
          _m2(AccelStepper::DRIVER, PIN_M2_STEP, PIN_M2_DIR)
    {}

    // -------------------------------------------------------------------------
    // begin() — call once in setup()
    // -------------------------------------------------------------------------
    void begin() {
        // Enable pins — active LOW, start disabled (HIGH = disabled)
        pinMode(PIN_M1_EN, OUTPUT); digitalWrite(PIN_M1_EN, HIGH);
        pinMode(PIN_M2_EN, OUTPUT); digitalWrite(PIN_M2_EN, HIGH);

        // AccelStepper defaults
        _m1.setMaxSpeed(DEFAULT_MAX_SPEED);
        _m1.setAcceleration(DEFAULT_ACCEL);
        _m2.setMaxSpeed(DEFAULT_MAX_SPEED);
        _m2.setAcceleration(DEFAULT_ACCEL);

        // TMC2209 UART init
        // XIAO ESP32C3: Serial1 maps to GPIO21(TX)=D6 and GPIO20(RX)=D7
        // Must specify GPIO numbers explicitly — do NOT rely on defaults.
        Serial1.begin(TMC_BAUD, SERIAL_8N1, 20, 21);  // RX=GPIO20, TX=GPIO21
        delay(150);  // give drivers time to power up and UART to settle

        _initTMC();
    }

    // -------------------------------------------------------------------------
    // update() — call every loop() iteration. Drives the state machine.
    // -------------------------------------------------------------------------
    void update() {
        switch (_state) {
            case MS_IDLE:
                break;

            case MS_MOVING:
                _runMotors();
                if (!_m1.isRunning() && !_m2.isRunning()) {
                    _state = MS_IDLE;
                    if (_io) _io->statusIdle();
                    _onMoveComplete();
                }
                break;

            case MS_HOMING_APPROACH:
                _runHomingApproach();
                break;

            case MS_HOMING_BACKOFF:
                _runHomingBackoff();
                break;

            case MS_HOMING_SLOW:
                _runHomingSlow();
                break;

            case MS_SCAN_MOVE:
                _runMotors();
                if (!_m1.isRunning() && !_m2.isRunning()) {
                    _state = MS_SCAN_SETTLE;
                    _scanSettleStart = millis();
                }
                break;

            case MS_SCAN_SETTLE:
                if (millis() - _scanSettleStart >= _scanSettleMs) {
                    _triggerScanPhoto();
                }
                break;

            case MS_ERROR:
                break;
        }
    }

    // -------------------------------------------------------------------------
    // Movement commands — return false if busy
    // -------------------------------------------------------------------------
    bool moveTo(long m1_steps, long m2_steps) {
        if (isBusy()) return false;
        _enableMotors();
        _m1.moveTo(m1_steps);
        _m2.moveTo(m2_steps);
        _state = MS_MOVING;
        if (_io) _io->statusMoving();
        return true;
    }

    bool moveRelative(long m1_delta, long m2_delta) {
        return moveTo(_m1.currentPosition() + m1_delta,
                      _m2.currentPosition() + m2_delta);
    }

    void stop() {
        // Decelerate to stop (AccelStepper will ramp down)
        _m1.stop();
        _m2.stop();
        _state = MS_MOVING;  // let update() detect when both stopped
        _stopRequested = true;
    }

    void eStop() {
        // Immediate hard stop — no ramp
        _m1.setCurrentPosition(_m1.currentPosition());
        _m2.setCurrentPosition(_m2.currentPosition());
        _disableMotors();
        _state = MS_IDLE;
        _stopRequested = false;
        if (_io) _io->statusIdle();
    }

    // -------------------------------------------------------------------------
    // Homing
    // -------------------------------------------------------------------------
    bool home(HomeTarget target = HOME_BOTH) {
        if (isBusy()) return false;
        _homeTarget = target;
        _homePhase  = 0;
        _state      = MS_HOMING_APPROACH;
        _enableMotors();
        if (_io) _io->statusHoming();
        Serial.println("[MOT] Homing started");
        _startHomingApproach();
        return true;
    }

    // -------------------------------------------------------------------------
    // Scan
    // -------------------------------------------------------------------------
    bool startScan(int positions = DEFAULT_SCAN_POSITIONS,
                   long settle_ms = DEFAULT_SCAN_SETTLE_MS) {
        if (isBusy()) return false;
        if (!_homed) { return false; }

        _scanPositions  = positions;
        _scanSettleMs   = settle_ms;
        _scanIndex      = 0;
        _scanPhotoCount = 0;

        // Compute step increment per position
        // Full revolution of output shaft = steps_per_rev * microstep * gear_ratio
        _scanStepIncrement = (long)(_m1StepsPerRev * _microstep * _gearRatio / positions);

        Serial.printf("[SCAN] Starting: %d positions, step inc=%ld\n",
                      positions, _scanStepIncrement);
        _moveToScanPosition();
        return true;
    }

    void stopScan() {
        _scanActive = false;
        eStop();
    }

    // -------------------------------------------------------------------------
    // Config setters (applied to AccelStepper and TMC registers immediately)
    // -------------------------------------------------------------------------
    void setMaxSpeed(float spd) {
        _maxSpeed = spd;
        _m1.setMaxSpeed(spd);
        _m2.setMaxSpeed(spd);
    }

    void setAccel(float accel) {
        _accel = accel;
        _m1.setAcceleration(accel);
        _m2.setAcceleration(accel);
    }

    void setMicrostep(int ms) {
        _microstep = ms;
        if (_tmcOk) {
            _tmc1.microsteps(ms);
            _tmc2.microsteps(ms);
        }
    }

    void setRmsCurrent(int ma) {
        _rmsCurrent = ma;
        if (_tmcOk) {
            _tmc1.rms_current(ma);
            _tmc2.rms_current(ma);
        }
    }

    void setGearRatio(float r)      { _gearRatio = r; }
    void setStepsPerRev(int s)      { _m1StepsPerRev = s; _m2StepsPerRev = s; }
    void setHomingSpeed(float spd)  { _homingSpeed = spd; }

    // -------------------------------------------------------------------------
    // Status queries
    // -------------------------------------------------------------------------
    bool isBusy()    const { return _state != MS_IDLE && _state != MS_ERROR; }
    bool isHomed()   const { return _homed; }
    bool tmcOk()     const { return _tmcOk; }
    bool scanActive()const { return _scanActive; }

    MotorState state() const { return _state; }

    const char* stateStr() const {
        switch (_state) {
            case MS_IDLE:             return "IDLE";
            case MS_MOVING:           return "MOVING";
            case MS_HOMING_APPROACH:  return "HOMING_APPROACH";
            case MS_HOMING_BACKOFF:   return "HOMING_BACKOFF";
            case MS_HOMING_SLOW:      return "HOMING_SLOW";
            case MS_SCAN_MOVE:        return "SCAN_MOVE";
            case MS_SCAN_SETTLE:      return "SCAN_SETTLE";
            case MS_ERROR:            return "ERROR";
            default:                  return "UNKNOWN";
        }
    }

    long posM1() { return _m1.currentPosition(); }
    long posM2() { return _m2.currentPosition(); }
    int  scanIndex()     const { return _scanIndex; }
    int  scanPositions() const { return _scanPositions; }
    int  photoCount()    const { return _scanPhotoCount; }

    // Read TMC2209 register diagnostic (call only when idle)
    String tmcDiag() {
        if (!_tmcOk) return "TMC_UART=FAILED";
        String s = "TMC1: v=0x" + String(_tmc1.version(), HEX);
        s += " cur=" + String(_tmc1.rms_current()) + "mA";
        s += " ms="  + String(_tmc1.microsteps());
        s += "\nTMC2: v=0x" + String(_tmc2.version(), HEX);
        s += " cur=" + String(_tmc2.rms_current()) + "mA";
        s += " ms="  + String(_tmc2.microsteps());
        return s;
    }

    // Expose for callback wiring (set by CLI or main sketch)
    void (*onScanPhoto)(int index, int total) = nullptr;
    void (*onHomeDone)(bool success)          = nullptr;
    void (*onMoveDone)()                      = nullptr;

private:
    // -------------------------------------------------------------------------
    // Members
    // -------------------------------------------------------------------------
    IOExpander      *_io;

    // TMC2209 objects — MUST be members so they persist across calls
    TMC2209Stepper  _tmc1;
    TMC2209Stepper  _tmc2;

    // AccelStepper objects
    AccelStepper    _m1;
    AccelStepper    _m2;

    // State
    MotorState   _state        = MS_IDLE;
    HomeTarget   _homeTarget   = HOME_BOTH;
    int          _homePhase    = 0;   // which axis is being homed (0=M1, 1=M2)
    bool         _homed        = false;
    bool         _tmcOk        = false;
    bool         _stopRequested = false;

    // Config (synced from NVS via setters)
    float _maxSpeed       = DEFAULT_MAX_SPEED;
    float _accel          = DEFAULT_ACCEL;
    float _homingSpeed    = DEFAULT_HOMING_SPEED;
    int   _rmsCurrent     = DEFAULT_RMS_CURRENT;
    int   _microstep      = DEFAULT_MICROSTEP;
    float _gearRatio      = DEFAULT_GEAR_RATIO;
    int   _m1StepsPerRev  = DEFAULT_STEPS_PER_REV;
    int   _m2StepsPerRev  = DEFAULT_STEPS_PER_REV;

    // Scan state
    bool  _scanActive       = false;
    int   _scanPositions    = DEFAULT_SCAN_POSITIONS;
    long  _scanSettleMs     = DEFAULT_SCAN_SETTLE_MS;
    int   _scanIndex        = 0;
    int   _scanPhotoCount   = 0;
    long  _scanStepIncrement = 0;
    unsigned long _scanSettleStart = 0;

    // -------------------------------------------------------------------------
    // Private helpers
    // -------------------------------------------------------------------------
    void _enableMotors() {
        digitalWrite(PIN_M1_EN, LOW);
        digitalWrite(PIN_M2_EN, LOW);
    }

    void _disableMotors() {
        digitalWrite(PIN_M1_EN, HIGH);
        digitalWrite(PIN_M2_EN, HIGH);
    }

    void _runMotors() {
        _m1.run();
        _m2.run();
    }

    void _onMoveComplete() {
        _stopRequested = false;
        if (onMoveDone) onMoveDone();
    }

    // -------------------------------------------------------------------------
    // TMC2209 UART init — persistent objects, Serial1 with explicit GPIO pins
    // -------------------------------------------------------------------------
    void _initTMC() {
        // begin() configures internal OTP registers and enables UART mode
        _tmc1.begin();
        _tmc2.begin();

        // Read version register — TMC2209 returns 0x21 when UART is working
        uint8_t v1 = _tmc1.version();
        uint8_t v2 = _tmc2.version();

        Serial.printf("[TMC] M1 version=0x%02X (want 0x21)\n", v1);
        Serial.printf("[TMC] M2 version=0x%02X (want 0x21)\n", v2);

        if (v1 == 0x21 && v2 == 0x21) {
            _tmcOk = true;
            Serial.println("[TMC] UART OK — configuring drivers");
            _configureTMC(_tmc1);
            _configureTMC(_tmc2);
        } else {
            _tmcOk = false;
            Serial.println("[TMC] UART FAILED — running on hardware pin defaults");
            Serial.println("[TMC] Check: 1k resistor on TX, PDN_UART wired, driver powered");
            Serial.println("[TMC] Check: MS1/MS2 addresses match TMC_M1_ADDR / TMC_M2_ADDR");
        }
    }

    void _configureTMC(TMC2209Stepper &tmc) {
        tmc.toff(4);                    // enable driver (>0)
        tmc.blank_time(24);             // comparator blank time
        tmc.rms_current(_rmsCurrent);   // motor current in mA
        tmc.microsteps(_microstep);     // microstepping
        tmc.en_spreadCycle(false);      // StealthChop (quieter, good for low speed)
        tmc.pwm_autoscale(true);        // automatic current scaling
        tmc.pwm_autograd(true);         // automatic gradient adaptation
        tmc.TCOOLTHRS(0xFFFFF);         // coolstep / stallguard threshold
        tmc.semin(5);                   // coolstep minimum
        tmc.semax(2);                   // coolstep maximum
    }

    // -------------------------------------------------------------------------
    // Homing state machine
    // -------------------------------------------------------------------------
    void _startHomingApproach() {
        // Move the active axis toward endstop at homing speed
        // We overshoot by a large number — endstop detection stops us
        _m1.setMaxSpeed(_homingSpeed);
        _m2.setMaxSpeed(_homingSpeed);

        if (_homeTarget == HOME_M1 || _homeTarget == HOME_BOTH) {
            // Move in the negative direction toward home switch
            // Large negative number — will be stopped by endstop detection
            _m1.moveTo(-999999L);
        }
        if (_homeTarget == HOME_M2 || _homeTarget == HOME_BOTH) {
            _m2.moveTo(-999999L);
        }
    }

    void _runHomingApproach() {
        bool es1, es2;
        _io->readEndstops(es1, es2);

        bool m1Done = (_homeTarget == HOME_M2) || es1;
        bool m2Done = (_homeTarget == HOME_M1) || es2;

        if (!m1Done) _m1.run();
        if (!m2Done) _m2.run();

        if (m1Done && m2Done) {
            // Both axes have triggered — immediately stop
            _m1.setCurrentPosition(_m1.currentPosition());
            _m2.setCurrentPosition(_m2.currentPosition());
            Serial.println("[MOT] Endstops hit, backing off");
            _state = MS_HOMING_BACKOFF;
            // Move away from endstop
            _m1.setMaxSpeed(_homingSpeed / 2.0f);
            _m2.setMaxSpeed(_homingSpeed / 2.0f);
            if (_homeTarget != HOME_M2) _m1.moveTo(_m1.currentPosition() + DEFAULT_HOMING_BACKOFF);
            if (_homeTarget != HOME_M1) _m2.moveTo(_m2.currentPosition() + DEFAULT_HOMING_BACKOFF);
        }
    }

    void _runHomingBackoff() {
        _m1.run();
        _m2.run();
        if (!_m1.isRunning() && !_m2.isRunning()) {
            Serial.println("[MOT] Backoff done, slow approach");
            _state = MS_HOMING_SLOW;
            _m1.setMaxSpeed(_homingSpeed / 4.0f);
            _m2.setMaxSpeed(_homingSpeed / 4.0f);
            if (_homeTarget != HOME_M2) _m1.moveTo(-999999L);
            if (_homeTarget != HOME_M1) _m2.moveTo(-999999L);
        }
    }

    void _runHomingSlow() {
        bool es1, es2;
        _io->readEndstops(es1, es2);

        bool m1Done = (_homeTarget == HOME_M2) || es1;
        bool m2Done = (_homeTarget == HOME_M1) || es2;

        if (!m1Done) _m1.run();
        if (!m2Done) _m2.run();

        if (m1Done && m2Done) {
            // Zero the position here — this is home
            if (_homeTarget != HOME_M2) _m1.setCurrentPosition(0);
            if (_homeTarget != HOME_M1) _m2.setCurrentPosition(0);

            // Restore normal speed
            _m1.setMaxSpeed(_maxSpeed);
            _m2.setMaxSpeed(_maxSpeed);

            _homed = true;
            _state = MS_IDLE;
            if (_io) _io->statusIdle();
            Serial.printf("[MOT] Homed. M1=%ld M2=%ld\n",
                          _m1.currentPosition(), _m2.currentPosition());
            if (onHomeDone) onHomeDone(true);
        }
    }

    // -------------------------------------------------------------------------
    // Scan helpers
    // -------------------------------------------------------------------------
    void _moveToScanPosition() {
        if (_scanIndex >= _scanPositions) {
            // Scan complete — return to home
            _scanActive = false;
            _m1.moveTo(0);
            _state = MS_MOVING;
            Serial.printf("[SCAN] Complete. Photos taken: %d\n", _scanPhotoCount);
            return;
        }
        _scanActive = true;
        long target = _scanIndex * _scanStepIncrement;
        _m1.moveTo(target);
        _state = MS_SCAN_MOVE;
    }

    void _triggerScanPhoto() {
        _scanPhotoCount++;
        Serial.printf("[SCAN] PHOTO %d/%d at pos=%ld\n",
                      _scanIndex + 1, _scanPositions, _m1.currentPosition());
        if (onScanPhoto) onScanPhoto(_scanIndex + 1, _scanPositions);
        _scanIndex++;
        _moveToScanPosition();
    }
};
