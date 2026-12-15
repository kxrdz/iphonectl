// ESP32 as a Bluetooth LE mouse + keyboard for the iPhone.
//
// Commands arrive line by line over USB serial (115200 baud, /dev/ttyUSB0).
// Every line is answered with "OK ..." or "ERR ...".
// Same protocol as the Pico variant:
//   PING | STATUS | MOVE dx dy | HOME | CLICK | RCLICK | DOWN | UP | DRAG dx dy
//   SCROLL n | TYPE text | KEY name[+name] | WAIT ms
//   PUSH sx sy n   send n fast reports (sx,sy): push the pointer against an edge
//   SET STEP n | SET DELAY ms | SET CLICKMS ms | GET | RELEASE | VERSION
//
// 2.0.0: VERSION command; buttons and keys are released when the BLE link drops.

#include <Arduino.h>
#include <NimBLEDevice.h>
#include <NimBLEHIDDevice.h>

#define FW_VERSION "2.0.0"
#define DEVICE_NAME "ESP32-Maus"  // bonded on the iPhone: do not rename
#define LED_PIN 2  // blue LED on most DevKits: on = iPhone connected

static const uint8_t RID_KBD = 1;
static const uint8_t RID_MOUSE = 2;

// HID descriptor: keyboard (report 1) + mouse with wheel (report 2)
static const uint8_t reportMap[] = {
    // ---- Keyboard ----
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x85, RID_KBD,
    0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00, 0x25, 0x01,
    0x75, 0x01, 0x95, 0x08, 0x81, 0x02,              // modifier bits
    0x95, 0x01, 0x75, 0x08, 0x81, 0x01,              // reserved
    0x95, 0x05, 0x75, 0x01, 0x05, 0x08, 0x19, 0x01, 0x29, 0x05,
    0x91, 0x02,                                      // LEDs (output)
    0x95, 0x01, 0x75, 0x03, 0x91, 0x01,
    0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65,
    0x05, 0x07, 0x19, 0x00, 0x29, 0x65, 0x81, 0x00,  // 6 keys
    0xC0,
    // ---- Mouse ----
    0x05, 0x01, 0x09, 0x02, 0xA1, 0x01, 0x85, RID_MOUSE,
    0x09, 0x01, 0xA1, 0x00,
    0x05, 0x09, 0x19, 0x01, 0x29, 0x05, 0x15, 0x00, 0x25, 0x01,
    0x95, 0x05, 0x75, 0x01, 0x81, 0x02,              // 5 buttons
    0x95, 0x01, 0x75, 0x03, 0x81, 0x03,              // padding
    0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x09, 0x38,
    0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x03, 0x81, 0x06,  // X, Y, wheel
    0x05, 0x0C, 0x0A, 0x38, 0x02,
    0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x01, 0x81, 0x06,  // horizontal wheel
    0xC0, 0xC0};

static NimBLEServer* server;
static NimBLEHIDDevice* hid;
static NimBLECharacteristic* inKbd;
static NimBLECharacteristic* outKbd;
static NimBLECharacteristic* inMouse;
static volatile bool connected = false;

struct Config {
  int step = 10;     // max counts per mouse report
  int delayMs = 15;  // pause between reports (BLE interval on the iPhone ~15 ms)
  int clickMs = 60;  // click duration
} cfg;
static const int HOME_REPEAT = 60;
static uint8_t mouseButtons = 0;

class ServerCB : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer*) override {
    connected = true;
    digitalWrite(LED_PIN, HIGH);
  }
  void onDisconnect(NimBLEServer*) override {
    connected = false;
    mouseButtons = 0;  // never come back with a button held
    digitalWrite(LED_PIN, LOW);
    NimBLEDevice::startAdvertising();
  }
};

// ---------------- Sending HID ----------------
static void sendMouse(int x, int y, int wheel) {
  uint8_t r[5] = {mouseButtons, (uint8_t)(int8_t)x, (uint8_t)(int8_t)y,
                  (uint8_t)(int8_t)wheel, 0};
  inMouse->setValue(r, sizeof(r));
  inMouse->notify();
}

static void sendKeys(uint8_t mods, const uint8_t* codes, int n) {
  uint8_t r[8] = {mods, 0, 0, 0, 0, 0, 0, 0};
  for (int i = 0; i < n && i < 6; i++) r[2 + i] = codes[i];
  inKbd->setValue(r, sizeof(r));
  inKbd->notify();
}

static void releaseKeys() { sendKeys(0, nullptr, 0); }

static void tapKey(uint8_t mods, uint8_t code) {
  sendKeys(mods, &code, code ? 1 : 0);
  delay(cfg.delayMs);
  releaseKeys();
  delay(cfg.delayMs);
}

static int clampi(int v, int lim) { return v < -lim ? -lim : (v > lim ? lim : v); }

static void moveRel(int dx, int dy) {
  while (dx || dy) {
    int sx = clampi(dx, cfg.step), sy = clampi(dy, cfg.step);
    sendMouse(sx, sy, 0);
    dx -= sx;
    dy -= sy;
    delay(cfg.delayMs);
  }
}

