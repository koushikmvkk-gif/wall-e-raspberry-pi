/*
 * WALL-E  |  ESP32 #2  WHEEL MOTION UNIT  (v3: floor / cliff sensors REMOVED)
 * Only the two BTS7960 drivers remain. Obstacle avoidance is done by the 4 ultrasonic sensors on the Raspberry Pi.
 * Serial 115200, commands (one per line):
 *   M <left> <right>   speeds -255..255
 *   S                  stop
 *   ?                  status
 * Works with ESP32 Arduino core 2.x and 3.x.
 * If left/right still turn the wrong way after flashing, leave WHEEL_SWAP_SIDES in config.py as it is.
 */
#include <Arduino.h>

const int L_RPWM = 25, L_LPWM = 26, L_EN = 27;
const int R_RPWM = 32, R_LPWM = 33, R_EN = 14;

const int PWM_FREQ = 20000, PWM_RES = 8;
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  #define PWM_ATTACH(pin, ch) ledcAttach(pin, PWM_FREQ, PWM_RES)
  #define PWM_WRITE(pin, ch, duty) ledcWrite(pin, duty)
#else
  #define PWM_ATTACH(pin, ch) do { ledcSetup(ch, PWM_FREQ, PWM_RES); ledcAttachPin(pin, ch); } while (0)
  #define PWM_WRITE(pin, ch, duty) ledcWrite(ch, duty)
#endif

int leftSpeed = 0, rightSpeed = 0;

void setSide(int rpwm, int lpwm, int chR, int chL, int speed) {
  speed = constrain(speed, -255, 255);
  if (speed >= 0) { PWM_WRITE(rpwm, chR, speed); PWM_WRITE(lpwm, chL, 0); }
  else            { PWM_WRITE(rpwm, chR, 0);     PWM_WRITE(lpwm, chL, -speed); }
}
void applyMotors() { setSide(L_RPWM, L_LPWM, 0, 1, leftSpeed); setSide(R_RPWM, R_LPWM, 2, 3, rightSpeed); }
void stopMotors()  { leftSpeed = rightSpeed = 0; applyMotors(); }

void handleLine(String line) {
  line.trim();
  if (line.length() == 0) return;
  char c = line.charAt(0);
  if (c == 'M' || c == 'm') {
    int l = 0, r = 0;
    if (sscanf(line.c_str() + 1, "%d %d", &l, &r) == 2) {
      leftSpeed = constrain(l, -255, 255); rightSpeed = constrain(r, -255, 255);
      applyMotors();
    }
  } else if (c == 'S' || c == 's') {
    stopMotors();
  } else if (c == '?') {
    Serial.printf("STATUS L=%d R=%d\n", leftSpeed, rightSpeed);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(L_EN, OUTPUT); pinMode(R_EN, OUTPUT);
  digitalWrite(L_EN, HIGH); digitalWrite(R_EN, HIGH);
  PWM_ATTACH(L_RPWM, 0); PWM_ATTACH(L_LPWM, 1);
  PWM_ATTACH(R_RPWM, 2); PWM_ATTACH(R_LPWM, 3);
  stopMotors();
  Serial.println("READY");
}

void loop() {
  static String buf;
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') { handleLine(buf); buf = ""; }
    else if (buf.length() < 40) buf += ch;
  }
}
