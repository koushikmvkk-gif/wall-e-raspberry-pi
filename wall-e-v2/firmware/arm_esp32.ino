/*
 * WALL-E  |  ESP32 #3  ARM / NECK MOTION UNIT   (two control modes)
 *
 *   MODE 1  AUTO        The ESP32 is connected to the Raspberry Pi 5 by USB. The Pi sends the commands
 *                       (voice, gestures, camera-guided pick-up). WiFi/web control is locked.
 *   MODE 2  STANDALONE  No Pi talking to it (cable unplugged / Pi off). The ESP32 joins your phone HOTSPOT,
 *                       shows its IP address on the 0.96" OLED and serves a web page where you can move the
 *                       4 servos one by one and press one-click buttons: HI, SHAKE HAND, PICK OBJECT.
 *   It switches by itself: Pi heard in the last 3 s = AUTO, otherwise STANDALONE.
 *
 * Hardware:  PCA9685 (I2C 0x40) -> 4 x MG996R   |   L298N -> 2 x N20 gripper motors   |   SSD1306 0.96" OLED (I2C 0x3C)
 *   PCA9685 servo board (I2C bus 1):  SDA = GPIO21, SCL = GPIO22, VCC = 3V3, GND.  Servo power: separate 6 V into PCA9685 V+.
 *   OLED (its OWN I2C bus 2):         SDA = GPIO19, SCL = GPIO23, VCC = 3V3, GND.  (no pins are shared)
 *   L298N  ENA=GPIO25 IN1=GPIO26 IN2=GPIO27 (right gripper)   ENB=GPIO32 IN3=GPIO33 IN4=GPIO18 (left gripper)
 *   Servo channels (PCA9685):  2 = S1 right base | 3 = S2 right shoulder | 4 = S3 left base | 5 = S4 left shoulder   (no neck servos)
 *
 * Libraries (Library Manager): Adafruit PWM Servo Driver Library, Adafruit SSD1306, Adafruit GFX Library.
 * Works with ESP32 Arduino core 2.x and 3.x.   Board: "ESP32 Dev Module".
 *
 * Serial commands from the Pi (unchanged, 115200 baud, one per line):
 *   PING -> PONG WALLE-ARM | A <ch> <deg> | X <ch> | G <side R/L> <dir> <duty> [ms] | H (heartbeat) | ?
 */
#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <WebServer.h>
#include <Adafruit_PWMServoDriver.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

#include "secrets.h"  // Create this local-only file from secrets.example.h; never commit it.
const char* HOTSPOT_SSID = WALL_E_HOTSPOT_SSID;
const char* HOTSPOT_PASS = WALL_E_HOTSPOT_PASS;
const char* FALLBACK_AP_SSID = "WALLE-ARM";            // if the hotspot is not found the ESP32 makes its OWN WiFi
const char* FALLBACK_AP_PASS = WALL_E_FALLBACK_AP_PASS; // use a unique local password (at least 8 characters)
const unsigned long WIFI_TRY_MS = 20000;               // how long to try the hotspot before the fallback
const int GRIP_CLOSE_DIR[2] = {1, 1};                  // {right, left}: set -1 if "Close" opens that gripper
// ======================================================

const unsigned long PI_WAIT_MS = 4000;                 // after power-up: wait this long for the Pi
const unsigned long PI_TIMEOUT_MS = 3000;              // Pi silent this long = disconnected (Pi sends H every 1 s)
const int SDA_PIN = 21, SCL_PIN = 22;                  // I2C bus 1 (Wire):  PCA9685 servo board ONLY
const int OLED_SDA = 19, OLED_SCL = 23;                // I2C bus 2 (Wire1): OLED ONLY - separate pins, nothing is shared
const int SERVO_MIN_US = 600, SERVO_MAX_US = 2400;
const float MANUAL_SPEED = 4.0f;                       // degrees per 15 ms when you drag a slider

