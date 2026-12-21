#include <KeyboardBLE.h>
#include <PicoBluetoothBLEHID.h>
#include <HID_Bluetooth.h>
#include <EEPROM.h>
#include <btstack.h>

#define BLE_APPEARANCE_REMOTE_CONTROL 0x0180

const int ledPin = LED_BUILTIN;
bool wasConnected = false;
unsigned long ledWinkUntil = 0;

static uint8_t bonded_mac[6];
static bool bonded_mac_valid = false;

extern uint8_t *desc_keyboardBLE;
extern uint16_t desc_keyboardBLE_length;

// Manhattan Aero (TiVo OS) Primary Advertisement Data (21 bytes):
// Flags: 0x02, 0x01, 0x06
// 128-bit Service UUID: b9524502-bb08-11ec-8422-0242ac120002 (in little-endian)
// Note: Complete Local Name "Witless RCU" (13 bytes) is placed in Scan Response
// so both primary advertisement (21 bytes) and scan response (21 bytes) stay within the 31-byte BLE limit.
static uint8_t authentic_tivo_adv_data[] = {
  // Flags: General Discoverable, BR/EDR not supported
  0x02, 0x01, 0x06,
  // 128-bit Service UUID: b9524502-bb08-11ec-8422-0242ac120002
  0x11, 0x07,
  0x02, 0x00, 0x12, 0xAC, 0x42, 0x02, 0x22, 0x84, 0xEC, 0x11, 0x08, 0xBB, 0x02, 0x45, 0x52, 0xB9
};

// Manhattan Aero (TiVo OS) Scan Response Data (21 bytes):
// Complete Local Name: "Witless RCU"
// 16-bit Service UUID: 0x1812 (Human Interface Device)
// Appearance: 0x0180 (Generic Remote Control)
static uint8_t authentic_tivo_scan_data[] = {
  // Complete Local Name: "Witless RCU"
  0x0C, 0x09,
  'W', 'i', 't', 'l', 'e', 's', 's', ' ', 'R', 'C', 'U',
  // 16-bit Service UUID: 0x1812 (HID)
  0x03, 0x03, 0x12, 0x18,
  // Appearance: 0x0180 (Generic Remote Control)
  0x03, 0x19, 0x80, 0x01
};

static btstack_packet_callback_registration_t hci_event_callback_registration;
static btstack_packet_callback_registration_t sm_event_callback_registration;

static void hci_packet_handler(uint8_t packet_type, uint16_t channel, uint8_t *packet, uint16_t size) {
  if (packet_type != HCI_EVENT_PACKET) return;
  uint8_t event = hci_event_packet_get_type(packet);
  if (event == HCI_EVENT_DISCONNECTION_COMPLETE) {
    uint8_t reason = hci_event_disconnection_complete_get_reason(packet);
    Serial.printf("[BTSTACK] Disconnected! Reason: 0x%02X\n", reason);
  } else if (event == HCI_EVENT_LE_META) {
    uint8_t subevent = hci_event_le_meta_get_subevent_code(packet);
    if (subevent == HCI_SUBEVENT_LE_CONNECTION_COMPLETE) {
      bd_addr_t addr;
      gap_subevent_le_connection_complete_get_peer_address(packet, addr);
      Serial.printf("[BTSTACK] Connected to: %02X:%02X:%02X:%02X:%02X:%02X\n",
                    addr[0], addr[1], addr[2], addr[3], addr[4], addr[5]);
    }
  }
}

static void sm_packet_handler(uint8_t packet_type, uint16_t channel, uint8_t *packet, uint16_t size) {
  if (packet_type != HCI_EVENT_PACKET) return;
  uint8_t event = hci_event_packet_get_type(packet);
  if (event == SM_EVENT_JUST_WORKS_REQUEST) {
    hci_con_handle_t handle = sm_event_just_works_request_get_handle(packet);
    Serial.println("[BTSTACK] SM: Just Works Request -> confirming");
    sm_just_works_confirm(handle);
  } else if (event == SM_EVENT_PAIRING_COMPLETE) {
    uint8_t status = sm_event_pairing_complete_get_status(packet);
    Serial.printf("[BTSTACK] SM: Pairing Complete status: 0x%02X\n", status);
    if (status == 0) {
      sm_event_pairing_complete_get_address(packet, bonded_mac);
      bonded_mac_valid = true;
      Serial.printf("[BTSTACK] *** BONDED TO TIVO OS AS OFFICIAL REMOTE! ***\n");
    }
  }
}

void triggerLedWink() {
  ledWinkUntil = millis() + 120;
  digitalWrite(ledPin, LOW);
}

void applyAuthenticAdvertising() {
  bd_addr_t fresh_addr = {0xCE, 0x28, 0xC1, 0x0F, 0x63, 0x99};
  gap_random_address_set(fresh_addr);
  gap_advertisements_set_data(sizeof(authentic_tivo_adv_data), authentic_tivo_adv_data);
  gap_scan_response_set_data(sizeof(authentic_tivo_scan_data), authentic_tivo_scan_data);
  gap_advertisements_enable(1);
}

