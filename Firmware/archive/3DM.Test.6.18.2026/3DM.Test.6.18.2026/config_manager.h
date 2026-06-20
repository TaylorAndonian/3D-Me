#pragma once
#include <Preferences.h>
#include "pins.h"

// =============================================================================
// config_manager.h — Persistent config in ESP32 NVS (non-volatile storage)
//
// All values survive power cycles. Factory reset clears the whole namespace.
// =============================================================================

struct Config {
    float  maxSpeed       = DEFAULT_MAX_SPEED;
    float  accel          = DEFAULT_ACCEL;
    float  homingSpeed    = DEFAULT_HOMING_SPEED;
    float  gearRatio      = DEFAULT_GEAR_RATIO;
    int    rmsCurrent     = DEFAULT_RMS_CURRENT;
    int    microstep      = DEFAULT_MICROSTEP;
    int    scanPositions  = DEFAULT_SCAN_POSITIONS;
    int    scanSettleMs   = DEFAULT_SCAN_SETTLE_MS;
    String wifiSSID       = "";
    String wifiPass       = "";
    String deviceName     = DEVICE_NAME_DEF;
};

class ConfigManager {
public:
    Config cfg;

    void begin() {
        _prefs.begin(NVS_NAMESPACE, false);
        _load();
        Serial.println("[CFG] Config loaded");
    }

    void saveFloat(const char *key, float v) {
        _prefs.putFloat(key, v);
    }

    void saveInt(const char *key, int v) {
        _prefs.putInt(key, v);
    }

    void saveStr(const char *key, const String &v) {
        _prefs.putString(key, v);
    }

    void factoryReset() {
        _prefs.clear();
        cfg = Config();
        Serial.println("[CFG] Factory reset");
        delay(200);
        ESP.restart();
    }

private:
    Preferences _prefs;

    void _load() {
        cfg.maxSpeed      = _prefs.getFloat("max_speed",   DEFAULT_MAX_SPEED);
        cfg.accel         = _prefs.getFloat("accel",        DEFAULT_ACCEL);
        cfg.homingSpeed   = _prefs.getFloat("homing_spd",  DEFAULT_HOMING_SPEED);
        cfg.gearRatio     = _prefs.getFloat("gear_ratio",  DEFAULT_GEAR_RATIO);
        cfg.rmsCurrent    = _prefs.getInt("rms_current",   DEFAULT_RMS_CURRENT);
        cfg.microstep     = _prefs.getInt("microstep",     DEFAULT_MICROSTEP);
        cfg.scanPositions = _prefs.getInt("scan_pos",      DEFAULT_SCAN_POSITIONS);
        cfg.scanSettleMs  = _prefs.getInt("scan_settle",   DEFAULT_SCAN_SETTLE_MS);
        cfg.wifiSSID      = _prefs.getString("wifi_ssid",  "");
        cfg.wifiPass      = _prefs.getString("wifi_pass",  "");
        cfg.deviceName    = _prefs.getString("device_name", DEVICE_NAME_DEF);
    }
};
