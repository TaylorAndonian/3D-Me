#pragma once
// =============================================================================
// cli.h — the ASCII protocol shared by USB serial, TCP :23 and the web UI.
//
// One command per line. Every reply is ONE line that starts with "OK" or "ERR".
// Keywords are case-insensitive; arguments (WiFi passwords, hostnames) keep
// their case. See PROTOCOL.md for the full reference.
// =============================================================================
#include <WiFi.h>
#include "board.h"
#include "settings.h"
#include "motion.h"
#include "drivers.h"
#include "leds.h"

struct CliSession {
  bool waiting = false;          // a WAIT is pending; reply when motion stops
  uint32_t waitDeadline = 0;
};

// implemented in the .ino (network state lives there)
String netStatus();
String wifiScan();
void   scheduleReboot();
void   startAccessPoint();

class Cli {
 public:
  // Returns the reply line, or "" when the reply is deferred (WAIT).
  String exec(String line, CliSession& sess) {
    line.trim();
    if (!line.length()) return "";
    String args[6];
    int n = split(line, args, 6);
    String cmd = args[0];
    cmd.toUpperCase();

    if (cmd == "PING")    return "OK PONG";
    if (cmd == "VERSION") return "OK fw=" FW_VERSION " board=" BOARD_REV " uptime_s=" + String(millis() / 1000);
    if (cmd == "HELP")    return help();
    if (cmd == "STATUS")  return "OK " + status();
    if (cmd == "POS")     return "OK " + pos();

    if (cmd == "WAIT") {
      if (!motion.moving()) return "OK " + pos();
      sess.waiting = true;
      sess.waitDeadline = millis() + (n > 1 ? (uint32_t)args[1].toInt() : 120000UL);
      return "";
    }

    if (cmd == "STOP")  { motion.stop();  return "OK"; }
    if (cmd == "ESTOP") { motion.estop(); return "OK"; }

    if (cmd == "MOVE" || cmd == "MOVR") {
      if (n < 3) return "ERR ARGS " + cmd + " <az_deg> <pol_deg>";
      if (String e = motionGuard(); e.length()) return e;
      float a = args[1].toFloat(), p = args[2].toFloat();
      if (cmd == "MOVR") { a += motion.az.pos(); p += motion.pol.pos(); }
      String e = motion.moveTo(a, p);
      return e.length() ? "ERR " + e : "OK";
    }

    if (cmd == "HOME") {                         // go to the zero pose
      if (String e = motionGuard(); e.length()) return e;
      String e = motion.moveTo(0, 0);
      return e.length() ? "ERR " + e : "OK";
    }

    if (cmd == "JOG") {                          // allowed without a reference, ignores limits
      if (n < 3) return "ERR ARGS JOG AZ|POL <deg>";
      if (motion.moving()) return "ERR BUSY";
      if (!drivers.ok() && !settings.s.tmcOverride) return "ERR TMC " + drivers.report();
      String ax = args[1]; ax.toUpperCase();
      float d = args[2].toFloat();
      if (fabsf(d) > 90) return "ERR LIMIT jog max 90 deg per command";
      bool wasRef = motion.referenced();
      float a = motion.az.pos(), p = motion.pol.pos();
      if (ax == "AZ") a += d; else if (ax == "POL") p += d; else return "ERR ARGS axis AZ|POL";
      String e = motion.moveTo(a, p, wasRef);    // limits only apply once referenced
      return e.length() ? "ERR " + e : "OK";
    }

    if (cmd == "ZERO" || cmd == "CALIBRATE") {   // "the arm is now at az,pol" (default 0 0)
      if (motion.moving()) return "ERR BUSY";
      float a = n > 1 ? args[1].toFloat() : 0, p = n > 2 ? args[2].toFloat() : 0;
      motion.zero(a, p);
      return "OK " + pos();
    }

    if (cmd == "RELEASE") { motion.release(); return "OK motors free, reference cleared"; }
    if (cmd == "ENABLE")  { motion.enable();  return "OK"; }

    if (cmd == "TMC") {
      if (n > 1) {
        String sub = args[1]; sub.toUpperCase();
        if (sub == "INIT") { if (motion.moving()) return "ERR BUSY"; drivers.configure(); }
        else if (sub == "SG") return "OK " + drivers.stallguard();
      }
      return String(drivers.ok() ? "OK " : "ERR TMC ") + drivers.report();
    }

    if (cmd == "SET") {
      if (n < 3) return "ERR ARGS SET <key> <value>";
      if (motion.moving()) return "ERR BUSY";
      return set(args[1], restOf(line, 2));
    }
    if (cmd == "GET") {
      if (n < 2 || args[1].equalsIgnoreCase("ALL")) return "OK" + settings.all();
      String v = settings.get(args[1]);
      return v.length() ? "OK " + args[1] + "=" + v : "ERR unknown key";
    }

    if (cmd == "LED") {
      if (n < 3) return "ERR ARGS LED RED|GREEN ON|OFF|AUTO";
      String c = args[1], m = args[2]; c.toUpperCase(); m.toUpperCase();
      LedMode mode = m == "ON" ? LedMode::ForceOn : m == "OFF" ? LedMode::ForceOff : LedMode::Auto;
      if (c == "RED") leds.red = mode; else if (c == "GREEN") leds.green = mode; else return "ERR ARGS";
      return "OK";
    }

    if (cmd == "WIFI") {
      String sub = n > 1 ? args[1] : "STATUS"; sub.toUpperCase();
      if (sub == "STATUS") return "OK " + netStatus();
      if (sub == "SCAN")   return "OK " + wifiScan();
      if (sub == "CONNECT") {
        if (n < 3) return "ERR ARGS WIFI CONNECT <ssid> [password]";
        // password may contain spaces: take the rest of the line
        String pass = n > 3 ? restOf(line, 3) : "";
        settings.saveWifi(args[2], pass);
        scheduleReboot();
        return "OK saved, rebooting to join " + args[2];
      }
      if (sub == "FORGET") { settings.saveWifi("", ""); scheduleReboot(); return "OK rebooting into setup AP"; }
      if (sub == "AP")     { startAccessPoint(); return "OK " + netStatus(); }
      return "ERR ARGS WIFI STATUS|SCAN|CONNECT|FORGET|AP";
    }

    if (cmd == "OTA")    return "OK ArduinoOTA host=" + settings.s.hostname + ".local, or POST firmware.bin to http://<ip>/update";
    if (cmd == "REBOOT") { scheduleReboot(); return "OK rebooting"; }
    if (cmd == "FACTORY_RESET") { settings.factoryReset(); scheduleReboot(); return "OK settings cleared, rebooting"; }

    return "ERR UNKNOWN " + cmd + " (try HELP)";
  }

