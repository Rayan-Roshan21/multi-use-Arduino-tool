"""
Desk hub: turns your Arduino + LCD into a 5-mode desk gadget.

  HOLD the button = next mode          Joystick right = next mode
  TAP the button  = do the thing       Joystick left  = previous mode
                                       Joystick click = same as a tap
                                       Joystick up/down = back / forward in Stocks

  1. Clock    time, date, weather        tap: switch weather / seconds
  2. Focus    25 min work, 5 min break   tap: start / pause
  3. Mac      CPU, memory, battery       tap: switch page
  4. Music    Spotify or Apple Music     tap: play / pause
  5. Stocks   your watchlist on shuffle  tap: next stock

Run:   python hub.py
Stop:  Control + C
"""

import json
import os
import random
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

import psutil
import serial
from serial.tools import list_ports

# ---------- Change these to make it yours ----------
CITY = "Toronto"
LATITUDE = 43.65
LONGITUDE = -79.38
WORK_MINUTES = 25
BREAK_MINUTES = 5

# Stocks mode.
# US tickers (like ANT) come from finnhub.io. Its free plan is US-only, so
# get a free key there and put this line in a file named .env next to hub.py:
#     FINNHUB_KEY=your_key_here
# Never paste the key into this file. .env is git-ignored; this file is not.
# Canadian tickers end in .TO and come from Yahoo Finance (no key needed).
WATCHLIST = ["ANT", "QQC.TO", "VDY.TO", "VEQT.TO",
             "VFV.TO", "XCHP.TO", "XIU.TO", "ZGLD.TO"]
ROTATE_SECONDS = 5      # how long each stock stays on screen
# ---------------------------------------------------

WIDTH = 16  # the LCD is 16 characters wide


# ---------- Small helpers ----------

def load_env_file():
    """Copy NAME=value lines from .env into the environment (no extra library needed)."""
    path = Path(__file__).with_name(".env")
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        name, sep, value = line.partition("=")
        if sep and not name.lstrip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


load_env_file()
FINNHUB_KEY = os.environ.get("FINNHUB_KEY", "")


def fetch_json(url, headers=None):
    """GET a URL and return its JSON as a dict ({} if anything went wrong).

    Uses urllib instead of curl so secrets in headers never show up in
    the process list (`ps`). A failed request returns {"http_error": code}.
    """
    try:
        request = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(request, timeout=8) as reply:
            data = json.load(reply)
        return data if isinstance(data, dict) else {}
    except urllib.error.HTTPError as error:
        return {"http_error": error.code}
    except (OSError, ValueError):
        return {}


