#pragma once
// =============================================================================
// board.h — 3D-Me Controller Board v1.0.0 (XIAO ESP32-C3)
// Pin map taken from the KiCad netlist (Hardware/ECAD/KiCad/Controller Board/
// 3DM Controller Board 1.0.0). Endstops are no longer used: J3/J4 and PCF8574
// P4/P5 are left free.
// =============================================================================
#include <Arduino.h>

#define FW_VERSION      "2.1.0"
#define BOARD_REV       "1.0.0"

// Mechanics (3D-Me 1.2): both motors drive their cycloidal gearbox through a
// 16T:16T GT2 belt. Azimuth = base joint, 100 mm cycloidal 50:1. Polar = arm joint,
// 80 mm cycloidal 30:1. Ratios/limits are runtime settings (SET az.ratio ...).

// ---- Motor 1 = AZIMUTH axis (U3, TMC_1, UART address 0: MS1=GND MS2=GND) ----
#define PIN_AZ_EN       D0      // GPIO2  (active LOW)
#define PIN_AZ_STEP     D1      // GPIO3
#define PIN_AZ_DIR      D2      // GPIO4
#define TMC_AZ_ADDR     0

// ---- Motor 2 = POLAR axis (U2, TMC_2, UART address 1: MS1=3V3 MS2=GND) ----
#define PIN_POL_EN      D3      // GPIO5  (active LOW)
#define PIN_POL_STEP    D9      // GPIO9  (strapping pin — XIAO pull-up keeps it high at boot)
#define PIN_POL_DIR     D8      // GPIO8  (strapping pin)
#define TMC_POL_ADDR    1

// ---- TMC2209 single-wire UART: TX -> R1 (1k) -> PDN_UART bus <- RX ----------
#define PIN_TMC_TX      D6      // GPIO21
#define PIN_TMC_RX      D7      // GPIO20
#define TMC_BAUD        115200
#define TMC_R_SENSE     0.11f   // SilentStepStick / BTT TMC2209 sense resistor

// ---- I2C -> PCF8574 (U1, A0..A2 = GND -> 0x20) ------------------------------
#define PIN_SDA         D4      // GPIO6
#define PIN_SCL         D5      // GPIO7
#define PIN_PCF_INT     D10     // GPIO10, open drain, no pull-up on board (unused)
#define PCF8574_ADDR    0x20
#define PCF_BIT_LED_RED   6     // P6, active LOW (anode -> 220R -> 3V3)
#define PCF_BIT_LED_GREEN 7     // P7, active LOW
// P0..P5 are free (P4/P5 were the endstops; J3/J4 still have 10k pull-ups).

// ---- Network -----------------------------------------------------------------
#define TCP_PORT        23
#define WEB_PORT        80
#define AP_PREFIX       "FootScanner-"
#define AP_PASSWORD     "scansetup"
#define WIFI_TIMEOUT_MS 15000
#define MAX_TCP_CLIENTS 3