static void home() {
  for (int i = 0; i < HOME_REPEAT; i++) {
    sendMouse(-127, -127, 0);
    delay(cfg.delayMs);
  }
  delay(50);
}

static void setButtons(uint8_t b) {
  mouseButtons = b;
  sendMouse(0, 0, 0);
  delay(cfg.delayMs);
}

static void click(uint8_t button) {
  setButtons(mouseButtons | button);
  delay(cfg.clickMs);
  setButtons(mouseButtons & ~button);
}

// ---------------- Character -> HID code (US layout) ----------------
static bool asciiToKey(char c, uint8_t& code, uint8_t& mods) {
  static const char plain[] = "-=[]\\;'`,./";
  static const char shifted[] = "_+{}|:\"~<>?";
  static const uint8_t symCodes[] = {0x2D, 0x2E, 0x2F, 0x30, 0x31, 0x33,
                                     0x34, 0x35, 0x36, 0x37, 0x38};
  static const char shiftDigits[] = "!@#$%^&*()";
  mods = 0;
  if (c >= 'a' && c <= 'z') { code = 0x04 + (c - 'a'); return true; }
  if (c >= 'A' && c <= 'Z') { code = 0x04 + (c - 'A'); mods = 0x02; return true; }
  if (c >= '1' && c <= '9') { code = 0x1E + (c - '1'); return true; }
  if (c == '0') { code = 0x27; return true; }
  if (c == ' ') { code = 0x2C; return true; }
  if (c == '\t') { code = 0x2B; return true; }
  if (c == '\n') { code = 0x28; return true; }
  for (int i = 0; plain[i]; i++) {
    if (c == plain[i]) { code = symCodes[i]; return true; }
    if (c == shifted[i]) { code = symCodes[i]; mods = 0x02; return true; }
  }
  for (int i = 0; shiftDigits[i]; i++) {
    if (c == shiftDigits[i]) { code = (i == 9) ? 0x27 : 0x1E + i; mods = 0x02; return true; }
  }
  return false;
}

struct NamedKey { const char* name; uint8_t code; uint8_t mod; };
static const NamedKey NAMED[] = {
    {"ENTER", 0x28, 0}, {"RETURN", 0x28, 0}, {"ESC", 0x29, 0}, {"ESCAPE", 0x29, 0},
    {"BACKSPACE", 0x2A, 0}, {"BKSP", 0x2A, 0}, {"TAB", 0x2B, 0}, {"SPACE", 0x2C, 0},
    {"DELETE", 0x4C, 0}, {"DEL", 0x4C, 0},
    {"RIGHT", 0x4F, 0}, {"LEFT", 0x50, 0}, {"DOWN", 0x51, 0}, {"UP", 0x52, 0},
    {"HOME", 0x4A, 0}, {"END", 0x4D, 0}, {"PAGEUP", 0x4B, 0}, {"PAGEDOWN", 0x4E, 0},
    {"CTRL", 0, 0x01}, {"CONTROL", 0, 0x01}, {"SHIFT", 0, 0x02},
    {"ALT", 0, 0x04}, {"OPTION", 0, 0x04}, {"OPT", 0, 0x04},
    {"GUI", 0, 0x08}, {"CMD", 0, 0x08}, {"COMMAND", 0, 0x08}, {"WIN", 0, 0x08},
};

// One key name -> code/mod. false = unknown
static bool lookupKey(String name, uint8_t& code, uint8_t& mod) {
  name.trim();
  String up = name;
  up.toUpperCase();
  code = 0; mod = 0;
  for (auto& k : NAMED) {
    if (up == k.name) { code = k.code; mod = k.mod; return true; }
  }
  if (up.length() >= 2 && up[0] == 'F') {  // F1..F12
    int n = up.substring(1).toInt();
    if (n >= 1 && n <= 12) { code = 0x3A + (n - 1); return true; }
  }
  if (name.length() == 1) {
    char c = name[0];
    if (c >= 'A' && c <= 'Z') c = c - 'A' + 'a';  // KEY GUI+H == GUI+h
    return asciiToKey(c, code, mod);
  }
  return false;
}

