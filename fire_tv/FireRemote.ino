// BLE HID Remote Control for Amazon Fire TV devices running Android-based Fire OS.
// NOTE: Intended for older Android-based Fire OS firmware (e.g., Fire TV Cube / older Fire TV Sticks),
// NOT Amazon's newer Linux-based Vega OS.

#include <KeyboardBLE.h>
#include <PicoBluetoothBLEHID.h>
#include <EEPROM.h>
// Note: gap.h and ble/sm.h are included transitively via PicoBluetoothBLEHID.h -> btstack.h

// EEPROM layout:
//   Bytes 0-5: allowed STB MAC (6 bytes)
//   Byte 6: validity flag (0xA5 = active, anything else = no restriction)
#define EEPROM_ALLOWED_MAC_OFFSET 0
#define EEPROM_VALID_FLAG_OFFSET  6
#define EEPROM_SIZE               7
#define EEPROM_VALID              0xA5

const int ledPin = LED_BUILTIN;
bool wasConnected = false;
unsigned long ledWinkUntil = 0;

// Allowed STB MAC (from EEPROM)
static uint8_t allowed_mac[6];
static bool allowed_mac_valid = false;

// Bonded STB MAC (captured on pairing complete)
static uint8_t bonded_mac[6];
static bool bonded_mac_valid = false;

void triggerLedWink() {
  ledWinkUntil = millis() + 120;
  digitalWrite(ledPin, LOW);
}

static void loadAllowedMacFromEEPROM() {
  EEPROM.begin(EEPROM_SIZE);
  EEPROM.get(EEPROM_ALLOWED_MAC_OFFSET, allowed_mac);
  uint8_t flag;
  EEPROM.get(EEPROM_VALID_FLAG_OFFSET, flag);
  allowed_mac_valid = (flag == EEPROM_VALID);
  EEPROM.end();
  if (allowed_mac_valid) {
    Serial.print("[PICO-W] MAC filter ENABLED: allowed STB MAC = ");
    for (int i = 0; i < 6; i++) {
      if (i > 0) Serial.print(":");
      if (allowed_mac[i] < 0x10) Serial.print('0');
      Serial.print(allowed_mac[i], HEX);
    }
    Serial.println();
  } else {
    Serial.println("[PICO-W] MAC filter DISABLED (open pairing mode)");
  }
}

static void saveAllowedMacToEEPROM() {
  EEPROM.begin(EEPROM_SIZE);
  EEPROM.put(EEPROM_ALLOWED_MAC_OFFSET, allowed_mac);
  EEPROM.put(EEPROM_VALID_FLAG_OFFSET, (uint8_t)(allowed_mac_valid ? EEPROM_VALID : 0x00));
  EEPROM.commit();
  EEPROM.end();
}