void setup() {
  Serial.begin(115200);
  pinMode(ledPin, OUTPUT);

  hci_event_callback_registration.callback = &hci_packet_handler;
  hci_add_event_handler(&hci_event_callback_registration);

  sm_event_callback_registration.callback = &sm_packet_handler;
  sm_add_event_handler(&sm_event_callback_registration);

  // Initialize KeyboardBLE to build internal layouts and report descriptors
  KeyboardBLE.begin("Witless RCU");
  PicoBluetoothBLEHID.end();

  // Start Bluetooth HID with Appearance 0x0180 (Remote Control)
  PicoBluetoothBLEHID.startHID("Witless RCU", "Witless RCU", BLE_APPEARANCE_REMOTE_CONTROL, desc_keyboardBLE, desc_keyboardBLE_length);

  // Apply fresh random address + Manhattan Aero advertising payload
  applyAuthenticAdvertising();

  Serial.println("[PICO-W] Witless RCU (Manhattan Aero / Fresh MAC: CE:28:C1:0F:63:99) started!");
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
    Serial.println("[PICO-W] Key: SELECT");
    KeyboardBLE.consumerPress(0x0041);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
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
  if (strcasecmp(key, "h") == 0 || strcasecmp(key, "home") == 0 ||
      strcasecmp(key, "t") == 0 || strcasecmp(key, "tivo") == 0) {
    Serial.println("[PICO-W] Key: HOME / TIVO (0x0040 Menu -> TiVo Dashboard)");
    KeyboardBLE.consumerPress(0x0040);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "g") == 0 || strcasecmp(key, "guide") == 0) {
    Serial.println("[PICO-W] Key: GUIDE (0x0223 AC Home -> TiVo EPG Guide)");
    KeyboardBLE.consumerPress(KEY_AC_HOME);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "n") == 0 || strcasecmp(key, "menu") == 0) {
    Serial.println("[PICO-W] Key: MENU (0x0040 Menu)");
    KeyboardBLE.consumerPress(0x0040);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "i") == 0 || strcasecmp(key, "info") == 0) {
    Serial.println("[PICO-W] Key: INFO");
    KeyboardBLE.consumerPress(0x0209);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcmp(key, "+") == 0 || strcmp(key, "=") == 0 ||
      strcasecmp(key, "volup") == 0 || strcasecmp(key, "volume_up") == 0) {
    Serial.println("[PICO-W] Key: VOL+");
    KeyboardBLE.consumerPress(KEY_VOLUME_INCREMENT);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcmp(key, "-") == 0 || strcmp(key, "_") == 0 ||
      strcasecmp(key, "voldown") == 0 || strcasecmp(key, "volume_down") == 0) {
    Serial.println("[PICO-W] Key: VOL-");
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
  if (strcmp(key, ">") == 0 || strcasecmp(key, "ff") == 0 ||
      strcasecmp(key, "fast_forward") == 0) {
    Serial.println("[PICO-W] Key: FF");
    KeyboardBLE.consumerPress(0x00B3);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcmp(key, "<") == 0 || strcasecmp(key, "rw") == 0 ||
      strcasecmp(key, "rewind") == 0) {
    Serial.println("[PICO-W] Key: RW");
    KeyboardBLE.consumerPress(0x00B4);
    if (mode != KEY_MODE_DOWN) {
      delay(holdMs);
      KeyboardBLE.consumerRelease();
    }
    return true;
  }
  if (strcasecmp(key, "o") == 0 || strcasecmp(key, "power") == 0) {
    Serial.println("[PICO-W] Key: POWER");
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
    Serial.println("\n[PICO-W] *** CONNECTED & BONDED TO TIVO OS AS OFFICIAL REMOTE! ***");
  } else if (!isConnected && wasConnected) {
    wasConnected = false;
    Serial.println("\n[PICO-W] Disconnected from TiVo OS. Re-applying authentic advertising...");
    applyAuthenticAdvertising();
  }

  if (!isConnected) {
    digitalWrite(ledPin, (millis() / 250) % 2);
  } else if (millis() < ledWinkUntil) {
    digitalWrite(ledPin, LOW);
  } else {
    digitalWrite(ledPin, HIGH);
  }

  if (Serial.available()) {
    static char cmdBuffer[32];
    static int cmdIdx = 0;

    while (Serial.available() && cmdIdx < 31) {
      char c = Serial.read();
      if (c == '\n' || c == '\r') {
        cmdBuffer[cmdIdx] = '\0';
        cmdIdx = 0;

        if (strlen(cmdBuffer) > 0) {
          if (!isConnected) {
            Serial.println("[PICO-W] Waking Witless RCU advertising...");
            applyAuthenticAdvertising();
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
