#pragma once
#include <Arduino.h>
#include "motor_controller.h"
#include "io_expander.h"

// Forward declarations -- full definitions are in wifi_manager.h / config_manager.h
class WiFiManager;
class ConfigManager;

// =============================================================================
// cli_parser.h -- ASCII command parser (Serial + TCP shared)
//
// execute() takes a newline-terminated command string and returns a response.
// All responses start with "OK" or "ERR" and end with "\n".
//
// COMMANDS
// --------
//   HOME [M1|M2]                 Home one or both axes
//   MOVE <m1_steps> <m2_steps>   Absolute move in steps
//   JOG M1|M2 <steps>            Relative jog
//   STOP                         Decelerate to stop
//   ESTOP                        Immediate hard stop (no ramp)
//   POS                          Current position in steps
//   SCAN START [n] [settle_ms]   Start scan (n photos around 360 deg)
//   SCAN STOP                    Abort scan
//   SCAN STATUS                  Progress report
//   LED GREEN|RED ON|OFF         Control LEDs
//   ENDSTOPS                     Read both endstop states
//   TMC STATUS                   TMC2209 UART diagnostics
//   TMC CURRENT <mA>             Set motor RMS current
//   TMC MICROSTEP <n>            Set microstep (1/2/4/8/16/32/64/128/256)
//   SET <key> <value>            Write a config value
//   GET <key>|ALL                Read config value(s)
//   WIFI STATUS|SCAN|CONNECT|AP  WiFi control
//   STATUS                       Full system status
//   PING                         Returns PONG
//   VERSION                      Firmware version + uptime
//   REBOOT                       Soft restart
//   FACTORY_RESET                Wipe NVS and restart
//   HELP                         Print this list
//
// Config keys: MAX_SPEED  ACCEL  HOMING_SPEED  GEAR_RATIO
//              RMS_CURRENT  MICROSTEP  SCAN_POSITIONS  SCAN_SETTLE_MS
//              WIFI_SSID  WIFI_PASS  DEVICE_NAME
// =============================================================================

class CLIParser {
public:
    CLIParser(MotorController *motors, IOExpander *io)
        : _motors(motors), _io(io) {}

    void setWiFi(WiFiManager *wm)     { _wifi   = wm; }
    void setConfig(ConfigManager *cm) { _config = cm; }

    // Direct credential save -- does NOT uppercase, so passwords stay intact.
    // Defined in FootScanner.ino where config is accessible.
    void saveWifiCreds(const String &ssid, const String &pass);

