// =============================================================================
// FootScanner.ino — 3D-Me arm firmware v2 — XIAO ESP32-C3 on Controller Board v1.0.0
//
// Two-axis camera arm: AZIMUTH (motor 1) and POLAR (motor 2), both TMC2209 in standalone step/dir mode.
// No endstops. Control over USB serial (115200), TCP :23, or the web page.
//
// Libraries (Arduino Library Manager): FastAccelStepper (TMCStepper is no longer needed)
// Board: "XIAO_ESP32C3" (esp32 by Espressif, core 3.x)
// =============================================================================
#include <WiFi.h>
#include <WebServer.h>
#include <ESPmDNS.h>
#include <ArduinoOTA.h>
#include <Update.h>

#include "board.h"
#include "settings.h"
#include "leds.h"
#include "drivers.h"
#include "motion.h"
#include "cli.h"
#include "web_page.h"

SettingsStore settings;
Leds leds;
Drivers drivers;
Motion motion;
Cli cli;

static WebServer web(WEB_PORT);
static WiFiServer tcp(TCP_PORT);

struct TcpConn { WiFiClient c; String buf; CliSession sess; };
static TcpConn conns[MAX_TCP_CLIENTS];
static String serialBuf;
static CliSession serialSess;

static bool apMode = false;
static bool staPending = false;
static uint32_t staStart = 0;
static uint32_t rebootAt = 0;
static bool netServicesUp = false;

// ---------------------------------------------------------------- network glue
String netStatus() {
  if (apMode) return "mode=AP ssid=" + WiFi.softAPSSID() + " ip=" + WiFi.softAPIP().toString();
  if (WiFi.status() == WL_CONNECTED)
    return "mode=STA ssid=" + WiFi.SSID() + " ip=" + WiFi.localIP().toString() + " rssi=" + String(WiFi.RSSI());
  return staPending ? "mode=CONNECTING" : "mode=OFFLINE";
}

String wifiScan() {
  int n = WiFi.scanNetworks();
  String out = "count=" + String(n);
  for (int i = 0; i < n && i < 12; i++) out += " " + WiFi.SSID(i) + "(" + String(WiFi.RSSI(i)) + ")";
  return out;
}

void scheduleReboot() { rebootAt = millis() + 400; }

static String apName() {
  uint64_t mac = ESP.getEfuseMac();
  char b[8];
  snprintf(b, sizeof b, "%04X", (uint16_t)(mac >> 32));
  return String(AP_PREFIX) + b;
}

static void startServices() {
  if (netServicesUp) return;
  MDNS.begin(settings.s.hostname.c_str());
  MDNS.addService("http", "tcp", WEB_PORT);
  MDNS.addService("3dme", "tcp", TCP_PORT);          // the phone app looks for _3dme._tcp
  tcp.begin();
  tcp.setNoDelay(true);
  web.begin();
  ArduinoOTA.setHostname(settings.s.hostname.c_str());
  ArduinoOTA.onStart([]() { motion.estop(); });
  ArduinoOTA.begin();
  netServicesUp = true;
}

void startAccessPoint() {
  staPending = false;
  WiFi.mode(WIFI_AP);
  WiFi.softAP(apName().c_str(), AP_PASSWORD);
  apMode = true;
  startServices();
  Serial.println("# WiFi setup AP: " + apName() + " / " AP_PASSWORD " -> http://192.168.4.1");
}

static void startWifi() {
  WiFi.persistent(false);
  WiFi.setHostname(settings.s.hostname.c_str());
  if (settings.s.ssid.length()) {
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);                          // lower, steadier latency for the TCP link
    WiFi.begin(settings.s.ssid.c_str(), settings.s.pass.c_str());
    staPending = true;
    staStart = millis();
    Serial.println("# joining " + settings.s.ssid);
  } else {
    startAccessPoint();
  }
}

static void wifiUpdate() {
  if (staPending) {
    if (WiFi.status() == WL_CONNECTED) {
      staPending = false;
      startServices();
      Serial.println("# WiFi " + WiFi.localIP().toString() + "  http://" + settings.s.hostname + ".local");
    } else if (millis() - staStart > WIFI_TIMEOUT_MS) {
      Serial.println("# WiFi join failed, starting setup AP");
      startAccessPoint();
    }
  }
}

