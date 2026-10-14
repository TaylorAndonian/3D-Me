#pragma once
// =============================================================================
// settings.h — persistent configuration (NVS via Preferences)
// Every field can be read/written with GET/SET over any interface.
// =============================================================================
#include <Preferences.h>

struct AxisSettings {
  float ratio;      // output turns per motor turn (gearbox / pulley ratio)
  bool  invert;     // flip motor direction
  float minDeg;     // soft limits in axis degrees
  float maxDeg;
};

struct Settings {
  AxisSettings az;
  AxisSettings pol;
  uint16_t stepsPerRev;   // motor full steps per revolution
  uint16_t microsteps;    // set on the TMC2209 over UART
  float    speedDps;      // max speed, axis degrees / s
  float    accelDps2;     // acceleration, axis degrees / s^2
  uint16_t currentMa;     // RMS run current
  uint8_t  holdPct;       // hold current as % of run current
  bool     stealth;       // stealthChop (quiet) vs spreadCycle
  bool     restorePos;    // trust the last saved position after reboot
  bool     tmcOverride;   // allow motion even if TMC UART check failed (not recommended)
  String   hostname;
  String   ssid;
  String   pass;
};

class SettingsStore {
 public:
  Settings s;

  void defaults() {
    // 3D-Me 1.2 mechanics (Hardware/CAD/.../3D-Me_1.2):
    //   azimuth = base joint: 16T -> 16T GT2 belt (1:1) into the 100 mm cycloidal (51 pins, 50 lobes) = 50:1
    //   polar   = arm joint:  16T -> 16T GT2 belt (1:1) into the 80 mm cycloidal (30 lobes)          = 30:1
    // Polar limits from a collision sweep of the CAD: the phone plate hits arm 1 past ~153 deg.
    s.az  = {50.0f, false, -185.0f, 185.0f};
    s.pol = {30.0f, false, -145.0f, 145.0f};
    s.stepsPerRev = 200;
    s.microsteps  = 16;
    s.speedDps    = 30.0f;
    s.accelDps2   = 60.0f;
    s.currentMa   = 600;
    s.holdPct     = 50;
    s.stealth     = true;
    s.restorePos  = true;
    s.tmcOverride = false;
    s.hostname    = "footscanner";
    s.ssid = "";
    s.pass = "";
  }

  void load() {
    defaults();
    Preferences p;
    p.begin("3dme", true);
    s.az.ratio   = p.getFloat("az_ratio", s.az.ratio);
    s.az.invert  = p.getBool("az_inv", s.az.invert);
    s.az.minDeg  = p.getFloat("az_min", s.az.minDeg);
    s.az.maxDeg  = p.getFloat("az_max", s.az.maxDeg);
    s.pol.ratio  = p.getFloat("pol_ratio", s.pol.ratio);
    s.pol.invert = p.getBool("pol_inv", s.pol.invert);
    s.pol.minDeg = p.getFloat("pol_min", s.pol.minDeg);
    s.pol.maxDeg = p.getFloat("pol_max", s.pol.maxDeg);
    s.stepsPerRev = p.getUShort("spr", s.stepsPerRev);
    s.microsteps  = p.getUShort("ustep", s.microsteps);
    s.speedDps    = p.getFloat("speed", s.speedDps);
    s.accelDps2   = p.getFloat("accel", s.accelDps2);
    s.currentMa   = p.getUShort("current", s.currentMa);
    s.holdPct     = p.getUChar("hold", s.holdPct);
    s.stealth     = p.getBool("stealth", s.stealth);
    s.restorePos  = p.getBool("restore", s.restorePos);
    s.tmcOverride = p.getBool("tmc_ovr", s.tmcOverride);
    s.hostname    = p.getString("host", s.hostname);
    s.ssid        = p.getString("ssid", "");
    s.pass        = p.getString("pass", "");
    p.end();
  }