def run(command, timeout=5):
    """Run a Mac command and return what it printed ("" if it failed)."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def lcd_safe(text):
    """The LCD only knows plain characters, so turn things like e-acute into e."""
    for fancy, plain in (("\u2019", "'"), ("\u2018", "'"), ("\u2013", "-"), ("\u2014", "-")):
        text = text.replace(fancy, plain)
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def scroll(text):
    """Slide long text across the screen."""
    if len(text) <= WIDTH:
        return text
    loop = text + " * "
    start = int(time.time() / 0.5) % len(loop)
    doubled = loop * 3
    if doubled[start] == " ":  # the Arduino trims leading spaces, so skip them
        start += 1
    return doubled[start:start + WIDTH]


# ---------- The five modes ----------
# Each mode has:
#   screen() -> (top line, bottom line)
#   tap()    -> what happens when you tap the button
#   update() -> slow work (internet etc.), runs in the background

class Clock:
    name = "Clock"
    hint = "Tap: seconds"
    every = 600  # seconds between update() calls

    def __init__(self):
        self.weather = "Weather..."
        self.show_seconds = False

    def update(self):
        url = ("https://api.open-meteo.com/v1/forecast"
               f"?latitude={LATITUDE}&longitude={LONGITUDE}&current=temperature_2m,weather_code")
        try:
            now = fetch_json(url)["current"]
            self.weather = f"{CITY[:7]} {round(now['temperature_2m'])} {self.sky(now['weather_code'])}"
        except (KeyError, TypeError):
            self.weather = "No weather data"

    @staticmethod
    def sky(code):
        if code == 0: return "Sun" if 6 <= time.localtime().tm_hour < 18 else "Clr"
        if code <= 3: return "Cld"
        if code <= 48: return "Fog"
        if code <= 67 or 80 <= code <= 82: return "Rain"
        if code <= 86: return "Snow"
        return "Storm"

    def tap(self):
        self.show_seconds = not self.show_seconds

    def screen(self):
        if self.show_seconds:
            return time.strftime("%I:%M:%S %p"), time.strftime("%A %b %d")
        return time.strftime("%a %b %d %H:%M"), self.weather


class Focus:
    name = "Focus timer"
    hint = "Tap: start/pause"
    every = None

    def __init__(self):
        self.working = True
        self.running = False
        self.left = WORK_MINUTES * 60
        self.ends_at = 0
        self.done_today = 0

    def tap(self):
        if self.running:
            self.left = self.ends_at - time.monotonic()
        else:
            self.ends_at = time.monotonic() + self.left
        self.running = not self.running

    def finished(self):
        """True once, at the moment the timer hits zero."""
        if not self.running or time.monotonic() < self.ends_at:
            return False
        self.running = False
        if self.working:
            self.done_today += 1
        self.working = not self.working
        self.left = (WORK_MINUTES if self.working else BREAK_MINUTES) * 60
        return True

    def screen(self):
        left = self.ends_at - time.monotonic() if self.running else self.left
        left = max(0, int(left + 0.999))
        label = "FOCUS" if self.working else "BREAK"
        total = (WORK_MINUTES if self.working else BREAK_MINUTES) * 60
        top = f"{label} {left // 60:02d}:{left % 60:02d}"
        if not self.running:
            return top, f"Tap to go  #{self.done_today}"
        filled = int((1 - left / total) * 14)
        return top, "[" + "=" * filled + "." * (14 - filled) + "]"


class Mac:
    name = "Mac stats"
    hint = "Tap: next page"
    every = 2

    def __init__(self):
        self.page = 0
        self.cpu = self.memory = self.disk = 0
        self.battery = "Battery ?"

    def update(self):
        self.cpu = round(psutil.cpu_percent(interval=0.5))
        self.memory = round(psutil.virtual_memory().percent)
        self.disk = round(psutil.disk_usage("/").free / 1e9)
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        if battery:
            self.battery = f"Battery {round(battery.percent)}%" + (" chg" if battery.power_plugged else "")

    def tap(self):
        self.page = 1 - self.page

    @staticmethod
    def bar(percent):
        filled = round(percent / 100 * 7)
        return "#" * filled + "." * (7 - filled)

    def screen(self):
        if self.page == 0:
            return (f"CPU {self.cpu:3d}% {self.bar(self.cpu)}",
                    f"MEM {self.memory:3d}% {self.bar(self.memory)}")
        return self.battery, f"Free {self.disk} GB"


class Music:
    name = "Music"
    hint = "Tap: play/pause"
    every = 2

    def __init__(self):
        self.app = None
        self.title = self.artist = ""
        self.state = ""

    def update(self):
        app, title, artist, state = None, "", "", ""
        for candidate in ("Spotify", "Music"):
            if not run(["pgrep", "-x", candidate]):
                continue  # app isn't open, and asking would open it
            answer = run(["osascript", "-e",
                          f'tell application "{candidate}" to return (name of current track)'
                          ' & linefeed & (artist of current track) & linefeed & (player state as text)'],
                         timeout=30)
            parts = answer.split("\n")
            if len(parts) == 3 and (app is None or parts[2] == "playing"):
                app, state = candidate, parts[2]
                title, artist = (" ".join(lcd_safe(p).split()) for p in parts[:2])
            if state == "playing":
                break
        self.app, self.title, self.artist, self.state = app, title, artist, state

    def tap(self):
        if self.app:
            subprocess.Popen(["osascript", "-e", f'tell application "{self.app}" to playpause'])
            self.state = "paused" if self.state == "playing" else "playing"

    def screen(self):
        if not self.app:
            return "No music playing", "Open Spotify"
        if self.state != "playing":
            return scroll(self.title or "Unknown"), "Paused"
        return scroll(self.title or "Unknown"), self.artist[:WIDTH]


class Stocks:
    name = "Stocks"
    hint = "Tap: next stock"
    every = 60  # seconds between price refreshes

    FINNHUB = "https://finnhub.io/api/v1"
    YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
    SESSIONS = {"regular-market": "", "pre-market": "PRE", "post-market": "AFTER"}

    def __init__(self):
        self.quotes = {}      # symbol -> (price, change, percent, tag)
        self.failed = set()
        self.queue = []       # upcoming stocks, already shuffled
        self.history = []     # stocks shown so far, so you can go back
        self.pos = -1
        self.next_at = 0
        self.us_tag = None    # US market state: "" = open, else PRE / AFTER / CLOSED
        self.bad_key = False

    @staticmethod
    def canadian(symbol):
        return symbol.upper().endswith(".TO")

    @staticmethod
    def finnhub(path):
        return fetch_json(Stocks.FINNHUB + path, {"X-Finnhub-Token": FINNHUB_KEY})

    def update_us(self, symbols):
        if not FINNHUB_KEY:
            return
        status = self.finnhub("/stock/market-status?exchange=US")
        if "isOpen" in status:
            session = str(status.get("session") or "")
            if status["isOpen"] and session in ("", "regular-market"):
                self.us_tag = ""
            else:
                self.us_tag = self.SESSIONS.get(session) or "CLOSED"
        for symbol in symbols:
            data = self.finnhub(f"/quote?symbol={quote(symbol)}")
            if data.get("http_error") == 401:  # Finnhub says 401 for a wrong key
                self.bad_key = True
                return
            try:
                price = float(data["c"])
                if price <= 0:
                    raise ValueError
                change, percent = data.get("d"), data.get("dp")
                self.quotes[symbol] = (price,
                                       None if change is None else float(change),
                                       None if percent is None else float(percent),
                                       self.us_tag)
                self.failed.discard(symbol)
                self.bad_key = False
            except (ValueError, KeyError, TypeError):
                if symbol not in self.quotes:
                    self.failed.add(symbol)
            time.sleep(0.1)

    def update_canada(self, symbols):
        for symbol in symbols:
            data = fetch_json(f"{self.YAHOO}{quote(symbol)}?interval=1d&range=1d",
                              {"User-Agent": "Mozilla/5.0"})
            try:
                meta = data["chart"]["result"][0]["meta"]
                price = float(meta["regularMarketPrice"])
                previous = meta.get("chartPreviousClose") or meta.get("previousClose")
                change = percent = None
                if previous:
                    change = price - float(previous)
                    percent = change / float(previous) * 100
                # Open = inside today's trading hours AND the price is fresh
                # (a stale price on a weekday means a holiday).
                period = meta["currentTradingPeriod"]["regular"]
                now = time.time()
                fresh = now - float(meta.get("regularMarketTime", 0)) < 1800
                is_open = period["start"] <= now < period["end"] and fresh
                self.quotes[symbol] = (price, change, percent, "" if is_open else "CLOSED")
                self.failed.discard(symbol)
            except (ValueError, KeyError, TypeError, IndexError):
                if symbol not in self.quotes:
                    self.failed.add(symbol)
            time.sleep(0.3)

    def update(self):
        self.update_us([x for x in WATCHLIST if not self.canadian(x)])
        self.update_canada([x for x in WATCHLIST if self.canadian(x)])

    def draw(self):
        """Pick the next stock. Every stock shows once per round, in random order."""
        if not self.queue:
            self.queue = list(WATCHLIST)
            random.shuffle(self.queue)
            if len(self.queue) > 1 and self.history and self.queue[-1] == self.history[-1]:
                self.queue[0], self.queue[-1] = self.queue[-1], self.queue[0]
        return self.queue.pop()

    def scroll(self, step):
        """Go to the next (+1) or previous (-1) stock."""
        if step > 0:
            if self.pos + 1 < len(self.history):
                self.pos += 1
            else:
                self.history.append(self.draw())
                self.pos = len(self.history) - 1
                if len(self.history) > 30:
                    self.history.pop(0)
                    self.pos -= 1
        else:
            self.pos = max(0, self.pos - 1)
        self.next_at = time.monotonic() + ROTATE_SECONDS

    def tap(self):
        self.scroll(1)

    @staticmethod
    def price_text(price):
        if price >= 100000:
            return f"{price:,.0f}"
        if price >= 10000:
            return f"{price:,.1f}"
        return f"{price:,.2f}"

    def screen(self):
        if self.pos < 0 or time.monotonic() >= self.next_at:
            self.scroll(1)
        symbol = self.history[self.pos]
        shown = symbol.upper()[:-3] if self.canadian(symbol) else symbol.upper()
        if not self.canadian(symbol):
            if not FINNHUB_KEY:
                return shown[:WIDTH], "Need API key"
            if self.bad_key:
                return shown[:WIDTH], "Bad API key"
        got = self.quotes.get(symbol)
        if not got:
            return shown[:WIDTH], "No data" if symbol in self.failed else "Loading..."
        price, change, percent, tag = got
        top = f"{shown[:7]:<7}{self.price_text(price):>9}"
        if change is None or percent is None:
            return top, "Change n/a"
        left = f"{percent:+.2f}%"
        right = tag if tag else f"{change:+.2f}"
        gap = WIDTH - len(left) - len(right)
        return top, (left + " " * gap + right) if gap >= 1 else left


# ---------- Talking to the Arduino ----------

def find_port():
    """Pick the Arduino. You can also name the port: python script.py /dev/cu.usbmodemXXXX"""
    if len(sys.argv) > 1:
        return sys.argv[1]
    candidates = [p for p in list_ports.comports()
                  if "usbmodem" in p.device or "usbserial" in p.device]
    for port in candidates:
        text = f"{port.manufacturer} {port.description} {port.product}".lower()
        if port.vid in (0x2341, 0x2A03, 0x1A86) or "arduino" in text:
            return port.device
    return candidates[0].device if candidates else None


class Screen:
    def __init__(self, port):
        self.serial = serial.Serial(port, 115200, timeout=0, write_timeout=2)
        time.sleep(2.2)  # opening the port restarts the Arduino, so let it boot
        self.serial.reset_input_buffer()
        self.last = None
        self.quiet_until = 0
        self.incoming = b""

    def show(self, top, bottom):
        frame = (lcd_safe(top)[:WIDTH], lcd_safe(bottom)[:WIDTH])
        if frame[0] == "BEEP":  # the Arduino would treat this as a command
            frame = ("Beep", frame[1])
        if frame == self.last or time.monotonic() < self.quiet_until:
            return
        self.serial.write(f"{frame[0]}\n{frame[1]}\n".encode("ascii"))
        self.last = frame
        self.quiet_until = time.monotonic() + 0.15

    def beep(self):
        # Let the last frame finish, then give the Arduino time to play the sound.
        time.sleep(max(0, self.quiet_until - time.monotonic()))
        self.serial.write(b"BEEP\n")
        self.quiet_until = time.monotonic() + 0.5

    def button_events(self):
        self.incoming += self.serial.read(64)
        *lines, self.incoming = self.incoming.split(b"\n")
        return [line.strip().decode("ascii", "ignore") for line in lines]


def keep_updating(mode):
    while True:
        try:
            mode.update()
        except Exception as error:
            print(f"[{mode.name}] {error}")
        time.sleep(mode.every)


def run_hub(screen, modes, current):
    """Runs until the Arduino is unplugged. current is [mode number]."""
    focus = next(m for m in modes if isinstance(m, Focus))
    intro_until = time.monotonic() + 1.5

    while True:
        for event in screen.button_events():
            if event in ("HOLD", "RIGHT", "LEFT"):
                step = -1 if event == "LEFT" else 1
                current[0] = (current[0] + step) % len(modes)
                intro_until = time.monotonic() + 1.5
                print("Mode:", modes[current[0]].name)
            elif event == "PRESS":
                modes[current[0]].tap()
                intro_until = 0
            elif event in ("UP", "DOWN"):
                move = getattr(modes[current[0]], "scroll", None)
                if move:
                    move(-1 if event == "UP" else 1)
                    intro_until = 0

        if focus.finished():
            current[0] = modes.index(focus)  # jump to the timer so you see it
            intro_until = 0
            screen.beep()

        mode = modes[current[0]]
        if time.monotonic() < intro_until:
            screen.show(f"{current[0] + 1}/{len(modes)} {mode.name}", mode.hint)
        else:
            screen.show(*mode.screen())
        time.sleep(0.03)


def main():
    modes = [Clock(), Focus(), Mac(), Music(), Stocks()]
    current = [0]
    for mode in modes:
        if mode.every:
            threading.Thread(target=keep_updating, args=(mode,), daemon=True).start()

    waiting = False
    while True:
        port = find_port()
        if not port:
            if not waiting:
                print("Can't find the Arduino. Check the USB cable. Still looking...")
                waiting = True
            time.sleep(1)
            continue
        try:
            print("Connecting to", port)
            screen = Screen(port)
            waiting = False
            print("Connected. Hold the button to change modes. Control+C to quit.")
            run_hub(screen, modes, current)
        except (serial.SerialException, OSError) as error:
            print("Lost the Arduino:", error)
            print("If the Arduino IDE's Serial Monitor is open, close it. Trying again...")
            time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nBye!")