// ---------------------------------------------------------------- web routes
static void setupWeb() {
  web.on("/", HTTP_GET, []() { web.send_P(200, "text/html", WEB_PAGE); });
  web.on("/api", HTTP_GET, []() {
    CliSession s;                                   // WAIT is not supported over HTTP
    String c = web.arg("c");
    String r = c.startsWith("WAIT") || c.startsWith("wait") ? "ERR WAIT not available over HTTP; poll STATUS"
                                                            : cli.exec(c, s);
    web.sendHeader("Access-Control-Allow-Origin", "*");
    web.send(200, "text/plain", r);
  });
  web.on("/update", HTTP_POST,
    []() {
      web.send(200, "text/plain", Update.hasError() ? "ERR update failed" : "OK rebooting");
      if (!Update.hasError()) scheduleReboot();
    },
    []() {
      HTTPUpload& up = web.upload();
      if (up.status == UPLOAD_FILE_START) { motion.estop(); Update.begin(UPDATE_SIZE_UNKNOWN); }
      else if (up.status == UPLOAD_FILE_WRITE) Update.write(up.buf, up.currentSize);
      else if (up.status == UPLOAD_FILE_END) Update.end(true);
    });
  web.onNotFound([]() { web.send(404, "text/plain", "not found"); });
}

// ---------------------------------------------------------------- command transports
static void handleLine(String& buf, char ch, CliSession& sess, Print& out) {
  if (ch == '\r') return;
  if (ch == '\n') {
    if (sess.waiting) { out.println("ERR BUSY waiting"); buf = ""; return; }
    String r = cli.exec(buf, sess);
    buf = "";
    if (r.length()) out.println(r);
    return;
  }
  if (buf.length() < 200) buf += ch;
}

static void tcpUpdate() {
  if (!netServicesUp) return;
  if (tcp.hasClient()) {
    WiFiClient nc = tcp.accept();
    bool placed = false;
    for (auto& k : conns) {
      if (!k.c || !k.c.connected()) {
        k.c = nc; k.buf = ""; k.sess = CliSession(); k.c.setNoDelay(true);
        k.c.println("OK 3D-Me arm fw=" FW_VERSION);
        placed = true;
        break;
      }
    }
    if (!placed) { nc.println("ERR too many clients"); nc.stop(); }
  }
  for (auto& k : conns) {
    if (!k.c || !k.c.connected()) continue;
    while (k.c.available()) handleLine(k.buf, (char)k.c.read(), k.sess, k.c);
    String w = cli.pollWait(k.sess);
    if (w.length()) k.c.println(w);
  }
}

static void serialUpdate() {
  while (Serial.available()) handleLine(serialBuf, (char)Serial.read(), serialSess, Serial);
  String w = cli.pollWait(serialSess);
  if (w.length()) Serial.println(w);
}

// ---------------------------------------------------------------- main
void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n# 3D-Me arm fw " FW_VERSION " (board " BOARD_REV ")");
  settings.load();
  leds.begin();
  drivers.begin();
  Serial.println("# TMC2209 standalone (no UART): " + drivers.report());
  if (!motion.begin()) Serial.println("# ERROR: stepper engine init failed");
  Serial.println("# reference: " + String(motion.ref == RefState::Restored ? "restored from flash" :
                                           "none - jog to the zero pose and send ZERO"));
  setupWeb();
  startWifi();
}

void loop() {
  wifiUpdate();
  if (netServicesUp) { web.handleClient(); ArduinoOTA.handle(); }
  tcpUpdate();
  serialUpdate();
  motion.update();
  leds.update(motion.moving(), (int)motion.ref, !drivers.ok(), apMode);
  if (rebootAt && (int32_t)(millis() - rebootAt) > 0) {
    motion.estop();
    if (motion.referenced()) settings.savePosition(motion.az.pos(), motion.pol.pos(), true);
    ESP.restart();
  }
  delay(1);
}