    // Main entry point. Returns "OK ...\n" or "ERR ...\n".
    String execute(const String &raw) {
        String cmd = raw;
        cmd.trim();
        if (cmd.length() == 0) return "";
        cmd.toUpperCase();

        String tokens[8];
        int count = _tokenize(cmd, tokens, 8);
        if (count == 0) return "";

        const String &verb = tokens[0];

        // HOME [M1|M2]
        if (verb == "HOME") {
            HomeTarget target = HOME_BOTH;
            if (count >= 2) {
                if      (tokens[1] == "M1") target = HOME_M1;
                else if (tokens[1] == "M2") target = HOME_M2;
                else return "ERR UNKNOWN_AXIS -- use M1 or M2\n";
            }
            if (!_motors->home(target)) return "ERR BUSY\n";
            return "OK HOMING\n";
        }

        // MOVE <m1> <m2>
        if (verb == "MOVE") {
            if (count < 3) return "ERR USAGE: MOVE <m1_steps> <m2_steps>\n";
            long m1 = tokens[1].toInt();
            long m2 = tokens[2].toInt();
            if (!_motors->moveTo(m1, m2)) return "ERR BUSY\n";
            return "OK MOVING M1=" + String(m1) + " M2=" + String(m2) + "\n";
        }

        // JOG M1|M2 <steps>
        if (verb == "JOG") {
            if (count < 3) return "ERR USAGE: JOG M1|M2 <steps>\n";
            long delta = tokens[2].toInt();
            bool moved;
            if      (tokens[1] == "M1") moved = _motors->moveRelative(delta, 0);
            else if (tokens[1] == "M2") moved = _motors->moveRelative(0, delta);
            else return "ERR UNKNOWN_AXIS -- use M1 or M2\n";
            if (!moved) return "ERR BUSY\n";
            return "OK JOGGING " + tokens[1] + " " + String(delta) + " steps\n";
        }

        // STOP / ESTOP
        if (verb == "STOP")  { _motors->stop();  return "OK STOPPING\n"; }
        if (verb == "ESTOP") { _motors->eStop(); return "OK ESTOPPED\n"; }

        // POS
        if (verb == "POS") {
            return "OK M1=" + String(_motors->posM1()) +
                    " M2=" + String(_motors->posM2()) + "\n";
        }

        // SCAN START|STOP|STATUS
        if (verb == "SCAN") {
            if (count < 2) return "ERR USAGE: SCAN START|STOP|STATUS\n";
            if (tokens[1] == "START") {
                int  pos    = (count >= 3) ? tokens[2].toInt() : DEFAULT_SCAN_POSITIONS;
                long settle = (count >= 4) ? tokens[3].toInt() : DEFAULT_SCAN_SETTLE_MS;
                if (pos < 1 || pos > 360) return "ERR SCAN positions must be 1-360\n";
                if (!_motors->isHomed())   return "ERR NOT_HOMED -- run HOME first\n";
                if (!_motors->startScan(pos, settle)) return "ERR BUSY\n";
                return "OK SCAN_START positions=" + String(pos) +
                       " settle_ms=" + String(settle) + "\n";
            }
            if (tokens[1] == "STOP") {
                _motors->stopScan();
                return "OK SCAN_STOPPED\n";
            }
            if (tokens[1] == "STATUS") {
                if (!_motors->scanActive()) return "OK SCAN_IDLE\n";
                return "OK SCAN_RUNNING " +
                       String(_motors->scanIndex()) + "/" +
                       String(_motors->scanPositions()) +
                       " photos=" + String(_motors->photoCount()) + "\n";
            }
            return "ERR UNKNOWN SCAN subcommand\n";
        }

        // LED GREEN|RED ON|OFF
        if (verb == "LED") {
            if (count < 3) return "ERR USAGE: LED GREEN|RED ON|OFF\n";
            bool on = (tokens[2] == "ON");
            if      (tokens[1] == "GREEN") _io->setLedGreen(on);
            else if (tokens[1] == "RED")   _io->setLedRed(on);
            else return "ERR UNKNOWN LED color -- use GREEN or RED\n";
            return "OK LED " + tokens[1] + " " + tokens[2] + "\n";
        }

        // ENDSTOPS
        if (verb == "ENDSTOPS") {
            bool es1, es2;
            _io->readEndstops(es1, es2);
            return "OK M1=" + String(es1 ? "TRIGGERED" : "OPEN") +
                   " M2="   + String(es2 ? "TRIGGERED" : "OPEN") + "\n";
        }

        // TMC STATUS|CURRENT|MICROSTEP
        if (verb == "TMC") {
            if (count < 2) return "ERR USAGE: TMC STATUS|CURRENT <mA>|MICROSTEP <n>\n";
            if (tokens[1] == "STATUS") {
                return "OK " + _motors->tmcDiag() + "\n";
            }
            if (tokens[1] == "CURRENT") {
                if (count < 3) return "ERR USAGE: TMC CURRENT <mA>\n";
                int ma = tokens[2].toInt();
                if (ma < 100 || ma > 2000) return "ERR current must be 100-2000 mA\n";
                _motors->setRmsCurrent(ma);
                if (_config) _saveInt("rms_current", ma);
                return "OK TMC_CURRENT=" + String(ma) + "mA\n";
            }
            if (tokens[1] == "MICROSTEP") {
                if (count < 3) return "ERR USAGE: TMC MICROSTEP <n>\n";
                int ms = tokens[2].toInt();
                const int valid[] = {1,2,4,8,16,32,64,128,256};
                bool found = false;
                for (int i = 0; i < 9; i++) if (ms == valid[i]) { found = true; break; }
                if (!found) return "ERR invalid microstep -- use 1 2 4 8 16 32 64 128 256\n";
                _motors->setMicrostep(ms);
                if (_config) _saveInt("microstep", ms);
                return "OK TMC_MICROSTEP=" + String(ms) + "\n";
            }
            return "ERR UNKNOWN TMC subcommand\n";
        }

        // SET <key> <value>
        if (verb == "SET") {
            if (count < 3) return "ERR USAGE: SET <key> <value>\n";
            return _handleSet(tokens[1], tokens[2]);
        }

        // GET <key>|ALL
        if (verb == "GET") {
            if (count < 2) return "ERR USAGE: GET <key>|ALL\n";
            return _handleGet(tokens[1]);
        }

        // WIFI ...
        if (verb == "WIFI") {
            return _handleWifi(tokens, count, raw);
        }

        // STATUS
        if (verb == "STATUS") { return _buildStatus(); }

        // PING
        if (verb == "PING") {
            return "OK PONG " FW_VERSION " " DEVICE_NAME_DEF "\n";
        }

        // VERSION
        if (verb == "VERSION") {
            return "OK version=" FW_VERSION " uptime=" + String(millis()/1000) + "s\n";
        }

        // REBOOT
        if (verb == "REBOOT") {
            delay(200);
            ESP.restart();
            return "OK REBOOTING\n";
        }

        // FACTORY_RESET
        if (verb == "FACTORY_RESET") {
            if (_config) _factoryReset();
            return "OK FACTORY_RESET rebooting\n";
        }

        // HELP
        if (verb == "HELP") { return _buildHelp(); }

        return "ERR UNKNOWN_CMD \"" + tokens[0] + "\" -- type HELP\n";
    }

private:
    MotorController *_motors  = nullptr;
    IOExpander      *_io      = nullptr;
    WiFiManager     *_wifi    = nullptr;
    ConfigManager   *_config  = nullptr;

