// =============================================================================
// FootScanner.ino -- Main sketch
// Board:   Seeed XIAO ESP32C3
// Libs:    AccelStepper, TMCStepper, WiFi, WebServer, ESPmDNS, Preferences
// =============================================================================

#include <Arduino.h>
#include <HTTPClient.h>

#include "pins.h"
#include "config_manager.h"
#include "io_expander.h"
#include "motor_controller.h"
#include "cli_parser.h"
#include "wifi_manager.h"
#include "tcp_server.h"
#include "web_ui.h"

// =============================================================================
// Global objects -- order matters for constructors
// =============================================================================
ConfigManager   config;
IOExpander      io;
MotorController motors(&io);
CLIParser       parser(&motors, &io);   // NOTE: never name this "cli" -- Arduino macro conflict
WiFiManager     wifi;
TCPServer       tcp(&parser);
WebUI           web(&parser, &wifi, &motors);

// Serial line buffer
static String serialBuf = "";

// =============================================================================
// OTA via URL (called from TCP server when OTA <url> command is received)
// =============================================================================
bool handleOTA(const String &url, WiFiClient &client) {
    HTTPClient http;
    http.begin(url);
    int code = http.GET();
    if (code != HTTP_CODE_OK) {
        Serial.printf("[OTA] HTTP error %d\n", code);
        return false;
    }

    int totalLen = http.getSize();
    if (!Update.begin(totalLen > 0 ? totalLen : UPDATE_SIZE_UNKNOWN)) {
        Update.printError(Serial);
        return false;
    }

    WiFiClient *stream = http.getStreamPtr();
    size_t written = Update.writeStream(*stream);
    Serial.printf("[OTA] Written %u bytes\n", written);

    if (!Update.end()) {
        Update.printError(Serial);
        return false;
    }
    return true;
}

// =============================================================================
// setup()
// =============================================================================
void setup() {
    Serial.begin(115200);
    delay(800);   // wait for USB serial on XIAO ESP32C3
    Serial.println("\n\n[BOOT] FootScanner v" FW_VERSION);

    // Config (NVS)
    config.begin();

    // IO expander
    io.begin();
    io.statusHoming();   // both LEDs on = booting

    // Motors
    motors.setMaxSpeed(config.cfg.maxSpeed);
    motors.setAccel(config.cfg.accel);
    motors.setHomingSpeed(config.cfg.homingSpeed);
    motors.setGearRatio(config.cfg.gearRatio);
    motors.setRmsCurrent(config.cfg.rmsCurrent);
    motors.setMicrostep(config.cfg.microstep);
    motors.begin();   // starts Serial1 + TMC2209 UART

    // Motor event callbacks -- lambdas capture nothing; all vars are global
    motors.onHomeDone = [](bool ok) {
        String msg = ok ? "OK HOMED M1=0 M2=0\n" : "ERR HOMING_FAILED\n";
        Serial.print(msg);
        tcp.push(msg);
        if (ok) io.statusIdle();
        else    io.statusError();
    };
    motors.onMoveDone = []() {
        String msg = "OK MOVED M1=" + String(motors.posM1()) +
                     " M2=" + String(motors.posM2()) + "\n";
        Serial.print(msg);
        tcp.push(msg);
    };
    motors.onScanPhoto = [](int idx, int total) {
        String msg = "PHOTO " + String(idx) + "/" + String(total) +
                     " M1=" + String(motors.posM1()) + "\n";
        Serial.print(msg);
        tcp.push(msg);
    };

    // Wire parser to config and wifi
    parser.setConfig(&config);
    parser.setWiFi(&wifi);

    // WiFi
    wifi.begin(config.cfg.wifiSSID, config.cfg.wifiPass, config.cfg.deviceName);

    // Brief wait so STA connect can succeed before starting servers
    unsigned long wstart = millis();
    while (!wifi.isConnected() && !wifi.isAP() &&
           millis() - wstart < (unsigned long)(WIFI_TIMEOUT_MS + 500)) {
        wifi.update();
        delay(50);
    }

    // Servers
    tcp.begin();
    tcp.onOTA = handleOTA;
    web.begin();

    // Final LED state
    if (wifi.isConnected()) io.statusIdle();
    else                    io.statusError();   // red = AP mode / needs WiFi setup

    Serial.println("[BOOT] Ready.  IP: " + wifi.ip());
    Serial.println("[BOOT] Open " + wifi.ip() + " in a browser");
    Serial.println("[BOOT] Type HELP for commands");
}

// =============================================================================
// loop()
// =============================================================================
void loop() {
    motors.update();   // drives the stepper state machine -- must be called every loop
    wifi.update();
    tcp.update();
    web.update();

    // USB Serial CLI
    while (Serial.available()) {
        char c = Serial.read();
        if (c == '\r') continue;
        if (c == '\n') {
            String resp = parser.execute(serialBuf);
            if (resp.length() > 0) Serial.print(resp);
            serialBuf = "";
        } else {
            if (serialBuf.length() < 256) serialBuf += c;
        }
    }
}

// =============================================================================
// CLIParser out-of-line method bodies
// These live here so they can access the global config and wifi objects.
// =============================================================================