static void parseMacCommand(char *hexStr, uint8_t *macOut) {
  for (int i = 0; i < 6; i++) {
    char byteStr[3] = {hexStr[i * 2], hexStr[i * 2 + 1], '\0'};
    macOut[i] = (uint8_t)strtol(byteStr, NULL, 16);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(ledPin, OUTPUT);

  // Load allowed MAC from EEPROM
  loadAllowedMacFromEEPROM();

  // Initialize BLE Keyboard as "Witless RCU"
  KeyboardBLE.begin("Witless RCU");

  Serial.println("[PICO-W] Witless RCU (Fire TV) started!");
}

#define KEY_MODE_TAP  0
#define KEY_MODE_DOWN 1
#define KEY_MODE_HOLD 2

bool executeKeyAction(const char *key, int mode, unsigned long holdMs = 50) {
  if (strcasecmp(key, "u") == 0 || strcasecmp(key, "up") == 0) {
    Serial.println("[PICO-W] Key: UP");
    KeyboardBLE.press(KEY_UP_ARROW);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.release(KEY_UP_ARROW);
    }
    return true;
  }
  if (strcasecmp(key, "d") == 0 || strcasecmp(key, "down") == 0) {
    Serial.println("[PICO-W] Key: DOWN");
    KeyboardBLE.press(KEY_DOWN_ARROW);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.release(KEY_DOWN_ARROW);
    }
    return true;
  }
  if (strcasecmp(key, "l") == 0 || strcasecmp(key, "left") == 0) {
    Serial.println("[PICO-W] Key: LEFT");
    KeyboardBLE.press(KEY_LEFT_ARROW);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.release(KEY_LEFT_ARROW);
    }
    return true;
  }
  if (strcasecmp(key, "r") == 0 || strcasecmp(key, "right") == 0) {
    Serial.println("[PICO-W] Key: RIGHT");
    KeyboardBLE.press(KEY_RIGHT_ARROW);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.release(KEY_RIGHT_ARROW);
    }
    return true;
  }
  if (strcasecmp(key, "s") == 0 || strcasecmp(key, "select") == 0 ||
      strcasecmp(key, "ok") == 0 || strcmp(key, " ") == 0) {
    Serial.println("[PICO-W] Key: SELECT (DPAD_CENTER)");
    KeyboardBLE.consumerPress(0x0041);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "e") == 0 || strcasecmp(key, "enter") == 0) {
    Serial.println("[PICO-W] Key: HARDWARE ENTER");
    KeyboardBLE.press(KEY_RETURN);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.release(KEY_RETURN);
    }
    return true;
  }
  if (strcasecmp(key, "b") == 0 || strcasecmp(key, "back") == 0) {
    Serial.println("[PICO-W] Key: BACK");
    KeyboardBLE.consumerPress(KEY_AC_BACK);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "h") == 0 || strcasecmp(key, "home") == 0) {
    Serial.println("[PICO-W] Key: HOME");
    KeyboardBLE.consumerPress(KEY_AC_HOME);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "n") == 0 || strcasecmp(key, "menu") == 0) {
    Serial.println("[PICO-W] Key: MENU");
    KeyboardBLE.consumerPress(0x0040);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcmp(key, "+") == 0 || strcmp(key, "=") == 0 ||
      strcasecmp(key, "volup") == 0 || strcasecmp(key, "volume_up") == 0) {
    Serial.println("[PICO-W] Key: VOLUME UP");
    KeyboardBLE.consumerPress(KEY_VOLUME_INCREMENT);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcmp(key, "-") == 0 || strcmp(key, "_") == 0 ||
      strcasecmp(key, "voldown") == 0 || strcasecmp(key, "volume_down") == 0) {
    Serial.println("[PICO-W] Key: VOLUME DOWN");
    KeyboardBLE.consumerPress(KEY_VOLUME_DECREMENT);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "m") == 0 || strcasecmp(key, "mute") == 0) {
    Serial.println("[PICO-W] Key: MUTE");
    KeyboardBLE.consumerPress(KEY_MUTE);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "p") == 0 || strcasecmp(key, "play") == 0 ||
      strcasecmp(key, "pause") == 0 || strcasecmp(key, "play_pause") == 0) {
    Serial.println("[PICO-W] Key: PLAY/PAUSE");
    KeyboardBLE.consumerPress(KEY_PLAY_PAUSE);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcmp(key, ">") == 0 || strcasecmp(key, "f") == 0 ||
      strcasecmp(key, "ff") == 0 || strcasecmp(key, "fast_forward") == 0) {
    Serial.println("[PICO-W] Key: FAST FORWARD");
    KeyboardBLE.consumerPress(0x00B3);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcmp(key, "<") == 0 || strcasecmp(key, "j") == 0 ||
      strcasecmp(key, "rw") == 0 || strcasecmp(key, "rewind") == 0) {
    Serial.println("[PICO-W] Key: REWIND");
    KeyboardBLE.consumerPress(0x00B4);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "o") == 0 || strcasecmp(key, "k") == 0 || strcasecmp(key, "power") == 0) {
    Serial.println("[PICO-W] Key: POWER / WAKE");
    KeyboardBLE.consumerPress(KEY_POWER);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  return false;
}