    // Split on spaces, up to maxTokens
    int _tokenize(const String &s, String *out, int maxTokens) {
        int count = 0, start = 0, len = s.length();
        while (start < len && count < maxTokens) {
            while (start < len && s[start] == ' ') start++;
            if (start >= len) break;
            int end = start;
            while (end < len && s[end] != ' ') end++;
            out[count++] = s.substring(start, end);
            start = end;
        }
        return count;
    }

    String _handleSet(const String &key, const String &val) {
        if (key == "MAX_SPEED") {
            float v = val.toFloat();
            if (v < 10 || v > 20000) return "ERR MAX_SPEED must be 10-20000\n";
            _motors->setMaxSpeed(v);
            if (_config) _saveFloat("max_speed", v);
            return "OK MAX_SPEED=" + val + "\n";
        }
        if (key == "ACCEL") {
            float v = val.toFloat();
            if (v < 10 || v > 20000) return "ERR ACCEL must be 10-20000\n";
            _motors->setAccel(v);
            if (_config) _saveFloat("accel", v);
            return "OK ACCEL=" + val + "\n";
        }
        if (key == "HOMING_SPEED") {
            float v = val.toFloat();
            if (v < 10 || v > 5000) return "ERR HOMING_SPEED must be 10-5000\n";
            _motors->setHomingSpeed(v);
            if (_config) _saveFloat("homing_spd", v);
            return "OK HOMING_SPEED=" + val + "\n";
        }
        if (key == "GEAR_RATIO") {
            float v = val.toFloat();
            if (v < 0.1f || v > 200.0f) return "ERR GEAR_RATIO out of range\n";
            _motors->setGearRatio(v);
            if (_config) _saveFloat("gear_ratio", v);
            return "OK GEAR_RATIO=" + val + "\n";
        }
        if (key == "RMS_CURRENT")    return execute("TMC CURRENT "   + val);
        if (key == "MICROSTEP")      return execute("TMC MICROSTEP " + val);
        if (key == "SCAN_POSITIONS") {
            int v = val.toInt();
            if (v < 1 || v > 360) return "ERR SCAN_POSITIONS must be 1-360\n";
            if (_config) _saveInt("scan_pos", v);
            return "OK SCAN_POSITIONS=" + val + "\n";
        }
        if (key == "SCAN_SETTLE_MS") {
            int v = val.toInt();
            if (v < 0 || v > 10000) return "ERR SCAN_SETTLE_MS must be 0-10000\n";
            if (_config) _saveInt("scan_settle", v);
            return "OK SCAN_SETTLE_MS=" + val + "\n";
        }
        // WIFI_SSID and WIFI_PASS: val is already uppercased here which is wrong.
        // Advise using "WIFI CONNECT <ssid> <pass>" or the web UI instead.
        if (key == "WIFI_SSID") {
            if (_config) _saveStr("wifi_ssid", val);
            return "OK WIFI_SSID saved (note: case is lost -- use web UI for mixed-case)\n";
        }
        if (key == "WIFI_PASS") {
            if (_config) _saveStr("wifi_pass", val);
            return "OK WIFI_PASS saved (note: case is lost -- use web UI for mixed-case)\n";
        }
        if (key == "DEVICE_NAME") {
            if (_config) _saveStr("device_name", val);
            return "OK DEVICE_NAME=" + val + " (reboot to apply)\n";
        }
        return "ERR UNKNOWN_KEY \"" + key + "\"\n";
    }

