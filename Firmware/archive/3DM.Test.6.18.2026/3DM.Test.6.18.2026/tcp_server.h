#pragma once
#include <functional>       // std::function
#include <WiFiServer.h>
#include <WiFiClient.h>
#include "cli_parser.h"

// =============================================================================
// tcp_server.h -- Single-client TCP CLI server on port 23 (telnet-compatible)
// =============================================================================

class TCPServer {
public:
    TCPServer(CLIParser *parser) : _parser(parser), _server(TCP_PORT) {}

    void begin() {
        _server.begin();
        Serial.println("[TCP] Listening on port " + String(TCP_PORT));
    }

    void update() {
        // Accept a new client if none is connected
        if (!_client || !_client.connected()) {
            _client = _server.available();
            if (_client) {
                Serial.println("[TCP] Client: " + _client.remoteIP().toString());
                _client.println("FootScanner v" FW_VERSION " -- type HELP");
                _client.flush();
                _buf = "";
            }
        }
        if (!_client || !_client.connected()) return;

        while (_client.available()) {
            char c = _client.read();
            if (c == '\r') continue;
            if (c == '\n') {
                _processLine(_buf);
                _buf = "";
            } else {
                if (_buf.length() < 256) _buf += c;
            }
        }
    }

    // Push an unsolicited message to a connected client (scan events, move-done, etc.)
    void push(const String &msg) {
        if (_client && _client.connected()) {
            _client.print(msg);
            _client.flush();
        }
    }

    bool hasClient() { return _client && _client.connected(); }

    // Set this in setup() to enable OTA via TCP:
    //   tcp.onOTA = handleOTA;
    std::function<bool(const String &url, WiFiClient &client)> onOTA = nullptr;

private:
    CLIParser  *_parser;
    WiFiServer  _server;
    WiFiClient  _client;
    String      _buf;

    void _processLine(const String &line) {
        if (line.length() == 0) return;

        // OTA gets special handling -- stream stays open for progress
        String upper = line;
        upper.trim();
        upper.toUpperCase();

        if (upper.startsWith("OTA ")) {
            String url = line.substring(4);
            url.trim();
            if (url.length() == 0) {
                _client.println("ERR OTA missing URL");
                return;
            }
            _client.println("OK OTA_START url=" + url);
            _client.flush();
            if (onOTA) {
                bool ok = onOTA(url, _client);
                if (ok) {
                    _client.println("OK OTA_DONE rebooting");
                    _client.flush();
                    delay(500);
                    ESP.restart();
                } else {
                    _client.println("ERR OTA_FAILED");
                }
            } else {
                _client.println("ERR OTA_NOT_CONFIGURED");
            }
            return;
        }

        String response = _parser->execute(line);
        _client.print(response);
        _client.flush();
    }
};
