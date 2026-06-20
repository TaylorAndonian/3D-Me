/*
 * TMC2209 Dual Driver UART Test
 * MCU:    Seeed XIAO ESP32-C3
 * Driver: 2x BIGTREETECH TMC2209 v1.3
 *
 * Wiring:
 *   XIAO GPIO21 (TX) --[1kΩ]--+-- Driver1 "RX" pin
 *   XIAO GPIO20 (RX) ----------+-- Driver2 "RX" pin
 *                              (all four wires meet at one junction)
 *
 *   Driver 1: MS1=GND, MS2=GND → address 0
 *   Driver 2: MS1=3V3, MS2=GND → address 1
 *
 *   Both drivers: EN=GND, VIO=3V3, VM=12-28V, GND=common GND
 *
 * Library: TMCStepper (install via Arduino Library Manager)
 */

#include <TMCStepper.h>

// ── Pin definitions ──────────────────────────────────────────────
#define UART_RX_PIN   20
#define UART_TX_PIN   21

// ── Driver config ────────────────────────────────────────────────
#define R_SENSE       0.11f

TMC2209Stepper driver1(&Serial1, R_SENSE, 0b00);  // address 0
TMC2209Stepper driver2(&Serial1, R_SENSE, 0b01);  // address 1

// ── Test one driver ──────────────────────────────────────────────
bool testDriver(TMC2209Stepper &drv, uint8_t addr) {
  Serial.print("\n--- Driver at address ");
  Serial.print(addr);
  Serial.println(" ---");

  // Version check
  uint8_t ver = drv.version();
  Serial.print("Version (expect 0x21): 0x");
  Serial.println(ver, HEX);
  if (ver != 0x21) {
    Serial.println("[FAIL] Version register — check wiring and address pins");
    return false;
  }
  Serial.println("[PASS] Version register");

  // IFCNT before
  uint8_t ifcnt_before = drv.IFCNT();
  Serial.print("IFCNT before write: ");
  Serial.println(ifcnt_before);

  // Current settings
  Serial.print("Microsteps:   "); Serial.println(drv.microsteps());
  Serial.print("Run current:  "); Serial.println(drv.irun());
  Serial.print("Hold current: "); Serial.println(drv.ihold());
  Serial.print("SpreadCycle:  "); Serial.println(drv.en_spreadCycle() ? "enabled" : "disabled (stealthChop)");

  // Write/readback
  drv.microsteps(16);
  uint16_t readback = drv.microsteps();
  Serial.print("Set microsteps=16, readback: ");
  Serial.println(readback);
  if (readback == 16) {
    Serial.println("[PASS] Write/readback");
  } else {
    Serial.println("[FAIL] Write/readback");
  }
  drv.microsteps(256); // restore

  // IFCNT after
  uint8_t ifcnt_after = drv.IFCNT();
  Serial.print("IFCNT after writes: ");
  Serial.print(ifcnt_after);
  if (ifcnt_after != ifcnt_before) {
    Serial.println(" [PASS] IFCNT incremented");
  } else {
    Serial.println(" [FAIL] IFCNT did not change");
  }

  return (ver == 0x21 && readback == 16);
}

// ────────────────────────────────────────────────────────────────
void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println("\n=============================");
  Serial.println(" TMC2209 Dual UART Test");
  Serial.println("=============================");

  Serial1.begin(115200, SERIAL_8N1, UART_RX_PIN, UART_TX_PIN);
  driver1.begin();
  driver2.begin();

  bool ok1 = testDriver(driver1, 0);
  bool ok2 = testDriver(driver2, 1);

  Serial.println("\n=============================");
  Serial.print(" Driver 1 (addr 0): "); Serial.println(ok1 ? "PASS" : "FAIL");
  Serial.print(" Driver 2 (addr 1): "); Serial.println(ok2 ? "PASS" : "FAIL");
  Serial.println("=============================");
  Serial.println("\nHeartbeat...\n");
}

void loop() {
  static uint32_t last = 0;
  if (millis() - last >= 2000) {
    last = millis();
    Serial.print("IFCNT  drv1=");
    Serial.print(driver1.IFCNT());
    Serial.print("  drv2=");
    Serial.println(driver2.IFCNT());
  }
}