// Types used in function signatures must be defined BEFORE the first function (the Arduino IDE auto-generates prototypes).
const int NS = 4;                                       // servos: S1, S2, S3, S4
// a[] = {S1, S2, S3, S4}; -1 = leave that servo alone.   grip: 1 = close LEFT, -1 = open LEFT, 0 = nothing
struct Step { int16_t a[NS]; uint16_t hold; int8_t grip; };

Adafruit_PWMServoDriver pca(0x40);
Adafruit_SSD1306 oledA(128, 64, &Wire1, -1);       // OLED on its own I2C bus (Wire1, GPIO19/23)
Adafruit_SSD1306 oledB(128, 64, &Wire, -1);        // fallback: OLED found on the servo bus (GPIO21/22)
Adafruit_SSD1306* oled = &oledA;
const char* oledWhere = "none";
bool pcaOK = false;
// Pi link statistics (shown by the "?" command and the web page "Diagnostics")
unsigned long linesRx = 0, errRx = 0, lastRxMs = 0;
char lastCmd[28] = "";
bool oledOK = false;
WebServer server(80);

// ---------------------------------------------------------------- grippers (L298N)
struct Grip { int en, in1, in2; unsigned long stopAt; bool timed; bool holdAfter; int holdDir; };
Grip grips[2] = { {25, 26, 27, 0, false, false, 0},     // 0 = right (L298N channel A)
                  {32, 33, 18, 0, false, false, 0} };   // 1 = left  (L298N channel B)

const int PWM_FREQ = 1000, PWM_RES = 8;
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  #define PWM_ATTACH(pin, ch) ledcAttach(pin, PWM_FREQ, PWM_RES)
  #define PWM_WRITE(pin, ch, duty) ledcWrite(pin, duty)
#else
  #define PWM_ATTACH(pin, ch) do { ledcSetup(ch, PWM_FREQ, PWM_RES); ledcAttachPin(pin, ch); } while (0)
  #define PWM_WRITE(pin, ch, duty) ledcWrite(ch, duty)
#endif

const int GRIP_DUTY = 100, GRIP_HOLD_DUTY = 30;        // % while moving / % kept on after closing (same as config.py)
const unsigned long GRIP_MS = 1200;                    // open / close time (same as GRIP_CLOSE_SEC)

void gripSet(int i, int dir, int dutyPct) {
  dutyPct = constrain(dutyPct, 0, 100);
  int duty = map(dutyPct, 0, 100, 0, 255);
  if (dir == 0 || duty == 0) {
    PWM_WRITE(grips[i].en, i, 0);
    digitalWrite(grips[i].in1, LOW); digitalWrite(grips[i].in2, LOW);
    grips[i].timed = false; grips[i].holdAfter = false;
    return;
  }
  digitalWrite(grips[i].in1, dir > 0 ? HIGH : LOW);
  digitalWrite(grips[i].in2, dir > 0 ? LOW : HIGH);
  PWM_WRITE(grips[i].en, i, duty);
}

// standalone gripper: closing keeps a gentle squeeze (GRIP_HOLD_DUTY) so the object does not slip
void gripStandalone(int i, bool closing) {
  int dir = closing ? GRIP_CLOSE_DIR[i] : -GRIP_CLOSE_DIR[i];
  gripSet(i, dir, GRIP_DUTY);
  grips[i].timed = true;
  grips[i].stopAt = millis() + GRIP_MS;
  grips[i].holdAfter = closing;
  grips[i].holdDir = dir;
}

// ---------------------------------------------------------------- servos
struct Servo { const char* name; uint8_t ch; int minA, maxA, home; float cur, tgt; bool known; int lastW; };
Servo sv[NS] = {
  {"S1 right base",     2,   0, 180, 180, 0, 0, false, -1},
  {"S2 right shoulder", 3,   0, 180, 180, 0, 0, false, -1},
  {"S3 left base",      4,   0, 180,   0, 0, 0, false, -1},
  {"S4 left shoulder",  5,   0, 180, 180, 0, 0, false, -1},
};

void servoAngle(int ch, int deg) {
  deg = constrain(deg, 0, 180);
  pca.writeMicroseconds(ch, SERVO_MIN_US + (long)(SERVO_MAX_US - SERVO_MIN_US) * deg / 180);
}
int idxOfCh(int ch) { for (int i = 0; i < NS; i++) if (sv[i].ch == ch) return i; return -1; }

