#pragma once

// =============================================================================
// pins.h — FootScanner hardware definitions
// Board: Seeed XIAO ESP32C3
// =============================================================================

// -----------------------------------------------------------------------------
// Motor 1 — TMC_1 (U3), UART address 0 (MS1=GND, MS2=GND)
// -----------------------------------------------------------------------------
#define PIN_M1_EN    D0   // GPIO2  — active LOW
#define PIN_M1_STEP  D1   // GPIO3
#define PIN_M1_DIR   D2   // GPIO4

// -----------------------------------------------------------------------------
// Motor 2 — TMC_2 (U2), UART address 1 (MS1=3.3V, MS2=GND)
// -----------------------------------------------------------------------------
#define PIN_M2_EN    D3   // GPIO5  — active LOW
#define PIN_M2_STEP  D9   // GPIO9
#define PIN_M2_DIR   D8   // GPIO8

// -----------------------------------------------------------------------------
// I2C bus → PCF8574 (U1) at 0x20
// -----------------------------------------------------------------------------
#define PIN_I2C_SDA  D4   // GPIO6
#define PIN_I2C_SCL  D5   // GPIO7

// -----------------------------------------------------------------------------
// TMC2209 UART — shared half-duplex bus via 1kΩ (R1) on TX
// -----------------------------------------------------------------------------
#define PIN_TMC_TX   D6   // GPIO21 — Serial1 TX → R1 → PDN_UART
#define PIN_TMC_RX   D7   // GPIO20 — Serial1 RX → PDN_UART (direct)

// -----------------------------------------------------------------------------
// PCF8574 interrupt (polled for now, INT pin wired for future ISR use)
// -----------------------------------------------------------------------------
#define PIN_IO_INT   D10  // GPIO10 — active LOW

// =============================================================================
// PCF8574 port bit assignments (P0–P7)
// Input pins kept HIGH via PCF_INPUT_MASK. Switch to GND = triggered (LOW).
// LEDs are active-low (current sink). Anode → 220Ω → 3.3V, cathode → PCF pin.
// =============================================================================
#define EXP_BIT_ENDSTOP_1  5   // P5 — Motor 1 home switch
#define EXP_BIT_ENDSTOP_2  4   // P4 — Motor 2 home switch
#define EXP_BIT_LED_RED    6   // P6 — Red LED   (0 = ON)
#define EXP_BIT_LED_GREEN  7   // P7 — Green LED (0 = ON)

// Mask to keep input pins floating-high on every write
#define PCF_INPUT_MASK  0x3F   // P0–P5 high

// =============================================================================
// TMC2209 parameters
// =============================================================================
#define TMC_M1_ADDR   0        // U3: MS1=GND MS2=GND  → addr 0
#define TMC_M2_ADDR   1        // U2: MS1=VIO MS2=GND  → addr 1
#define TMC_R_SENSE   0.11f    // BTT SilentStepStick v3 sense resistor (Ω)
#define TMC_BAUD      115200

// =============================================================================
// Motor defaults (factory values — overridden by NVS after first SET/SAVE)
// =============================================================================
#define DEFAULT_MAX_SPEED      3000.0f   // steps/sec
#define DEFAULT_ACCEL          1500.0f   // steps/sec²
#define DEFAULT_RMS_CURRENT    600       // mA  (conservative — raise if motors weak)
#define DEFAULT_MICROSTEP      16        // 1 2 4 8 16 32 64 128 256
#define DEFAULT_STEPS_PER_REV  200       // full steps per motor shaft revolution
#define DEFAULT_GEAR_RATIO     5.18f     // output turns per motor turn
#define DEFAULT_HOMING_SPEED   600.0f    // steps/sec during homing approach
#define DEFAULT_HOMING_BACKOFF 150       // steps to back off after endstop hit

// =============================================================================
// Scan defaults
// =============================================================================
#define DEFAULT_SCAN_POSITIONS  36       // photos per scan (every 10°)
#define DEFAULT_SCAN_SETTLE_MS  400      // ms to settle after move before trigger

// =============================================================================
// Network / system
// =============================================================================
#define TCP_PORT          23
#define WEB_PORT          80
#define AP_SSID_PREFIX    "FootScanner-"
#define AP_PASSWORD       "scansetup"
#define WIFI_TIMEOUT_MS   15000
#define WIFI_RETRY_MS     5000
#define NVS_NAMESPACE     "footscan"
#define FW_VERSION        "Test 6.18.2026"
#define DEVICE_NAME_DEF   "footscanner"

// =============================================================================
// PCF8574 I2C address — A0=A1=A2=GND → 0x20
// =============================================================================
#define PCF8574_ADDR  0x20
