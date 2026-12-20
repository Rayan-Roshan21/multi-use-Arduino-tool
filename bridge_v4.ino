// bridge_v4: bridge_v3 plus an analog joystick.
//
// Joystick left/right  -> sends "LEFT" / "RIGHT"  (hub.py changes mode)
// Joystick up/down     -> sends "UP" / "DOWN"     (not used yet)
// Joystick click       -> sends "PRESS"           (same as tapping the button)

#include <LiquidCrystal.h>

LiquidCrystal lcd(12, 11, 5, 4, 3, 2);

const int BTN_PIN = 7;
const int BUZZER_PIN = 8;
const int JOY_X_PIN = A0;
const int JOY_Y_PIN = A1;
const int JOY_SW_PIN = 6;

// If left and right feel backwards, change false to true.
const bool FLIP_X = false;
const bool FLIP_Y = false;

// The stick reads 0 to 1023 and rests near 512.
const int JOY_LOW = 300;           // below this counts as a push
const int JOY_HIGH = 723;          // above this counts as a push
const int JOY_CENTER_LOW = 400;    // must come back inside this range...
const int JOY_CENTER_HIGH = 624;   // ...before the next push counts

bool isPressed = false;
bool holdFired = false;
unsigned long pressStartTime = 0;
const unsigned long HOLD_MS = 650;

bool joyArmedX = true;
bool joyArmedY = true;
bool joyClickDown = false;
unsigned long joyClickChanged = 0;

void sendMove(const char* name) {
  Serial.println(name);
  tone(BUZZER_PIN, 1000, 20);
}

void checkJoystick() {
  int x = analogRead(JOY_X_PIN);
  int y = analogRead(JOY_Y_PIN);
  if (FLIP_X) x = 1023 - x;
  if (FLIP_Y) y = 1023 - y;

  if (joyArmedX) {
    if (x < JOY_LOW) {
      sendMove("LEFT");
      joyArmedX = false;
    } else if (x > JOY_HIGH) {
      sendMove("RIGHT");
      joyArmedX = false;
    }
  } else if (x > JOY_CENTER_LOW && x < JOY_CENTER_HIGH) {
    joyArmedX = true;
  }

  if (joyArmedY) {
    if (y < JOY_LOW) {
      sendMove("UP");
      joyArmedY = false;
    } else if (y > JOY_HIGH) {
      sendMove("DOWN");
      joyArmedY = false;
    }
  } else if (y > JOY_CENTER_LOW && y < JOY_CENTER_HIGH) {
    joyArmedY = true;
  }

  bool down = (digitalRead(JOY_SW_PIN) == LOW);
  if (down != joyClickDown && millis() - joyClickChanged > 30) {
    joyClickChanged = millis();
    joyClickDown = down;
    if (down) {
      Serial.println("PRESS");
      tone(BUZZER_PIN, 1200, 35);
    }
  }
}

void setup() {
  Serial.begin(115200);
  Serial.setTimeout(50);
  pinMode(BTN_PIN, INPUT_PULLUP);
  pinMode(JOY_SW_PIN, INPUT_PULLUP);
  pinMode(BUZZER_PIN, OUTPUT);

  lcd.begin(16, 2);
  lcd.print("Unified HUD v4");
  lcd.setCursor(0, 1);
  lcd.print("Waiting for Py..");
}

void loop() {
  checkJoystick();

  int raw = digitalRead(BTN_PIN);

  if (raw == LOW && !isPressed) {
    delay(25);
    if (digitalRead(BTN_PIN) == LOW) {
      isPressed = true;
      holdFired = false;
      pressStartTime = millis();
    }
  }

  if (isPressed && raw == LOW && !holdFired) {
    if (millis() - pressStartTime >= HOLD_MS) {
      holdFired = true;
      Serial.println("HOLD");
      tone(BUZZER_PIN, 900, 60);
      delay(70);
      tone(BUZZER_PIN, 1400, 90);
    }
  }

  if (isPressed && raw == HIGH) {
    if (!holdFired) {
      Serial.println("PRESS");
      tone(BUZZER_PIN, 1200, 35);
    }
    isPressed = false;
  }

  if (Serial.available()) {
    String line1 = Serial.readStringUntil('\n');
    line1.trim();

    if (line1 == "BEEP") {
      tone(BUZZER_PIN, 1000, 150);
      delay(180);
      tone(BUZZER_PIN, 1500, 250);
      return;
    }

    String line2 = Serial.readStringUntil('\n');
    line2.trim();

    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print(line1.substring(0, 16));
    lcd.setCursor(0, 1);
    lcd.print(line2.substring(0, 16));
  }
}