// ---------------------------------------------------------------- modes
enum Mode { M_WAIT, M_AUTO, M_STANDALONE };
Mode mode = M_WAIT;
bool piSeen = false;
unsigned long lastPi = 0;
bool piActive() { return piSeen && (millis() - lastPi) < PI_TIMEOUT_MS; }

// ---------------------------------------------------------------- gesture sequences (standalone)
#define K -1
const Step SEQ_HOME[] = { {{180, 180, 0, 180}, 200, 0} };

// HI:  initial -> (S2 90, S1 0) -> [ (S2 135, S1 0) -> (S2 135, S1 30) ] x3 -> S2 90 -> initial
const Step SEQ_HELLO[] = {
  {{180, 180, 0, 180}, 300, 0},        // initial position
  {{  0,  90, K,  K }, 300, 0},        // S2 90, S1 0
  {{  0, 135, K,  K }, 150, 0}, {{ 30, 135, K, K}, 150, 0},     // wave 1
  {{  0, 135, K,  K }, 150, 0}, {{ 30, 135, K, K}, 150, 0},     // wave 2
  {{  0, 135, K,  K }, 150, 0}, {{ 30, 135, K, K}, 150, 0},     // wave 3
  {{  K,  90, K,  K }, 300, 0},        // S2 back to 90 (S1 stays at 30)
  {{180, 180, 0, 180}, 100, 0},        // initial position
};
// SHAKE HAND:  initial -> (S2 90, S1 0) hold 5 s -> initial
const Step SEQ_SHAKE[] = {
  {{180, 180, 0, 180}, 300, 0},
  {{  0,  90, K,  K }, 5000, 0},
  {{180, 180, 0, 180}, 100, 0},
};
// PICK OBJECT (blind preset: there is no camera on the ESP32). Left arm: S3 swings to the front, S4 lowers the hand.
// ASSUMPTION (same as config.py): a LOWER S4 angle lowers the hand. If yours goes up, swap 140 and 90.
// Put the object right in front of the open gripper. Press HOME afterwards, and "Open L" to release it.
const Step SEQ_PICK[] = {
  {{K, K, 90, 140}, 400, -1},     // swing to the front, raise to READY, open the gripper
  {{K, K,  K,  90}, 500,  0},     // reach down slowly
  {{K, K,  K,   K}, 1600, 1},     // close the gripper on the object
  {{K, K,  K, 150}, 400,  0},     // lift (carry pose)
};
#undef K

const Step* seq = nullptr;
int seqLen = 0, seqIdx = 0;
bool seqRun = false, stepHolding = false;
unsigned long holdUntil = 0;
float seqSpeed = 3.0f;
const char* seqName = "";

void beginStep() {
  const Step& st = seq[seqIdx];
  for (int i = 0; i < NS; i++)
    if (st.a[i] >= 0) sv[i].tgt = constrain((int)st.a[i], sv[i].minA, sv[i].maxA);
  if (st.grip != 0) gripStandalone(1, st.grip > 0);
  stepHolding = false;
}

bool startSeq(const Step* s, int n, float speed, const char* name) {
  if (mode != M_STANDALONE || seqRun) return false;
  seq = s; seqLen = n; seqIdx = 0; seqSpeed = speed; seqName = name; seqRun = true;
  beginStep();
  return true;
}
#define START(arr, speed, name) startSeq(arr, sizeof(arr) / sizeof(arr[0]), speed, name)