void loop() {
  bool isConnected = PicoBluetoothBLEHID.connected();

  if (isConnected && !wasConnected) {
    wasConnected = true;
    digitalWrite(ledPin, HIGH);
    Serial.println("\n[PICO-W] *** CONNECTED & BONDED TO FIRE TV! ***");
    Serial.println("[PICO-W] Type commands in serial:");
    Serial.println("  u: UP | d: DOWN | l: LEFT | r: RIGHT");
    Serial.println("  s/Enter: SELECT | b: BACK | h: HOME | n: MENU");
    Serial.println("  +: VOL UP | -: VOL DOWN | m: MUTE | p: PLAY/PAUSE");
    Serial.println("  >: FAST FORWARD | <: REWIND | o: POWER");
  } else if (!isConnected && wasConnected) {
    wasConnected = false;
    Serial.println("\n[PICO-W] Disconnected from Fire TV. Advertising...");
  }

  if (!isConnected) {
    digitalWrite(ledPin, (millis() / 250) % 2);
  } else if (millis() < ledWinkUntil) {
    digitalWrite(ledPin, LOW); // Wink OFF when sending a command
  } else {
    digitalWrite(ledPin, HIGH); // Solid ON when connected and idle
  }

  if (Serial.available()) {
    static char cmdBuffer[32];
    static int cmdIdx = 0;

    while (Serial.available() && cmdIdx < 31) {
      char c = Serial.read();
      if (c == '\n' || c == '\r') {
        cmdBuffer[cmdIdx] = '\0';
        cmdIdx = 0;

        // Handle MAC management commands
        if (cmdBuffer[0] == 'A' && strlen(cmdBuffer + 1) >= 12) {
          // A<12 hex chars> — set allowed STB MAC
          char *hexStr = cmdBuffer + 1;
          int len = strlen(hexStr);
          while (len > 0 && (hexStr[len - 1] == ' ' || hexStr[len - 1] == '\t')) {
            hexStr[len - 1] = '\0';
            len--;
          }
          if (len == 12) {
            parseMacCommand(hexStr, allowed_mac);
            allowed_mac_valid = true;
            saveAllowedMacToEEPROM();
            Serial.print("OK: allowed ");
            for (int i = 0; i < 6; i++) {
              if (i > 0) Serial.print(":");
              if (allowed_mac[i] < 0x10) Serial.print('0');
              Serial.print(allowed_mac[i], HEX);
            }
            Serial.println();
          } else {
            Serial.println("ERROR: MAC must be 12 hex chars");
          }
        } else if (strcmp(cmdBuffer, "C") == 0) {
          // C — clear allowed MAC
          allowed_mac_valid = false;
          saveAllowedMacToEEPROM();
          Serial.println("OK: cleared");
        } else if (strcmp(cmdBuffer, "L") == 0) {
          // L — list allowed MAC
          if (allowed_mac_valid) {
            Serial.print("ALLOWED: ");
            for (int i = 0; i < 6; i++) {
              if (i > 0) Serial.print(":");
              if (allowed_mac[i] < 0x10) Serial.print('0');
              Serial.print(allowed_mac[i], HEX);
            }
            Serial.println();
          } else {
            Serial.println("ALLOWED: none");
          }
        } else if (strcmp(cmdBuffer, "B") == 0) {
          // B — report bonded MAC
          if (bonded_mac_valid) {
            Serial.print("BONDED: ");
            for (int i = 0; i < 6; i++) {
              if (i > 0) Serial.print(":");
              if (bonded_mac[i] < 0x10) Serial.print('0');
              Serial.print(bonded_mac[i], HEX);
            }
            Serial.println();
          } else {
            Serial.println("BONDED: none");
          }
        } else if (strlen(cmdBuffer) > 0) {
          if (!isConnected) {
            Serial.println("[PICO-W] Key pressed while disconnected: re-triggering BLE advertising...");
            gap_advertisements_enable(1);
          } else {
            bool validKey = true;
            if (strcasecmp(cmdBuffer, "ku") == 0 || strncasecmp(cmdBuffer, "ku ", 3) == 0) {
              Serial.println("[PICO-W] Key: RELEASE ALL");
              KeyboardBLE.consumerRelease();
              KeyboardBLE.releaseAll();
            } else if (strncasecmp(cmdBuffer, "kd ", 3) == 0) {
              const char *targetKey = cmdBuffer + 3;
              while (*targetKey == ' ') targetKey++;
              if (strlen(targetKey) > 0) {
                validKey = executeKeyAction(targetKey, KEY_MODE_DOWN);
              } else {
                validKey = false;
              }
            } else if ((cmdBuffer[0] == 'H' || cmdBuffer[0] == 'h') && cmdBuffer[1] == ' ') {
              char keyName[32];
              unsigned long holdMs = 50;
              if (sscanf(cmdBuffer + 2, "%31s %lu", keyName, &holdMs) >= 1) {
                if (holdMs < 1) holdMs = 1;
                if (holdMs > 60000) holdMs = 60000;
                validKey = executeKeyAction(keyName, KEY_MODE_HOLD, holdMs);
              } else {
                validKey = false;
              }
            } else if (strcmp(cmdBuffer, "!") == 0 || strcasecmp(cmdBuffer, "reboot") == 0) {
              Serial.println("[PICO-W] Soft rebooting Pico W...");
              delay(100);
              rp2040.reboot();
            } else {
              validKey = executeKeyAction(cmdBuffer, KEY_MODE_TAP, 50);
            }
            if (validKey) {
              triggerLedWink();
            }
          }
        }
      } else {
        cmdBuffer[cmdIdx++] = c;
      }
    }
  }

  delay(20);
}
