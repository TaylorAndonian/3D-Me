#pragma once
#include <WebServer.h>
#include <Update.h>
#include "cli_parser.h"
#include "wifi_manager.h"

// =============================================================================
// web_ui.h -- HTTP server + single-page web app
//
// Endpoints:
//   GET  /              Full SPA (Terminal / Status / WiFi / OTA tabs)
//   POST /api/cmd       CLI passthrough -> plain text response
//   GET  /api/status    JSON system status
//   GET  /api/scan      WiFi network scan (JSON)
//   POST /api/wifi      Save credentials (JSON body) + reboot
//   POST /api/ota       Binary OTA upload
// =============================================================================

static const char WEB_HTML[] PROGMEM = R"HTMLEOF(<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FootScanner</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:monospace;background:#1a1a1a;color:#e0e0e0;height:100vh;display:flex;flex-direction:column}
nav{display:flex;background:#111;border-bottom:1px solid #333}
nav button{flex:1;padding:12px;background:none;border:none;color:#888;cursor:pointer;font-family:monospace;font-size:14px;border-bottom:3px solid transparent}
nav button.active{color:#4af;border-bottom-color:#4af}
.tab{display:none;flex:1;padding:16px;overflow:auto;flex-direction:column}
.tab.active{display:flex}
#output{flex:1;background:#0d0d0d;border:1px solid #333;padding:10px;overflow-y:auto;font-size:13px;white-space:pre-wrap;min-height:180px;border-radius:3px}
.prompt{display:flex;gap:8px;margin-top:8px}
.prompt input{flex:1;background:#0d0d0d;border:1px solid #444;color:#e0e0e0;padding:8px;font-family:monospace;font-size:13px;border-radius:3px;outline:none}
.prompt input:focus{border-color:#4af}
.prompt button{padding:8px 16px;background:#226;border:none;color:#4af;cursor:pointer;border-radius:3px;font-family:monospace}
.quickbtns{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.quickbtns button{padding:5px 10px;background:#1e2a1e;border:1px solid #3a5a3a;color:#8c8;cursor:pointer;border-radius:3px;font-size:12px}
.quickbtns button.danger{background:#2a1e1e;border-color:#5a3a3a;color:#c88}
#statusbox{background:#0d0d0d;border:1px solid #333;padding:14px;white-space:pre;font-size:13px;border-radius:4px;overflow:auto}
.refresh-btn{margin-top:10px;padding:8px 18px;background:#224;border:none;color:#4af;cursor:pointer;border-radius:3px;font-family:monospace}
.card{background:#111;border:1px solid #333;padding:16px;border-radius:6px;margin-bottom:12px}
.card h3{color:#4af;margin-bottom:12px;font-size:13px;letter-spacing:.05em}
.form-row{display:flex;flex-direction:column;gap:6px;margin-bottom:10px}
.form-row label{font-size:12px;color:#888}
.form-row input{background:#0d0d0d;border:1px solid #444;color:#e0e0e0;padding:8px;font-family:monospace;font-size:13px;border-radius:3px;outline:none}
.form-row input:focus{border-color:#4af}
.networks{max-height:150px;overflow-y:auto;margin-bottom:10px;border:1px solid #333;border-radius:3px}
.net-item{padding:7px 10px;cursor:pointer;font-size:13px}
.net-item:hover{background:#223}
.btn{padding:9px 20px;border:none;cursor:pointer;border-radius:3px;font-family:monospace}
.btn-primary{background:#114;border:1px solid #448;color:#4af}
.btn-danger{background:#411;border:1px solid #844;color:#f88}
#ota-drop{border:2px dashed #444;padding:30px;text-align:center;border-radius:6px;cursor:pointer;color:#666;margin-bottom:12px;transition:all .2s}
#ota-drop.over{border-color:#4af;color:#4af;background:#001122}
#ota-progress{display:none;height:8px;background:#333;border-radius:4px;overflow:hidden;margin-bottom:8px}
#ota-bar{height:100%;background:#4af;width:0;transition:width .3s}
#ota-msg{font-size:13px;color:#888}
.ok{color:#8f8}.err{color:#f88}.info{color:#aaa}
</style>
</head>
<body>
<nav>
  <button onclick="show('terminal')" id="tab-terminal" class="active">TERMINAL</button>
  <button onclick="show('status')"   id="tab-status">STATUS</button>
  <button onclick="show('wifi')"     id="tab-wifi">WIFI</button>
  <button onclick="show('ota')"      id="tab-ota">OTA</button>
</nav>

<!-- TERMINAL -->
<div class="tab active" id="terminal">
  <div id="output" class="info">FootScanner v2.0 ready -- type a command or tap a button below
</div>
  <div class="prompt">
    <input id="cmd" placeholder="command..." onkeydown="onKey(event)">
    <button onclick="sendCmd()">SEND</button>
  </div>
  <div class="quickbtns">
    <button onclick="quick('STATUS')">STATUS</button>
    <button onclick="quick('HOME')">HOME</button>
    <button onclick="quick('POS')">POS</button>
    <button onclick="quick('ENDSTOPS')">ENDSTOPS</button>
    <button onclick="quick('TMC STATUS')">TMC</button>
    <button onclick="quick('SCAN START')">SCAN START</button>
    <button onclick="quick('SCAN STATUS')">SCAN STATUS</button>
    <button onclick="quick('GET ALL')">GET ALL</button>
    <button onclick="quick('LED GREEN ON')">LED GRN ON</button>
    <button onclick="quick('LED RED ON')">LED RED ON</button>
    <button onclick="quick('LED GREEN OFF')">LED GRN OFF</button>
    <button onclick="quick('LED RED OFF')">LED RED OFF</button>
    <button onclick="quick('HELP')">HELP</button>
    <button onclick="quick('STOP')" class="danger">STOP</button>
    <button onclick="quick('ESTOP')" class="danger">E-STOP</button>
    <button onclick="quick('REBOOT')" class="danger">REBOOT</button>
  </div>
</div>

<!-- STATUS -->
<div class="tab" id="status">
  <pre id="statusbox">Loading...</pre>
  <button class="refresh-btn btn" onclick="refreshStatus()">REFRESH</button>
</div>

<!-- WIFI -->
<div class="tab" id="wifi">
  <div class="card">
    <h3>AVAILABLE NETWORKS</h3>
    <div class="networks" id="net-list"><div class="net-item info">Scanning...</div></div>
    <button class="btn btn-primary" onclick="scanWifi()">SCAN</button>
  </div>
  <div class="card">
    <h3>CONNECT TO NETWORK</h3>
    <div class="form-row"><label>SSID</label><input id="w-ssid" placeholder="network name"></div>
    <div class="form-row"><label>PASSWORD</label><input id="w-pass" type="password" placeholder="password"></div>
    <button class="btn btn-primary" onclick="saveWifi()">SAVE &amp; CONNECT</button>
  </div>
</div>

<!-- OTA -->
<div class="tab" id="ota">
  <div class="card">
    <h3>FIRMWARE UPDATE</h3>
    <div id="ota-drop"
         ondragover="event.preventDefault();this.classList.add('over')"
         ondragleave="this.classList.remove('over')"
         ondrop="dropFw(event)"
         onclick="document.getElementById('fw-file').click()">
      Drag &amp; drop .bin file here, or click to browse
    </div>
    <input type="file" id="fw-file" accept=".bin" style="display:none" onchange="uploadFw(this.files[0])">
    <div id="ota-progress"><div id="ota-bar"></div></div>
    <div id="ota-msg"></div>
  </div>
</div>

<script>
let cmdHistory = [], histIdx = -1;

function show(tab) {
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('nav button').forEach(b => b.classList.remove('active'));
  document.getElementById(tab).classList.add('active');
  document.getElementById('tab-' + tab).classList.add('active');
  if (tab === 'status') refreshStatus();
  if (tab === 'wifi')   scanWifi();
}

function log(txt, cls) {
  const o = document.getElementById('output');
  const d = document.createElement('div');
  if (cls) d.className = cls;
  d.textContent = txt;
  o.appendChild(d);
  o.scrollTop = o.scrollHeight;
}

async function sendCmd() {
  const inp = document.getElementById('cmd');
  const cmd = inp.value.trim();
  if (!cmd) return;
  cmdHistory.unshift(cmd); histIdx = -1;
  inp.value = '';
  log('> ' + cmd, 'info');
  try {
    const r = await fetch('/api/cmd', {method:'POST', headers:{'Content-Type':'text/plain'}, body:cmd});
    const t = await r.text();
    log(t.trim(), t.startsWith('ERR') ? 'err' : 'ok');
  } catch(e) { log('ERR connection failed', 'err'); }
}

function quick(cmd) {
  document.getElementById('cmd').value = cmd;
  show('terminal');
  sendCmd();
}

function onKey(e) {
  if (e.key === 'Enter') { sendCmd(); return; }
  if (e.key === 'ArrowUp' && cmdHistory.length) {
    histIdx = Math.min(histIdx + 1, cmdHistory.length - 1);
    e.target.value = cmdHistory[histIdx];
  } else if (e.key === 'ArrowDown') {
    histIdx = Math.max(histIdx - 1, -1);
    e.target.value = histIdx < 0 ? '' : cmdHistory[histIdx];
  }
}

async function refreshStatus() {
  try {
    const r = await fetch('/api/status');
    const j = await r.json();
    document.getElementById('statusbox').textContent = JSON.stringify(j, null, 2);
  } catch(e) { document.getElementById('statusbox').textContent = 'Failed to fetch status'; }
}

async function scanWifi() {
  const div = document.getElementById('net-list');
  div.innerHTML = '<div class="net-item info">Scanning...</div>';
  try {
    const r = await fetch('/api/scan');
    const nets = await r.json();
    div.innerHTML = '';
    if (!nets.length) { div.innerHTML = '<div class="net-item info">No networks found</div>'; return; }
    nets.sort((a,b) => b.rssi - a.rssi).forEach(n => {
      const d = document.createElement('div');
      d.className = 'net-item';
      d.textContent = (n.enc ? '[lock] ' : '       ') + n.ssid + ' (' + n.rssi + ' dBm)';
      d.onclick = () => { document.getElementById('w-ssid').value = n.ssid; };
      div.appendChild(d);
    });
  } catch(e) { div.innerHTML = '<div class="net-item err">Scan failed</div>'; }
}

async function saveWifi() {
  const ssid = document.getElementById('w-ssid').value.trim();
  const pass = document.getElementById('w-pass').value;
  if (!ssid) { alert('Enter an SSID'); return; }
  try {
    const r = await fetch('/api/wifi', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ssid, pass})
    });
    alert(await r.text());
  } catch(e) { alert('Request failed'); }
}

function dropFw(e) {
  e.preventDefault();
  document.getElementById('ota-drop').classList.remove('over');
  if (e.dataTransfer.files[0]) uploadFw(e.dataTransfer.files[0]);
}

function uploadFw(file) {
  if (!file) return;
  const msg = document.getElementById('ota-msg');
  const bar = document.getElementById('ota-bar');
  const prog = document.getElementById('ota-progress');
  prog.style.display = 'block';
  bar.style.width = '0';
  msg.textContent = 'Uploading...';
  const xhr = new XMLHttpRequest();
  xhr.upload.onprogress = e => {
    const pct = Math.round(e.loaded / e.total * 100);
    bar.style.width = pct + '%';
    msg.textContent = 'Uploading: ' + pct + '%';
  };
  xhr.onload = () => {
    if (xhr.status === 200) {
      msg.textContent = 'Done! Rebooting in 4s...';
      setTimeout(() => location.reload(), 4000);
    } else {
      msg.textContent = 'OTA failed: ' + xhr.responseText;
    }
  };
  xhr.onerror = () => { msg.textContent = 'Upload error'; };
  xhr.open('POST', '/api/ota');
  xhr.send(file);
}
</script>
</body>
</html>
)HTMLEOF";

class WebUI {
public:
    WebUI(CLIParser *parser, WiFiManager *wifi, MotorController *motors)
        : _server(WEB_PORT), _parser(parser), _wifi(wifi), _motors(motors) {}

    void begin() {
        _server.on("/",           HTTP_GET,  [this]() { _serveRoot(); });
        _server.on("/api/cmd",    HTTP_POST, [this]() { _handleCmd(); });
        _server.on("/api/status", HTTP_GET,  [this]() { _handleStatus(); });
        _server.on("/api/scan",   HTTP_GET,  [this]() { _handleScan(); });
        _server.on("/api/wifi",   HTTP_POST, [this]() { _handleWifiSave(); });
        _server.on("/api/ota",    HTTP_POST, [this]() {}, [this]() { _handleOTA(); });
        _server.begin();
        Serial.println("[WEB] HTTP server on port " + String(WEB_PORT));
    }

    void update() { _server.handleClient(); }

private:
    WebServer       _server;
    CLIParser      *_parser;
    WiFiManager    *_wifi;
    MotorController*_motors;

    void _serveRoot() {
        _server.sendHeader("Cache-Control", "no-cache");
        _server.send_P(200, "text/html", WEB_HTML);
    }

    void _handleCmd() {
        String body = _server.arg("plain");
        body.trim();
        String resp = _parser->execute(body);
        _server.send(200, "text/plain", resp);
    }

    void _handleStatus() {
        String json = "{";
        json += "\"fw\":\""      FW_VERSION        "\",";
        json += "\"state\":\""   + String(_motors->stateStr())               + "\",";
        json += "\"homed\":"     + String(_motors->isHomed() ? "true":"false") + ",";
        json += "\"m1\":"        + String(_motors->posM1())                   + ",";
        json += "\"m2\":"        + String(_motors->posM2())                   + ",";
        json += "\"tmc_ok\":"    + String(_motors->tmcOk() ? "true":"false")   + ",";
        json += "\"wifi_mode\":\""+ _wifi->modeStr()                         + "\",";
        json += "\"ip\":\""      + _wifi->ip()                               + "\",";
        json += "\"ssid\":\""    + _wifi->ssid()                             + "\",";
        json += "\"uptime\":"    + String(millis()/1000)                      + ",";
        json += "\"heap\":"      + String(ESP.getFreeHeap());
        json += "}";
        _server.send(200, "application/json", json);
    }

    void _handleScan() {
        _server.send(200, "application/json", _wifi->scanNetworks());
    }

    void _handleWifiSave() {
        String body = _server.arg("plain");
        String ssid = _extractJson(body, "ssid");
        String pass = _extractJson(body, "pass");
        if (ssid.length() == 0) {
            _server.send(400, "text/plain", "Missing SSID");
            return;
        }
        // Use saveWifiCreds() -- bypasses toUpperCase() so passwords stay intact
        _parser->saveWifiCreds(ssid, pass);
        _server.send(200, "text/plain", "Saved. Rebooting...");
        delay(400);
        ESP.restart();
    }

    void _handleOTA() {
        HTTPUpload &upload = _server.upload();
        if (upload.status == UPLOAD_FILE_START) {
            Serial.printf("[OTA] Start: %s\n", upload.filename.c_str());
            if (!Update.begin(UPDATE_SIZE_UNKNOWN)) Update.printError(Serial);
        } else if (upload.status == UPLOAD_FILE_WRITE) {
            if (Update.write(upload.buf, upload.currentSize) != upload.currentSize)
                Update.printError(Serial);
        } else if (upload.status == UPLOAD_FILE_END) {
            if (Update.end(true)) {
                Serial.printf("[OTA] Done: %u bytes\n", upload.totalSize);
                _server.send(200, "text/plain", "OK rebooting");
                delay(500);
                ESP.restart();
            } else {
                Update.printError(Serial);
                _server.send(500, "text/plain", "OTA failed");
            }
        }
    }

    // Minimal JSON string extractor -- safe for simple ASCII values
    String _extractJson(const String &json, const String &key) {
        String search = "\"" + key + "\":\"";
        int start = json.indexOf(search);
        if (start < 0) return "";
        start += search.length();
        int end = json.indexOf("\"", start);
        if (end < 0) return "";
        return json.substring(start, end);
    }
};