void engineTick() {                                    // every 15 ms, standalone only
  float spd = seqRun ? seqSpeed : MANUAL_SPEED;
  bool allThere = true;
  for (int i = 0; i < NS; i++) {
    float d = sv[i].tgt - sv[i].cur;
    if (fabsf(d) > 0.01f) {
      if (fabsf(d) <= spd) sv[i].cur = sv[i].tgt; else sv[i].cur += (d > 0 ? spd : -spd);
      int w = (int)lroundf(sv[i].cur);
      if (w != sv[i].lastW) { servoAngle(sv[i].ch, w); sv[i].lastW = w; }
    }
    if (fabsf(sv[i].tgt - sv[i].cur) > 0.5f) allThere = false;
  }
  if (!seqRun) return;
  unsigned long now = millis();
  if (!stepHolding) {
    if (allThere) { stepHolding = true; holdUntil = now + seq[seqIdx].hold; }
  } else if ((long)(now - holdUntil) >= 0) {
    seqIdx++;
    if (seqIdx >= seqLen) { seqRun = false; seqName = ""; }
    else beginStep();
  }
}

// ---------------------------------------------------------------- Pi serial commands
void handleLine(String line) {
  line.trim();
  if (line.length() == 0) return;
  piSeen = true; lastPi = millis();
  linesRx++; lastRxMs = millis();
  strncpy(lastCmd, line.c_str(), sizeof(lastCmd) - 1); lastCmd[sizeof(lastCmd) - 1] = 0;
  char c = toupper(line.charAt(0));
  if (line.startsWith("PING")) { Serial.println("PONG WALLE-ARM"); return; }
  if (c == 'H') return;                                   // heartbeat, no reply
  if (mode != M_AUTO) { mode = M_AUTO; seqRun = false; } // the Pi just took over
  if (c == 'A') {
    int ch, deg;
    if (sscanf(line.c_str() + 1, "%d %d", &ch, &deg) == 2 && ch >= 0 && ch < 16) {
      deg = constrain(deg, 0, 180);
      int i = idxOfCh(ch);
      if (i >= 0) { sv[i].cur = sv[i].tgt = deg; sv[i].known = true; sv[i].lastW = deg; }
      servoAngle(ch, deg); return;
    }
    errRx++; Serial.println("ERR A"); return;
  }
  if (c == 'X') {
    int ch;
    if (sscanf(line.c_str() + 1, "%d", &ch) == 1 && ch >= 0 && ch < 16) { pca.setPWM(ch, 0, 4096); return; }
    errRx++; Serial.println("ERR X"); return;
  }
  if (c == 'G') {
    char side; int dir, duty; long ms = 0;
    int n = sscanf(line.c_str() + 1, " %c %d %d %ld", &side, &dir, &duty, &ms);
    if (n >= 3) {
      int i = (toupper(side) == 'L') ? 1 : 0;
      gripSet(i, dir, duty);
      grips[i].holdAfter = false;
      grips[i].timed = (ms > 0 && dir != 0);
      if (grips[i].timed) grips[i].stopAt = millis() + ms;
      Serial.println("OK G"); return;
    }
    errRx++; Serial.println("ERR G"); return;
  }
  if (c == '?') {
    Serial.printf("STATUS mode=%s pca=%s oled=%s lines=%lu errors=%lu\n", mode == M_AUTO ? "AUTO" : "STANDALONE",
                  pcaOK ? "OK" : "MISSING", oledOK ? oledWhere : "none", linesRx, errRx);
    return;
  }
  errRx++; Serial.println("ERR unknown");
}

void updateMode() {
  Mode m;
  if (piActive()) m = M_AUTO;
  else if (!piSeen && millis() < PI_WAIT_MS) m = M_WAIT;
  else m = M_STANDALONE;
  if (m == mode) return;
  Mode old = mode;
  mode = m;
  if (m == M_AUTO) { seqRun = false; return; }
  if (m == M_STANDALONE) {
    if (old == M_AUTO) { gripSet(0, 0, 0); gripSet(1, 0, 0); }      // Pi gone: motors off, servos hold position
    seqRun = false;
    for (int i = 0; i < NS; i++) {
      if (!sv[i].known) {                                           // never commanded: go to the initial position once
        sv[i].cur = sv[i].tgt = sv[i].home; sv[i].known = true;
        servoAngle(sv[i].ch, sv[i].home); sv[i].lastW = sv[i].home;
      } else sv[i].tgt = sv[i].cur;
    }
  }
}

// ---------------------------------------------------------------- OLED
uint8_t oledAddr = 0;