void CLIParser::_saveFloat(const char *key, float v)      { config.saveFloat(key, v); }
void CLIParser::_saveInt(const char *key, int v)          { config.saveInt(key, v);   }
void CLIParser::_saveStr(const char *key, const String &v){ config.saveStr(key, v);   }
void CLIParser::_factoryReset()                           { config.factoryReset();     }

// Direct credential save -- bypasses the uppercase pipeline so passwords stay intact
void CLIParser::saveWifiCreds(const String &ssid, const String &pass) {
    config.saveStr("wifi_ssid", ssid);
    config.saveStr("wifi_pass", pass);
}

String CLIParser::_handleGet(const String &key) {
    if (key == "ALL") {
        String s = "OK CONFIG\n";
        s += "  MAX_SPEED="      + String(config.cfg.maxSpeed)      + "\n";
        s += "  ACCEL="          + String(config.cfg.accel)          + "\n";
        s += "  HOMING_SPEED="   + String(config.cfg.homingSpeed)   + "\n";
        s += "  GEAR_RATIO="     + String(config.cfg.gearRatio)     + "\n";
        s += "  RMS_CURRENT="    + String(config.cfg.rmsCurrent)    + "\n";
        s += "  MICROSTEP="      + String(config.cfg.microstep)     + "\n";
        s += "  SCAN_POSITIONS=" + String(config.cfg.scanPositions) + "\n";
        s += "  SCAN_SETTLE_MS=" + String(config.cfg.scanSettleMs)  + "\n";
        s += "  WIFI_SSID="      + config.cfg.wifiSSID              + "\n";
        s += "  WIFI_PASS=********\n";
        s += "  DEVICE_NAME="    + config.cfg.deviceName            + "\n";
        return s;
    }
    if (key == "MAX_SPEED")      return "OK MAX_SPEED="      + String(config.cfg.maxSpeed)      + "\n";
    if (key == "ACCEL")          return "OK ACCEL="          + String(config.cfg.accel)          + "\n";
    if (key == "HOMING_SPEED")   return "OK HOMING_SPEED="   + String(config.cfg.homingSpeed)   + "\n";
    if (key == "GEAR_RATIO")     return "OK GEAR_RATIO="     + String(config.cfg.gearRatio)     + "\n";
    if (key == "RMS_CURRENT")    return "OK RMS_CURRENT="    + String(config.cfg.rmsCurrent)    + "\n";
    if (key == "MICROSTEP")      return "OK MICROSTEP="      + String(config.cfg.microstep)     + "\n";
    if (key == "SCAN_POSITIONS") return "OK SCAN_POSITIONS=" + String(config.cfg.scanPositions) + "\n";
    if (key == "SCAN_SETTLE_MS") return "OK SCAN_SETTLE_MS=" + String(config.cfg.scanSettleMs)  + "\n";
    if (key == "WIFI_SSID")      return "OK WIFI_SSID="      + config.cfg.wifiSSID              + "\n";
    if (key == "WIFI_PASS")      return "OK WIFI_PASS=********\n";
    if (key == "DEVICE_NAME")    return "OK DEVICE_NAME="    + config.cfg.deviceName            + "\n";
    return "ERR UNKNOWN_KEY \"" + key + "\"\n";
}

String CLIParser::_handleWifi(String *t, int count, const String &raw) {
    if (count < 2) return "ERR USAGE: WIFI STATUS|SCAN|CONNECT|AP\n";

    if (t[1] == "STATUS") {
        return "OK WIFI mode=" + wifi.modeStr() +
               " ip=" + wifi.ip() +
               " ssid=" + wifi.ssid() + "\n";
    }
    if (t[1] == "SCAN") {
        return "OK WIFI_SCAN " + wifi.scanNetworks() + "\n";
    }
    if (t[1] == "AP") {
        wifi.switchToAP();
        return "OK WIFI_AP started\n";
    }
    if (t[1] == "CONNECT") {
        if (count < 4) return "ERR USAGE: WIFI CONNECT <ssid> <password>\n";
        // Parse from the ORIGINAL raw string (tokens[] are uppercased -- bad for passwords)
        String orig = raw;
        orig.trim();
        // Skip first two tokens ("WIFI" and "CONNECT")
        int pos = 0;
        int tok = 0;
        while (tok < 2 && pos < (int)orig.length()) {
            while (pos < (int)orig.length() && orig[pos] == ' ') pos++;
            while (pos < (int)orig.length() && orig[pos] != ' ') pos++;
            tok++;
        }
        while (pos < (int)orig.length() && orig[pos] == ' ') pos++;
        int ssidStart = pos;
        while (pos < (int)orig.length() && orig[pos] != ' ') pos++;
        String ssid = orig.substring(ssidStart, pos);
        while (pos < (int)orig.length() && orig[pos] == ' ') pos++;
        String pass = orig.substring(pos);
        pass.trim();

        config.saveStr("wifi_ssid", ssid);
        config.saveStr("wifi_pass", pass);
        delay(200);
        ESP.restart();
        return "OK rebooting\n";   // unreachable but silences compiler warning
    }
    return "ERR UNKNOWN WIFI subcommand\n";
}