// ---------------- Commands ----------------
static String execute(String line) {
  line.trim();
  int sp = line.indexOf(' ');
  String cmd = sp < 0 ? line : line.substring(0, sp);
  String rest = sp < 0 ? "" : line.substring(sp + 1);
  cmd.toUpperCase();

  if (cmd == "PING") return "PONG";
  if (cmd == "VERSION") return "OK VERSION " FW_VERSION;
  if (cmd == "STATUS") return connected ? "OK CONNECTED" : "OK DISCONNECTED";
  if (cmd == "GET") {
    return "OK STEP=" + String(cfg.step) + " DELAY=" + String(cfg.delayMs) +
           " CLICKMS=" + String(cfg.clickMs);
  }
  if (cmd == "SET") {
    int s2 = rest.indexOf(' ');
    if (s2 < 0) return "ERR SET name value";
    String name = rest.substring(0, s2);
    name.toUpperCase();
    int v = max(0L, rest.substring(s2 + 1).toInt());
    if (name == "STEP") cfg.step = constrain(v, 1, 127);
    else if (name == "DELAY") cfg.delayMs = v;
    else if (name == "CLICKMS") cfg.clickMs = v;
    else return "ERR SET knows: STEP, DELAY, CLICKMS";
    return "OK";
  }
  if (cmd == "WAIT") { delay(max(0L, rest.toInt())); return "OK"; }

  // Everything below needs a Bluetooth connection
  static const char* HID_CMDS[] = {"MOVE", "HOME", "CLICK", "RCLICK", "DOWN", "UP",
                                   "DRAG", "SCROLL", "TYPE", "KEY", "RELEASE", "PUSH"};
  bool known = false;
  for (auto c : HID_CMDS) if (cmd == c) known = true;
  if (!known) return "ERR unknown command: " + cmd;
  if (!connected) return "ERR iPhone not connected";

  int a = 0, b = 0;
  if (cmd == "MOVE" || cmd == "DRAG") {
    if (sscanf(rest.c_str(), "%d %d", &a, &b) != 2) return "ERR expected 2 numbers";
  }
  if (cmd == "PUSH") {
    int n = 0;
    if (sscanf(rest.c_str(), "%d %d %d", &a, &b, &n) != 3) return "ERR expected sx sy n";
    a = clampi(a, 127); b = clampi(b, 127); n = constrain(n, 0, 200);
    for (int i = 0; i < n; i++) { sendMouse(a, b, 0); delay(cfg.delayMs); }
    delay(30);
    return "OK";
  }
  if (cmd == "MOVE") moveRel(a, b);
  else if (cmd == "HOME") home();
  else if (cmd == "CLICK") click(0x01);
  else if (cmd == "RCLICK") click(0x02);
  else if (cmd == "DOWN") setButtons(mouseButtons | 0x01);
  else if (cmd == "UP") setButtons(mouseButtons & ~0x01);
  else if (cmd == "DRAG") {
    setButtons(mouseButtons | 0x01);
    delay(50);
    moveRel(a, b);
    delay(50);
    setButtons(mouseButtons & ~0x01);
  } else if (cmd == "SCROLL") {
    int n = rest.toInt();
    while (n) {
      int s = clampi(n, 127);
      sendMouse(0, 0, s);
      n -= s;
      delay(cfg.delayMs);
    }
  } else if (cmd == "TYPE") {
    int skipped = 0;
    for (size_t i = 0; i < rest.length(); i++) {
      uint8_t code, mod;
      if (asciiToKey(rest[i], code, mod)) tapKey(mod, code);
      else skipped++;
    }
    if (skipped) return "OK TYPE (" + String(skipped) + " chars skipped, not in US layout)";
  } else if (cmd == "KEY") {
    uint8_t mods = 0, codes[6];
    int n = 0;
    String combo = rest;
    combo.replace(' ', '+');
    while (combo.length()) {
      int p = combo.indexOf('+');
      String part = p < 0 ? combo : combo.substring(0, p);
      combo = p < 0 ? "" : combo.substring(p + 1);
      if (!part.length()) continue;
      uint8_t c, m;
      if (!lookupKey(part, c, m)) return "ERR unknown key: " + part;
      mods |= m;
      if (c && n < 6) codes[n++] = c;
    }
    if (!mods && !n) return "ERR KEY without a key";
    sendKeys(mods, codes, n);
    delay(40);
    releaseKeys();
    delay(cfg.delayMs);
  } else if (cmd == "RELEASE") {
    mouseButtons = 0;
    sendMouse(0, 0, 0);
    releaseKeys();
  }
  return "OK";
}

// ---------------- Setup / Loop ----------------
void setup() {
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  Serial.begin(115200);

  NimBLEDevice::init(DEVICE_NAME);
  NimBLEDevice::setSecurityAuth(true, true, true);  // bonding: the iPhone reconnects by itself later
  NimBLEDevice::setSecurityIOCap(BLE_HS_IO_NO_INPUT_OUTPUT);

  server = NimBLEDevice::createServer();
  server->setCallbacks(new ServerCB());

  hid = new NimBLEHIDDevice(server);
  inKbd = hid->inputReport(RID_KBD);
  outKbd = hid->outputReport(RID_KBD);
  inMouse = hid->inputReport(RID_MOUSE);
  hid->manufacturer()->setValue("DIY");
  hid->pnp(0x02, 0xe502, 0xa111, 0x0210);
  hid->hidInfo(0x00, 0x01);
  hid->reportMap((uint8_t*)reportMap, sizeof(reportMap));
  hid->startServices();
  hid->setBatteryLevel(100);

  NimBLEAdvertising* adv = server->getAdvertising();
  adv->setAppearance(0x03C0);  // generic HID
  adv->addServiceUUID(hid->hidService()->getUUID());
  adv->setScanResponse(true);
  adv->start();

  Serial.println("READY");
}

void loop() {
  static String buf;
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (buf.length()) Serial.println(execute(buf));
      buf = "";
    } else if (buf.length() < 1024) {
      buf += c;
    }
  }
  delay(1);
}