bool probe(TwoWire& bus, uint8_t addr) { bus.beginTransmission(addr); return bus.endTransmission() == 0; }

bool tryOled(Adafruit_SSD1306* d, TwoWire& bus, const char* where) {
  const uint8_t addrs[2] = {0x3C, 0x3D};                 // both are common on 0.96" modules
  for (int k = 0; k < 2; k++) {
    if (!probe(bus, addrs[k])) continue;                 // nothing answers at this address
    // periphBegin = false: the bus is already started on our pins, do NOT let the library restart it on default pins
    if (d->begin(SSD1306_SWITCHCAPVCC, addrs[k], true, false)) {
      oled = d; oledAddr = addrs[k]; oledWhere = where;
      oled->clearDisplay();
      oled->setTextColor(SSD1306_WHITE);
      oled->setTextSize(1);
      oled->setCursor(0, 0);  oled->print("WALL-E ARM UNIT");
      oled->setCursor(0, 20); oled->print("OLED OK");
      oled->setCursor(0, 32); oled->print(where);
      oled->display();
      return true;
    }
  }
  return false;
}

bool oledInit() {                                        // tries: own bus -> own bus with SDA/SCL swapped -> shared servo bus
  if (tryOled(&oledA, Wire1, "GPIO19/23")) return true;
  Wire1.end(); Wire1.begin(OLED_SCL, OLED_SDA); Wire1.setClock(400000);       // wires swapped?
  if (tryOled(&oledA, Wire1, "GPIO23/19 swapped")) return true;
  Wire1.end(); Wire1.begin(OLED_SDA, OLED_SCL); Wire1.setClock(400000);       // back to normal
  if (tryOled(&oledB, Wire, "GPIO21/22")) return true;                         // still on the servo wires?
  return false;
}

String i2cList(TwoWire& bus) {                           // full scan, only used by the web page "Diagnostics"
  String r = "";
  for (uint8_t a = 1; a < 127; a++) if (probe(bus, a)) { r += " 0x"; r += String(a, HEX); }
  return r.length() ? r : String(" none");
}

// ---------------------------------------------------------------- WiFi + web page
enum WS { W_IDLE, W_CONNECTING, W_STA, W_AP };
WS wstate = W_IDLE;
unsigned long wifiStart = 0, staLostAt = 0;
String ipText = "";
bool serverStarted = false;

void wifiLoop() {
  if (mode != M_STANDALONE) return;
  switch (wstate) {
    case W_IDLE:
      WiFi.mode(WIFI_STA);
      WiFi.setSleep(false);
      WiFi.begin(HOTSPOT_SSID, HOTSPOT_PASS);
      wifiStart = millis(); wstate = W_CONNECTING; ipText = "";
      break;
    case W_CONNECTING:
      if (WiFi.status() == WL_CONNECTED) {
        ipText = WiFi.localIP().toString(); wstate = W_STA;
      } else if (millis() - wifiStart > WIFI_TRY_MS) {              // hotspot not found: make our own WiFi
        WiFi.disconnect(true);
        WiFi.mode(WIFI_AP);
        WiFi.softAP(FALLBACK_AP_SSID, FALLBACK_AP_PASS);
        ipText = WiFi.softAPIP().toString(); wstate = W_AP;
      }
      if (wstate != W_CONNECTING) {
        if (!serverStarted) { server.begin(); serverStarted = true; }
        Serial.print("IP "); Serial.println(ipText);
      }
      break;
    case W_STA:
      if (WiFi.status() != WL_CONNECTED) {
        if (!staLostAt) staLostAt = millis();
        if (millis() - staLostAt > 10000) { staLostAt = 0; wstate = W_IDLE; }
      } else staLostAt = 0;
      break;
    case W_AP: break;
  }
}

