#pragma once
#include <WiFi.h>
#include <ESPmDNS.h>
#include "pins.h"

// =============================================================================
// wifi_manager.h — AP → STA WiFi with mDNS
//
// Boot sequence:
//   1. If credentials saved: try STA mode (WIFI_TIMEOUT_MS)
//   2. On timeout or no creds: AP mode (FootScanner-XXXX / "scansetup")
//   3. In STA mode: register mDNS as <device_name>.local
// =============================================================================

class WiFiManager {
public:
    enum Mode { WMODE_STARTING, WMODE_AP, WMODE_STA, WMODE_CONNECTING };

    void begin(const String &ssid, const String &pass, const String &deviceName) {
        _deviceName = deviceName;
        _savedSSID  = ssid;
        _savedPass  = pass;

        if (ssid.length() > 0) {
            Serial.println("[WIFI] Trying STA: " + ssid);
            _mode = WMODE_CONNECTING;
            WiFi.mode(WIFI_STA);
            WiFi.begin(ssid.c_str(), pass.c_str());
            _connectStart = millis();
        } else {
            _startAP();
        }
    }

    // Call every loop() — handles connection timeouts and reconnects
    void update() {
        switch (_mode) {
            case WMODE_CONNECTING:
                if (WiFi.status() == WL_CONNECTED) {
                    _mode = WMODE_STA;
                    Serial.println("[WIFI] STA connected: " + WiFi.localIP().toString());
                    _startMDNS();
                } else if (millis() - _connectStart > WIFI_TIMEOUT_MS) {
                    Serial.println("[WIFI] STA timeout — starting AP");
                    _startAP();
                }
                break;

            case WMODE_STA:
                if (WiFi.status() != WL_CONNECTED) {
                    Serial.println("[WIFI] Disconnected, retrying...");
                    _mode = WMODE_CONNECTING;
                    WiFi.reconnect();
                    _connectStart = millis();
                }
                break;

            case WMODE_AP:
            case WMODE_STARTING:
                break;
        }
    }

    bool isConnected() const { return _mode == WMODE_STA; }
    bool isAP()        const { return _mode == WMODE_AP;  }

    String ip() const {
        if (_mode == WMODE_STA) return WiFi.localIP().toString();
        if (_mode == WMODE_AP)  return WiFi.softAPIP().toString();
        return "0.0.0.0";
    }

    String ssid() const {
        if (_mode == WMODE_STA) return WiFi.SSID();
        return String(AP_SSID_PREFIX) + _apSuffix;
    }

    String modeStr() const {
        switch (_mode) {
            case WMODE_AP:         return "AP";
            case WMODE_STA:        return "STA";
            case WMODE_CONNECTING: return "CONNECTING";
            default:               return "STARTING";
        }
    }

    String apSSID()     const { return String(AP_SSID_PREFIX) + _apSuffix; }
    String apPassword() const { return AP_PASSWORD; }
    String deviceName() const { return _deviceName; }

    // Scan networks and return JSON array string
    String scanNetworks() {
        int n = WiFi.scanNetworks();
        String json = "[";
        for (int i = 0; i < n; i++) {
            if (i > 0) json += ",";
            json += "{\"ssid\":\"" + WiFi.SSID(i) + "\",\"rssi\":" +
                    String(WiFi.RSSI(i)) + ",\"enc\":" +
                    String(WiFi.encryptionType(i) != WIFI_AUTH_OPEN ? 1 : 0) + "}";
        }
        json += "]";
        WiFi.scanDelete();
        return json;
    }

    void switchToAP() {
        WiFi.disconnect();
        _startAP();
    }

private:
    String _deviceName;
    String _savedSSID;
    String _savedPass;
    String _apSuffix;
    Mode   _mode = WMODE_STARTING;
    unsigned long _connectStart = 0;

    void _startAP() {
        // Use last 4 hex digits of chip ID for unique SSID
        uint32_t chipId = (uint32_t)(ESP.getEfuseMac() >> 32);
        _apSuffix = String(chipId & 0xFFFF, HEX);
        _apSuffix.toUpperCase();

        String apName = String(AP_SSID_PREFIX) + _apSuffix;
        WiFi.mode(WIFI_AP);
        WiFi.softAP(apName.c_str(), AP_PASSWORD);
        _mode = WMODE_AP;
        Serial.println("[WIFI] AP started: " + apName +
                       "  IP: " + WiFi.softAPIP().toString());
    }

    void _startMDNS() {
        if (MDNS.begin(_deviceName.c_str())) {
            MDNS.addService("http",         "tcp", WEB_PORT);
            MDNS.addService("footscanner",  "tcp", TCP_PORT);
            Serial.println("[WIFI] mDNS: " + _deviceName + ".local");
        }
    }
};