  // Returns "" on success, otherwise an error message.
  String set(const String& keyIn, const String& v) {
    String key = keyIn; key.toLowerCase();
    Preferences p;
    p.begin("3dme", false);
    String err = "";
    float f = v.toFloat();
    long  i = v.toInt();
    bool  b = (v == "1" || v.equalsIgnoreCase("on") || v.equalsIgnoreCase("true") || v.equalsIgnoreCase("yes"));
    if      (key == "az.ratio")  { if (f <= 0) err = "ratio must be > 0"; else { s.az.ratio = f;  p.putFloat("az_ratio", f); } }
    else if (key == "az.invert") { s.az.invert = b;  p.putBool("az_inv", b); }
    else if (key == "az.min")    { s.az.minDeg = f;  p.putFloat("az_min", f); }
    else if (key == "az.max")    { s.az.maxDeg = f;  p.putFloat("az_max", f); }
    else if (key == "pol.ratio") { if (f <= 0) err = "ratio must be > 0"; else { s.pol.ratio = f; p.putFloat("pol_ratio", f); } }
    else if (key == "pol.invert"){ s.pol.invert = b; p.putBool("pol_inv", b); }
    else if (key == "pol.min")   { s.pol.minDeg = f; p.putFloat("pol_min", f); }
    else if (key == "pol.max")   { s.pol.maxDeg = f; p.putFloat("pol_max", f); }
    else if (key == "spr")       { if (i < 1) err = "bad value"; else { s.stepsPerRev = i; p.putUShort("spr", i); } }
    else if (key == "microsteps"){ if (i < 1 || i > 256 || (i & (i - 1))) err = "power of two 1..256"; else { s.microsteps = i; p.putUShort("ustep", i); } }
    else if (key == "speed")     { if (f <= 0 || f > 360) err = "0..360 deg/s"; else { s.speedDps = f; p.putFloat("speed", f); } }
    else if (key == "accel")     { if (f <= 0 || f > 2000) err = "0..2000 deg/s^2"; else { s.accelDps2 = f; p.putFloat("accel", f); } }
    else if (key == "current")   { if (i < 100 || i > 1500) err = "100..1500 mA"; else { s.currentMa = i; p.putUShort("current", i); } }
    else if (key == "hold")      { if (i < 0 || i > 100) err = "0..100 %"; else { s.holdPct = i; p.putUChar("hold", i); } }
    else if (key == "stealth")   { s.stealth = b; p.putBool("stealth", b); }
    else if (key == "restore")   { s.restorePos = b; p.putBool("restore", b); }
    else if (key == "tmc_override") { s.tmcOverride = b; p.putBool("tmc_ovr", b); }
    else if (key == "hostname")  { if (v.length() < 1 || v.length() > 30) err = "1..30 chars"; else { s.hostname = v; p.putString("host", v); } }
    else err = "unknown key " + key;
    p.end();
    return err;
  }

  String get(const String& keyIn) const {
    String key = keyIn; key.toLowerCase();
    if (key == "az.ratio")    return String(s.az.ratio, 4);
    if (key == "az.invert")   return String(s.az.invert ? 1 : 0);
    if (key == "az.min")      return String(s.az.minDeg, 2);
    if (key == "az.max")      return String(s.az.maxDeg, 2);
    if (key == "pol.ratio")   return String(s.pol.ratio, 4);
    if (key == "pol.invert")  return String(s.pol.invert ? 1 : 0);
    if (key == "pol.min")     return String(s.pol.minDeg, 2);
    if (key == "pol.max")     return String(s.pol.maxDeg, 2);
    if (key == "spr")         return String(s.stepsPerRev);
    if (key == "microsteps")  return String(s.microsteps);
    if (key == "speed")       return String(s.speedDps, 2);
    if (key == "accel")       return String(s.accelDps2, 2);
    if (key == "current")     return String(s.currentMa);
    if (key == "hold")        return String(s.holdPct);
    if (key == "stealth")     return String(s.stealth ? 1 : 0);
    if (key == "restore")     return String(s.restorePos ? 1 : 0);
    if (key == "tmc_override")return String(s.tmcOverride ? 1 : 0);
    if (key == "hostname")    return s.hostname;
    return "";
  }

  String all() const {
    static const char* keys[] = {"az.ratio", "az.invert", "az.min", "az.max", "pol.ratio", "pol.invert",
                                 "pol.min", "pol.max", "spr", "microsteps", "speed", "accel", "current",
                                 "hold", "stealth", "restore", "tmc_override", "hostname"};
    String out;
    for (auto k : keys) { out += " "; out += k; out += "="; out += get(k); }
    return out;
  }

  void saveWifi(const String& ssid, const String& pass) {
    Preferences p; p.begin("3dme", false);
    p.putString("ssid", ssid); p.putString("pass", pass); p.end();
    s.ssid = ssid; s.pass = pass;
  }

  // Last known axis angles, so a reboot does not lose the reference.
  void savePosition(float az, float pol, bool valid) {
    Preferences p; p.begin("3dme_pos", false);
    p.putFloat("az", az); p.putFloat("pol", pol); p.putBool("ok", valid); p.end();
  }
  bool loadPosition(float& az, float& pol) {
    Preferences p; p.begin("3dme_pos", true);
    bool ok = p.getBool("ok", false);
    az = p.getFloat("az", 0); pol = p.getFloat("pol", 0); p.end();
    return ok;
  }

  void factoryReset() {
    Preferences p;
    p.begin("3dme", false); p.clear(); p.end();
    p.begin("3dme_pos", false); p.clear(); p.end();
  }
};

extern SettingsStore settings;