const char PAGE[] PROGMEM = R"rawliteral(<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>WALL-E Arm</title>
<style>
body{font-family:system-ui,sans-serif;background:#12151c;color:#e8ecf3;margin:0;padding:14px;max-width:560px;margin:auto}
h1{font-size:20px;margin:4px 0 10px}h2{font-size:15px;margin:0 0 10px;color:#9fb0cc}
.card{background:#1b2030;border-radius:14px;padding:14px;margin-bottom:12px}
#mode{padding:8px 12px;border-radius:10px;font-weight:600;margin-bottom:12px;background:#27402e}
#mode.lock{background:#5a3a1c}
button{font-size:16px;padding:14px 10px;border:0;border-radius:12px;background:#3b6df0;color:#fff;margin:4px;min-width:96px}
button:active{background:#2b52bb}button.stop{background:#c0392b}button.g{background:#41506b}
.row{margin-bottom:12px}.row label{display:flex;justify-content:space-between;font-size:14px;margin-bottom:4px}
input[type=range]{width:100%;height:34px}
</style></head><body>
<h1>WALL-E Arm Control</h1><div id="mode">connecting...</div>
<div class="card"><h2>One-click actions</h2>
<button onclick="act('hello')">&#128075; Hi</button>
<button onclick="act('shake')">&#129309; Shake hand</button>
<button onclick="act('pick')">&#129470; Pick object</button><br>
<button class="g" onclick="act('home')">Home position</button>
<button class="stop" onclick="act('stop')">Stop</button></div>
<div class="card"><h2>Servos (drag to move)</h2><div id="sl"></div></div>
<div class="card"><h2>Diagnostics</h2><button class="g" onclick="diag()">Run diagnostics</button><pre id="dg" style="white-space:pre-wrap;font-size:13px"></pre></div>
<div class="card"><h2>Grippers</h2>
<button class="g" onclick="grip('L',1)">Close L</button><button class="g" onclick="grip('L',0)">Open L</button>
<button class="g" onclick="grip('R',1)">Close R</button><button class="g" onclick="grip('R',0)">Open R</button></div>
<script>
const N=["S1 right base","S2 right shoulder","S3 left base","S4 left shoulder"];
const LO=[0,0,0,0],HI=[180,180,180,180];
let drag=-1;
const sl=document.getElementById('sl');
N.forEach((n,i)=>{sl.insertAdjacentHTML('beforeend',
 '<div class="row"><label><span>'+n+'</span><b id="v'+i+'">-</b></label><input type="range" id="s'+i+'" min="'+LO[i]+'" max="'+HI[i]+'" value="'+LO[i]+'"></div>');
 const e=document.getElementById('s'+i);
 e.addEventListener('pointerdown',()=>drag=i);
 e.addEventListener('pointerup',()=>{send(i,e.value,true);setTimeout(()=>drag=-1,400)});
 e.addEventListener('input',()=>{document.getElementById('v'+i).textContent=e.value;send(i,e.value,false)});});
let busyT=0;
function send(i,d,force){const t=Date.now();if(!force&&t-busyT<60)return;busyT=t;fetch('/set?i='+i+'&d='+d).catch(()=>{});}
function act(n){fetch('/act?n='+n).catch(()=>{});}
function grip(s,c){fetch('/grip?s='+s+'&c='+c).catch(()=>{});}
async function diag(){const d=document.getElementById('dg');d.textContent='scanning...';try{d.textContent=await (await fetch('/diag')).text();}catch(e){d.textContent='no answer';}}
async function poll(){try{const r=await (await fetch('/state')).json();
 const m=document.getElementById('mode');
 if(r.mode==='standalone'){m.className='';m.textContent=r.busy?('Running: '+r.busy):'Standalone mode - ready';}
 else{m.className='lock';m.textContent='Raspberry Pi is in control - web control locked';}
 r.a.forEach((v,i)=>{if(drag!==i){document.getElementById('s'+i).value=v;document.getElementById('v'+i).textContent=v;}});
}catch(e){document.getElementById('mode').textContent='no connection';}
setTimeout(poll,700);}
poll();
</script></body></html>)rawliteral";

String stateJson() {
  String s = "{\"mode\":\"";
  s += (mode == M_AUTO) ? "auto" : (mode == M_WAIT ? "wait" : "standalone");
  s += "\",\"busy\":\"";
  if (seqRun) s += seqName;
  s += "\",\"a\":[";
  for (int i = 0; i < NS; i++) { if (i) s += ','; s += (int)lroundf(sv[i].cur); }
  s += "]}";
  return s;
}

bool allowed() {
  if (mode != M_STANDALONE) { server.send(423, "text/plain", "Raspberry Pi is in control"); return false; }
  return true;
}

void setupWeb() {
  server.on("/", []() { server.send(200, "text/html", PAGE); });
  server.on("/state", []() { server.send(200, "application/json", stateJson()); });
  server.on("/diag", []() {
    String r = "Mode: ";
    r += (mode == M_AUTO) ? "AUTO (Raspberry Pi connected)" : (mode == M_WAIT ? "waiting for the Pi" : "STANDALONE");
    r += "\nPCA9685 servo board (0x40): "; r += pcaOK ? "found" : "NOT FOUND - servos cannot move";
    r += "\nOLED: "; r += oledOK ? (String("found at 0x") + String(oledAddr, HEX) + " on " + oledWhere) : "NOT FOUND";
    r += "\nI2C devices, servo bus (GPIO21/22):"; r += i2cList(Wire);
    r += "\nI2C devices, OLED bus (GPIO19/23):"; r += i2cList(Wire1);
    r += "\nPi link: "; r += (unsigned long)linesRx; r += " lines received, "; r += (unsigned long)errRx; r += " errors";
    if (linesRx) { r += ", last '"; r += lastCmd; r += "' "; r += (unsigned long)((millis() - lastRxMs) / 1000); r += " s ago"; }
    else r += " (nothing has ever arrived over USB)";
    r += "\nFree memory: "; r += (unsigned long)ESP.getFreeHeap(); r += " bytes\n";
    server.send(200, "text/plain", r);
  });
  server.on("/set", []() {
    if (!allowed()) return;
    if (seqRun) { server.send(409, "text/plain", "busy"); return; }
    int i = server.arg("i").toInt(), d = server.arg("d").toInt();
    if (i < 0 || i >= NS) { server.send(400, "text/plain", "bad servo"); return; }
    sv[i].tgt = constrain(d, sv[i].minA, sv[i].maxA);
    server.send(200, "text/plain", "ok");
  });
  server.on("/act", []() {
    if (!allowed()) return;
    String n = server.arg("n");
    if (n == "stop") {
      seqRun = false; seqName = "";
      for (int i = 0; i < NS; i++) sv[i].tgt = sv[i].cur;
      server.send(200, "text/plain", "stopped"); return;
    }
    bool ok = false;
    if (seqRun) { server.send(409, "text/plain", "busy"); return; }
    if (n == "hello") ok = START(SEQ_HELLO, 4.0f, "Hi");
    else if (n == "shake") ok = START(SEQ_SHAKE, 3.0f, "Shake hand");
    else if (n == "pick") ok = START(SEQ_PICK, 1.0f, "Pick object");
    else if (n == "home") ok = START(SEQ_HOME, 2.5f, "Home");
    server.send(ok ? 200 : 400, "text/plain", ok ? "ok" : "bad action");
  });
  server.on("/grip", []() {
    if (!allowed()) return;
    String s = server.arg("s");
    int i = (s == "L") ? 1 : 0;
    gripStandalone(i, server.arg("c") == "1");
    server.send(200, "text/plain", "ok");
  });
}

// ---------------------------------------------------------------- OLED display
void drawOled() {
  static unsigned long last = 0;
  static String lastSig;
  if (!oledOK || millis() - last < 250) return;
  last = millis();
  String sig = String((int)pcaOK) + String((int)mode) + "|" + String((int)wstate) + "|" + ipText + "|" + (seqRun ? seqName : "");
  if (sig == lastSig) return;                                // redraw only when something changed (the I2C transfer is slow)
  lastSig = sig;
  oled->clearDisplay();
  oled->setTextColor(SSD1306_WHITE);
  oled->setTextSize(1);
  oled->setCursor(0, 0);  oled->print("WALL-E ARM UNIT");
  oled->drawLine(0, 10, 127, 10, SSD1306_WHITE);
  oled->setCursor(0, 14);
  if (mode == M_AUTO) {
    oled->print("MODE: AUTO");
    oled->setCursor(0, 26); oled->print("Raspberry Pi connected");
    oled->setCursor(0, 38); oled->print("Web control locked");
  } else if (mode == M_WAIT) {
    oled->print("Looking for the Pi...");
  } else {
    oled->print("MODE: STANDALONE");
    oled->setCursor(0, 26);
    if (wstate == W_CONNECTING || wstate == W_IDLE) { oled->print("Joining hotspot..."); }
    else if (wstate == W_STA) { oled->print("WiFi: "); oled->print(HOTSPOT_SSID); }
    else { oled->print("Own WiFi: "); oled->print(FALLBACK_AP_SSID); }
    if (ipText.length()) {
      oled->setCursor(0, 38); oled->print("Open in browser:");
      oled->setCursor(0, 48); oled->print("http://"); oled->print(ipText);
    }
  }
  if (!pcaOK) {
    oled->fillRect(0, 56, 128, 8, SSD1306_WHITE);
    oled->setTextColor(SSD1306_BLACK); oled->setCursor(2, 56); oled->print("SERVO BOARD MISSING!");
  } else if (mode == M_STANDALONE && seqRun) {
    oled->fillRect(0, 56, 128, 8, SSD1306_WHITE);
    oled->setTextColor(SSD1306_BLACK); oled->setCursor(2, 56); oled->print(seqName);
  }
  oled->display();
}

// ---------------------------------------------------------------- setup / loop
void setup() {
  Serial.begin(115200);
  Serial.println("READY WALLE-ARM");                        // first thing: the Pi must find us fast, whatever happens below
  for (int i = 0; i < 2; i++) {
    pinMode(grips[i].in1, OUTPUT); pinMode(grips[i].in2, OUTPUT);
    PWM_ATTACH(grips[i].en, i);
    gripSet(i, 0, 0);
  }
  Wire.begin(SDA_PIN, SCL_PIN);                             // bus 1: servo board
  Wire.setClock(100000);
  Wire.setTimeOut(20);                                      // a missing device must never block the loop for long
  Wire1.begin(OLED_SDA, OLED_SCL);                          // bus 2: OLED
  Wire1.setClock(400000);
  Wire1.setTimeOut(20);
  pcaOK = probe(Wire, 0x40);                                // is the servo board answering?
  pca.begin();
  pca.setOscillatorFrequency(27000000);
  pca.setPWMFreq(50);
  delay(10);
  oledOK = oledInit();                                      // OLED is optional: the rest works without it
  Serial.println(pcaOK ? "PCA9685 found" : "PCA9685 NOT FOUND - servos cannot move (check SDA21/SCL22/3V3/GND)");
  Serial.print("OLED: "); Serial.println(oledOK ? oledWhere : "NOT FOUND");
  setupWeb();
  // Servos are NOT moved at start-up: they stay limp until the Pi (or a standalone command) sends the first angle.
}

void loop() {
  static String buf;
  static unsigned long lastTick = 0;
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') { handleLine(buf); buf = ""; }
    else if (buf.length() < 48) buf += ch;
  }
  updateMode();
  unsigned long now = millis();
  static unsigned long lastOledTry = 0;
  static int oledTries = 0;
  if (!oledOK && mode != M_AUTO && oledTries < 6 && now - lastOledTry > 10000) {           // wiring may be fixed live
    lastOledTry = now; oledTries++; oledOK = oledInit();
  }
  for (int i = 0; i < 2; i++) {                              // timed gripper moves
    if (grips[i].timed && (long)(now - grips[i].stopAt) >= 0) {
      if (grips[i].holdAfter) { gripSet(i, grips[i].holdDir, GRIP_HOLD_DUTY); grips[i].timed = false; }
      else gripSet(i, 0, 0);
    }
  }
  if (serverStarted) server.handleClient();                  // page + diagnostics work in every mode (controls are locked in AUTO)
  if (mode == M_STANDALONE) {
    wifiLoop();
    if (now - lastTick >= 15) { lastTick = now; engineTick(); }
  }
  drawOled();
}
