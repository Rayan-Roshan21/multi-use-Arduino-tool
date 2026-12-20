"""
Puts text on the LCD, beeps, then reports button and joystick events
for 20 seconds.

Needs bridge_v4.ino on the Arduino (bridge_v3.ino also works, but it has
no joystick). Do not use blink_test.ino or lcd_hello.ino.

Run:  python lcd_test.py
"""

import sys
import time

import serial
from serial.tools import list_ports

LABELS = {
    "PRESS": "Press (button tap or stick click)",
    "HOLD": "Hold (button held down)",
    "LEFT": "Joystick left",
    "RIGHT": "Joystick right",
    "UP": "Joystick up",
    "DOWN": "Joystick down",
}


def find_port():
    if len(sys.argv) > 1:
        return sys.argv[1]
    for port in list_ports.comports():
        if "usbmodem" in port.device or "usbserial" in port.device:
            return port.device
    return None


port = find_port()
if not port:
    print("No Arduino found. Check the cable and hub, then try again.")
    sys.exit(1)

try:
    arduino = serial.Serial(port, 115200, timeout=0.2)
except serial.SerialException as error:
    print("Could not open the port:", error)
    print("Close the Arduino IDE Serial Monitor and try again.")
    sys.exit(1)

print("Connected to", port)
time.sleep(2.2)  # opening the port restarts the Arduino
arduino.reset_input_buffer()

arduino.write(b"Hello, hub!\nLCD works :)\n")
print("Sent text. Look at the screen.")
time.sleep(3)

arduino.write(b"Move the stick,\npress button...\n")
time.sleep(0.3)
arduino.write(b"BEEP\n")
print("Sent a second message and a beep.")
print("Now try everything: push the stick in all four directions,")
print("click it, tap the button, and hold the button.")
print("Waiting 20 seconds (Control+C to stop)...")

seen = set()
end = time.time() + 20
try:
    while time.time() < end:
        line = arduino.readline().decode(errors="ignore").strip()
        if line:
            seen.add(line)
            print("Got:", LABELS.get(line, line))
except KeyboardInterrupt:
    pass

arduino.write(b"Test finished\nAll good!\n")
arduino.close()

missing = [name for name in ("LEFT", "RIGHT", "PRESS", "HOLD") if name not in seen]
if missing:
    print("Never saw:", ", ".join(missing))
    if "LEFT" in missing or "RIGHT" in missing:
        print("  - No stick events? Check the VRx wire (A0) and the +5V and GND wires.")
        print("  - Only works on bridge_v4.ino. Check the screen said 'Unified HUD v4'.")
else:
    print("Everything works.")
print("Done.")