  // Called every loop for each session with a pending WAIT.
  String pollWait(CliSession& sess) {
    if (!sess.waiting) return "";
    if (!motion.moving()) { sess.waiting = false; return "OK " + pos(); }
    if ((int32_t)(millis() - sess.waitDeadline) > 0) { sess.waiting = false; return "ERR TIMEOUT " + pos(); }
    return "";
  }

  String pos() {
    return "az=" + String(motion.az.pos(), 3) + " pol=" + String(motion.pol.pos(), 3);
  }

  String status() {
    const char* st = !motion.enabled ? "RELEASED" : motion.moving() ? "MOVING" : "IDLE";
    const char* rf = motion.ref == RefState::Set ? "YES" : motion.ref == RefState::Restored ? "RESTORED" : "NO";
    return String("state=") + st + " ref=" + rf + " " + pos() +
           " target_az=" + String(motion.targetAz, 3) + " target_pol=" + String(motion.targetPol, 3) +
           " tmc=" + (drivers.ok() ? "OK" : "FAIL") + " " + netStatus();
  }

 private:
  String motionGuard() {
    if (motion.moving()) return "ERR BUSY";
    if (!drivers.ok() && !settings.s.tmcOverride) return "ERR TMC " + drivers.report();
    if (!motion.referenced()) return "ERR NOT_REFERENCED jog to the zero pose, then send ZERO";
    return "";
  }

  String set(const String& key, const String& value) {
    // Changing anything that affects steps/degree must keep the physical position.
    float a = motion.az.pos(), p = motion.pol.pos();
    String err = settings.set(key, value);
    if (err.length()) return "ERR " + err;
    String k = key; k.toLowerCase();
    if (k == "microsteps" || k == "current" || k == "hold" || k == "stealth") drivers.configure();
    motion.applyConfig();
    motion.setPosition(a, p);
    return "OK " + k + "=" + settings.get(k);
  }

  static int split(const String& s, String* out, int maxParts) {
    int n = 0, i = 0, len = s.length();
    while (i < len && n < maxParts) {
      while (i < len && s[i] == ' ') i++;
      if (i >= len) break;
      int j = i;
      while (j < len && s[j] != ' ') j++;
      out[n++] = s.substring(i, j);
      i = j;
    }
    return n;
  }

  // Everything after the first `skip` whitespace-separated tokens.
  static String restOf(const String& s, int skip) {
    int i = 0, len = s.length();
    for (int k = 0; k < skip; k++) {
      while (i < len && s[i] == ' ') i++;
      while (i < len && s[i] != ' ') i++;
    }
    while (i < len && s[i] == ' ') i++;
    return s.substring(i);
  }

  static String help() {
    return "OK commands: PING VERSION STATUS POS WAIT [ms] | MOVE az pol | MOVR daz dpol | HOME | "
           "JOG AZ|POL deg | ZERO [az pol] | STOP | ESTOP | RELEASE | ENABLE | TMC [INIT|SG] | "
           "SET key value | GET key|ALL | LED RED|GREEN ON|OFF|AUTO | "
           "WIFI STATUS|SCAN|CONNECT ssid [pass]|FORGET|AP | OTA | REBOOT | FACTORY_RESET";
  }
};

extern Cli cli;
