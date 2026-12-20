# multi-use-Arduino-tool

Turns an Elegoo UNO R3, a 16x2 LCD, a button, a buzzer and a joystick into a five-mode desk gadget.

It has two halves:

- **The Arduino** (`bridge_v4.ino`) only shows text on the LCD and reports button and joystick events. It has no idea what a "mode" is.
- **Your Mac** (`hub.py`) does all the thinking: weather, stocks, music, timers. It sends two lines of text to the Arduino whenever the screen should change.

They talk over the USB cable as plain text lines at 115200 baud.

## Modes

| # | Mode | Shows | Tap the button |
|---|------|-------|----------------|
| 1 | Clock | Time, date, weather (Open-Meteo, no key) | Switch weather / seconds |
| 2 | Focus | 25 min work, 5 min break timer; beeps when done | Start / pause |
| 3 | Mac | CPU, memory, battery, free disk | Switch page |
| 4 | Music | Current track from Spotify or Apple Music | Play / pause |
| 5 | Stocks | Your watchlist, shuffled | Next stock |

## Controls

- **Hold the button** or **joystick right**: next mode
- **Joystick left**: previous mode
- **Tap the button** or **click the joystick**: the mode's action (see table)
- **Joystick up / down**: back / forward through stocks (Stocks mode only)

## Hardware

### Parts

- Elegoo UNO R3 board and USB cable (the Elegoo Super Starter Kit has everything below)
- Breadboard and jumper wires
- LCD1602 display (16x2, HD44780 type, 16 pins)
- 10k potentiometer (LCD contrast)
- 220 ohm resistor (LCD backlight)
- Push button
- Buzzer (a passive one gives different tones; an active one works but always plays one pitch)
- Analog joystick module (5 pins: GND, +5V, VRx, VRy, SW)

### Wiring

Unplug the USB cable before wiring, and plug it back in when you are done.

First, run the breadboard's power rails from the Uno: **5V** to the red (+) rail and **GND** to the blue (-) rail.

**LCD1602** (pin numbers are printed along the edge of the LCD, 1 to 16):

| LCD pin | Name | Connect to |
|---------|------|------------|
| 1 | VSS | GND |
| 2 | VDD | 5V |
| 3 | V0 (contrast) | Middle pin of the potentiometer |
| 4 | RS | Uno pin 12 |
| 5 | RW | GND |
| 6 | E | Uno pin 11 |
| 7 to 10 | D0 to D3 | Not connected |
| 11 | D4 | Uno pin 5 |
| 12 | D5 | Uno pin 4 |
| 13 | D6 | Uno pin 3 |
| 14 | D7 | Uno pin 2 |
| 15 | A (backlight +) | 5V, through the 220 ohm resistor |
| 16 | K (backlight -) | GND |

The potentiometer's two outer pins go to 5V and GND. Turn it until the text is readable (see Troubleshooting).

**Everything else:**

| Part | Pin | Connect to |
|------|-----|------------|
| Button | One leg | Uno pin 7 |
| Button | Other leg | GND |
| Buzzer | + (long leg, or marked side) | Uno pin 8 |
| Buzzer | - | GND |
| Joystick | GND | GND |
| Joystick | +5V | 5V |
| Joystick | VRx | Uno A0 |
| Joystick | VRy | Uno A1 |
| Joystick | SW | Uno pin 6 |

The button and joystick click need no resistors. The sketch turns on the Uno's internal pull-ups, so each one just connects its pin to GND when pressed.

## Setup

### 1. Upload the Arduino sketch

1. Install the [Arduino IDE](https://www.arduino.cc/en/software). The `LiquidCrystal` library used by the sketch comes with it.
2. Plug the Elegoo UNO R3 into your Mac.
3. Open `bridge_v4.ino`.
4. **Tools > Board > Arduino AVR Boards > Arduino Uno.** The Elegoo UNO R3 is a clone of the Uno, so there is no separate Elegoo board to pick.
5. **Tools > Port**: choose the entry that looks like `/dev/cu.usbserial-...` (Elegoo boards use a CH340 USB chip) or `/dev/cu.usbmodem...`.
6. Click **Upload.** When it finishes, the LCD shows "Unified HUD v4" and "Waiting for Py..".

If no port shows up, your Mac probably needs the CH340 driver. Recent macOS versions often include it. If yours does not, install the driver from Elegoo's download page for your kit, or from WCH (the chip maker), then replug the board.

Close the Arduino IDE's Serial Monitor when you are done. It holds the port open and blocks `hub.py`.

### 2. Install the Python libraries

Needs Python 3 on macOS:

```
pip install psutil pyserial
```

### 3. Add a stock API key (optional)

Only needed for US tickers. Canadian tickers (ending in `.TO`) use Yahoo Finance and need no key.

1. Get a free key at [finnhub.io](https://finnhub.io).
2. Copy `.env.example` to `.env` and fill it in:

   ```
   FINNHUB_KEY=your_key_here
   ```

`.env` is git-ignored. Never paste the key into `hub.py`.

### 4. Run it

```
python hub.py
```

It finds the Arduino on its own. To name the port yourself: `python hub.py /dev/cu.usbserial-XXXX`. Press Control+C to stop. If you unplug the Arduino, it keeps trying to reconnect.

On the first run, macOS may ask whether Terminal can control Spotify or Music. Say yes, or the Music mode will not work.

## Make it yours

Edit the settings at the top of `hub.py`: `CITY`, `LATITUDE`, `LONGITUDE`, `WORK_MINUTES`, `BREAK_MINUTES`, `WATCHLIST` and `ROTATE_SECONDS`.

If joystick left/right feel backwards, set `FLIP_X` (or `FLIP_Y`) to `true` at the top of `bridge_v4.ino` and upload again.

## Testing the hardware

`lcd_test.py` prints text, beeps, then reports every button and joystick event for 20 seconds. Run it before the full hub to check your wiring:

```
python lcd_test.py
```

## Troubleshooting

| Problem | Try |
|---------|-----|
| LCD lit but blank, or shows solid boxes | Turn the contrast potentiometer slowly. Then check LCD pins 3, 5 and 6 |
| LCD is dark | Check the backlight wires (pins 15 and 16) and the 5V and GND rails |
| Garbled characters | Check the data wires on LCD pins 11 to 14 (Uno pins 5, 4, 3, 2) |
| Upload fails or no port in the IDE | Try another USB cable (some are charge-only), then see the CH340 driver note above |
| `hub.py` says "Can't find the Arduino" | Check the cable. Close the IDE's Serial Monitor |
| Joystick does nothing | Check the VRx wire (A0) and the +5V and GND wires. `lcd_test.py` shows what the Arduino sends |
| Left and right are swapped | Set `FLIP_X` to `true` in the sketch |
| Stocks show "Need API key" or "Bad API key" | Check `.env` (see step 3) |

## Files

- `hub.py`: the desk hub (runs on your Mac)
- `bridge_v4.ino`: Arduino sketch (LCD, button, joystick, buzzer)
- `lcd_test.py`: wiring check
- `.env.example`: template for your API key

## Serial protocol

Plain text lines at 115200 baud.

- Mac to Arduino: two lines (top, bottom) show on the LCD. The single line `BEEP` plays a sound.
- Arduino to Mac: `PRESS`, `HOLD`, `LEFT`, `RIGHT`, `UP`, `DOWN`.

## Notes

- The Music and Mac modes use macOS tools (`osascript`, `pgrep`), so `hub.py` is Mac-only.
- Stock data may be delayed and is for display only, not for trading decisions.