    String _buildStatus() {
        String s = "OK STATUS\n";
        s += "  state="     + String(_motors->stateStr())               + "\n";
        s += "  homed="     + String(_motors->isHomed() ? "YES" : "NO") + "\n";
        s += "  M1="        + String(_motors->posM1()) + " steps\n";
        s += "  M2="        + String(_motors->posM2()) + " steps\n";
        bool es1, es2;
        _io->readEndstops(es1, es2);
        s += "  endstop_M1=" + String(es1 ? "TRIGGERED" : "OPEN") + "\n";
        s += "  endstop_M2=" + String(es2 ? "TRIGGERED" : "OPEN") + "\n";
        s += "  tmc_uart="   + String(_motors->tmcOk() ? "OK" : "FAILED") + "\n";
        s += "  uptime="     + String(millis()/1000) + "s\n";
        s += "  free_heap="  + String(ESP.getFreeHeap())                + "\n";
        s += "  fw="         FW_VERSION "\n";
        return s;
    }

    String _buildHelp() {
        return
            "OK HELP\n"
            "  HOME [M1|M2]               Home one or both axes\n"
            "  MOVE <m1_steps> <m2_steps> Absolute move\n"
            "  JOG M1|M2 <steps>          Relative jog\n"
            "  STOP                       Decelerate stop\n"
            "  ESTOP                      Immediate hard stop\n"
            "  POS                        Current position\n"
            "  SCAN START [n] [ms]        Start scan\n"
            "  SCAN STOP                  Abort scan\n"
            "  SCAN STATUS                Scan progress\n"
            "  LED GREEN|RED ON|OFF       Control LEDs\n"
            "  ENDSTOPS                   Read endstop states\n"
            "  TMC STATUS                 TMC2209 diagnostics\n"
            "  TMC CURRENT <mA>           Set motor current\n"
            "  TMC MICROSTEP <n>          Set microstep\n"
            "  SET <key> <value>          Set config value\n"
            "  GET <key>|ALL              Get config value(s)\n"
            "  WIFI STATUS|SCAN|CONNECT|AP  WiFi control\n"
            "  STATUS                     Full system status\n"
            "  PING                       Ping\n"
            "  VERSION                    Firmware version\n"
            "  REBOOT                     Restart\n"
            "  FACTORY_RESET              Wipe config and restart\n";
    }

    // Implemented in FootScanner.ino (need access to global config/wifi)
    String _handleGet(const String &key);
    String _handleWifi(String *t, int count, const String &raw);
    void   _saveFloat(const char *key, float v);
    void   _saveInt(const char *key, int v);
    void   _saveStr(const char *key, const String &v);
    void   _factoryReset();
};
