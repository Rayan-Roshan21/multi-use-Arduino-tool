"""
Desk hub: turns your Arduino + LCD into a 4-mode desk gadget.

  HOLD the button = next mode          Joystick right = next mode
  TAP the button  = do the thing       Joystick left  = previous mode
                                       Joystick click = same as a tap
                                       Joystick up/down = back / forward in Stocks

  1. Clock    time, date, weather        tap: switch weather / seconds
  2. Mac      CPU, memory, battery       tap: switch page
  3. Music    Spotify or Apple Music     tap: play / pause
  4. Stocks   your watchlist on shuffle  tap: next stock

How it works: this script runs on your Mac and does all the thinking. The
Arduino only shows the two lines of text we send it and tells us when a
button is pressed or the joystick moves. They talk over the USB cable.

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

import psutil                       # CPU, memory, disk and battery numbers
import serial                       # pyserial: talks to the Arduino over USB
from serial.tools import list_ports

# ---------- Change these to make it yours ----------
CITY = "Toronto"          # only the first 7 letters fit on the screen
LATITUDE = 43.65          # used to look up the weather
LONGITUDE = -79.38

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
INTRO_SECONDS = 1.5  # how long the "2/4 Mac stats" title shows after a mode change


# ---------- Small helpers ----------

def load_env_file():
    """Copy NAME=value lines from .env into the environment (no extra library needed)."""
    path = Path(__file__).with_name(".env")  # the .env that sits next to this file
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        name, sep, value = line.partition("=")  # split at the first "="
        # Skip blank lines, comment lines (#...) and lines with no "=".
        if sep and not name.lstrip().startswith("#"):
            # setdefault: a real environment variable wins over the .env file.
            # strip(...) removes spaces and optional quotes around the value.
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


load_env_file()
# The API key lives only in the environment, never in this file.
FINNHUB_KEY = os.environ.get("FINNHUB_KEY", "")


def run(command, timeout=5):
    """Run a Mac command and return what it printed ("" if it failed)."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        # A non-zero exit code means the command failed, so treat it as "no answer".
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def fetch_json(url, headers=None):
    """GET a URL and return its JSON as a dict ({} if anything went wrong).

    Uses urllib instead of curl so secrets in headers never show up in
    the process list (`ps`). An HTTP error returns {"http_error": code}.
    """
    try:
        request = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(request, timeout=8) as reply:
            data = json.load(reply)
        return data if isinstance(data, dict) else {}  # we only ever expect an object
    except urllib.error.HTTPError as error:
        # Checked first because HTTPError is also an OSError. Callers use the
        # code to tell apart things like "wrong API key" (401).
        return {"http_error": error.code}
    except (OSError, ValueError):
        # OSError = no internet / timeout, ValueError = the reply wasn't valid JSON.
        return {}


# Fancy punctuation that the plain-ASCII step below would otherwise delete.
PUNCTUATION = str.maketrans({"\u2018": "'", "\u2019": "'", "\u2013": "-", "\u2014": "-"})


def lcd_safe(text):
    """The LCD only knows plain characters, so turn things like e-acute into e."""
    # NFKD splits "e-acute" into "e" + an accent mark; encoding to ASCII then
    # drops the accent mark and keeps the plain letter.
    text = unicodedata.normalize("NFKD", text.translate(PUNCTUATION))
    return text.encode("ascii", "ignore").decode()


def marquee(text):
    """Slide long text across the screen."""
    if len(text) <= WIDTH:
        return text  # it fits, no need to scroll
    loop = text + " * "  # a gap between the end of the text and its start
    start = int(time.time() * 2) % len(loop)  # moves 2 characters a second
    scrolled = loop * 3  # repeated so the window never runs off the end
    if scrolled[start] == " ":  # the Arduino trims leading spaces, so skip them
        start += 1
    return scrolled[start:start + WIDTH]


def to_float(value):
    """float(value), but keep None as None (some quotes have no change figure)."""
    return None if value is None else float(value)


# ---------- The four modes ----------
# Each mode has:
#   screen() -> (top line, bottom line)
#   tap()    -> what happens when you tap the button
#   update() -> slow work (internet etc.), runs in the background

class Mode:
    """What every mode provides. Override only what you need."""
    name = ""
    hint = ""       # shown under the title when you switch to the mode
    every = None    # seconds between update() calls (None = no background updates)

    def update(self):
        """Slow work (internet etc.). Runs in a background thread."""

    def tap(self):
        """The button was tapped."""

    def scroll(self, step):
        """Joystick up (-1) / down (+1). Return True if this mode used it."""
        return False

    def screen(self):
        """Return (top line, bottom line)."""
        raise NotImplementedError


class Clock(Mode):
    """Time and date, with the current weather on the second line."""
    name = "Clock"
    hint = "Tap: seconds"
    every = 600  # weather barely changes, so check every 10 minutes

    def __init__(self):
        self.weather = "Weather..."  # shown until the first lookup finishes
        self.show_seconds = False

    def update(self):
        # Open-Meteo is a free weather service that needs no key.
        url = ("https://api.open-meteo.com/v1/forecast"
               f"?latitude={LATITUDE}&longitude={LONGITUDE}&current=temperature_2m,weather_code")
        try:
            now = fetch_json(url)["current"]
            self.weather = f"{CITY[:7]} {round(now['temperature_2m'])} {self.sky(now['weather_code'])}"
        except (KeyError, TypeError):
            # fetch_json gave us {} (offline) or something unexpected.
            self.weather = "No weather data"

    @staticmethod
    def sky(code):
        """Turn a WMO weather code (what Open-Meteo returns) into a short word."""
        if code == 0:  # clear sky: sun by day, "Clr" at night
            return "Sun" if 6 <= time.localtime().tm_hour < 18 else "Clr"
        if code <= 3:
            return "Cld"
        if code <= 48:
            return "Fog"
        if code <= 67 or 80 <= code <= 82:  # drizzle, rain, rain showers
            return "Rain"
        if code <= 86:  # snow and snow showers
            return "Snow"
        return "Storm"

    def tap(self):
        self.show_seconds = not self.show_seconds

    def screen(self):
        if self.show_seconds:
            return time.strftime("%I:%M:%S %p"), time.strftime("%A %b %d")
        return time.strftime("%a %b %d %H:%M"), self.weather


class Mac(Mode):
    """CPU, memory, battery and free disk space of this Mac."""
    name = "Mac stats"
    hint = "Tap: next page"
    every = 2

    def __init__(self):
        self.page = 0  # 0 = CPU and memory, 1 = battery and disk
        self.cpu = self.memory = self.free_gb = 0
        self.battery = "Battery ?"  # stays this way on a Mac with no battery

    def update(self):
        self.cpu = round(psutil.cpu_percent(interval=0.5))  # measured over half a second
        self.memory = round(psutil.virtual_memory().percent)
        self.free_gb = round(psutil.disk_usage("/").free / 1e9)
        battery = psutil.sensors_battery()  # None if there is no battery
        if battery:
            self.battery = f"Battery {round(battery.percent)}%" + (" chg" if battery.power_plugged else "")

    def tap(self):
        self.page = 1 - self.page  # flips 0 <-> 1

    @staticmethod
    def bar(percent):
        """A 7-character bar such as '###....' for the given percentage."""
        filled = round(percent / 100 * 7)
        return "#" * filled + "." * (7 - filled)

    def screen(self):
        if self.page == 0:
            # {:3d} pads the number to 3 characters so the bars line up.
            return (f"CPU {self.cpu:3d}% {self.bar(self.cpu)}",
                    f"MEM {self.memory:3d}% {self.bar(self.memory)}")
        return self.battery, f"Free {self.free_gb} GB"


class Music(Mode):
    """Shows the current track from Spotify or Apple Music."""
    name = "Music"
    hint = "Tap: play/pause"
    every = 2
    PLAYERS = ("Spotify", "Music")  # "Music" is Apple's app

    def __init__(self):
        self.app = None  # which player we are showing (None = nothing open)
        self.title = self.artist = self.state = ""

    @staticmethod
    def ask(app):
        """Return (title, artist, state) from a music app, or None."""
        if not run(["pgrep", "-x", app]):
            return None  # app isn't open, and asking would open it
        # AppleScript asks the app for three things, one per line.
        answer = run(["osascript", "-e",
                      f'tell application "{app}" to return (name of current track)'
                      ' & linefeed & (artist of current track) & linefeed & (player state as text)'],
                     timeout=30)  # generous: macOS may pop up a permission prompt
        parts = answer.split("\n")
        if len(parts) != 3:
            return None  # the app is open but has no current track
        title, artist = (" ".join(lcd_safe(p).split()) for p in parts[:2])  # also tidies spaces
        return title, artist, parts[2]

    def update(self):
        found = (None, "", "", "")  # (app, title, artist, state)
        for app in self.PLAYERS:
            info = self.ask(app)
            # Keep the first player we find, unless a later one is playing.
            if info and (found[0] is None or info[2] == "playing"):
                found = (app, *info)
            if found[3] == "playing":
                break  # prefer the player that is actually playing
        # One assignment, so the screen never sees a half-updated track.
        self.app, self.title, self.artist, self.state = found

    def tap(self):
        if self.app:
            # Popen doesn't wait, so the button feels instant.
            subprocess.Popen(["osascript", "-e", f'tell application "{self.app}" to playpause'])
            # Flip the label now instead of waiting for the next update().
            self.state = "paused" if self.state == "playing" else "playing"

    def screen(self):
        if not self.app:
            return "No music playing", "Open Spotify"
        title = marquee(self.title or "Unknown")
        return title, (self.artist[:WIDTH] if self.state == "playing" else "Paused")


class Stocks(Mode):
    """Rotates through WATCHLIST showing price, % change and market state."""
    name = "Stocks"
    hint = "Tap: next stock"
    every = 5  # seconds between price refreshes

    FINNHUB = "https://finnhub.io/api/v1"
    YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
    # Finnhub's session name -> the tag shown on the screen ("" = normal hours).
    SESSIONS = {"regular-market": "", "pre-market": "PRE", "post-market": "AFTER"}
    HISTORY_LIMIT = 30  # how many stocks "back" can remember

    def __init__(self):
        self.quotes = {}      # symbol -> (price, change, percent, tag)
        self.failed = set()   # symbols we have never managed to load
        self.queue = []       # upcoming stocks, already shuffled
        self.history = []     # stocks shown so far, so you can go back
        self.pos = -1         # which history entry is on screen
        self.next_at = 0      # when to move on to the next stock
        self.us_tag = None    # US market state: "" = open, else PRE / AFTER / CLOSED
        self.bad_key = False  # True when Finnhub rejected our API key

    @staticmethod
    def is_canadian(symbol):
        return symbol.upper().endswith(".TO")

    # ----- getting prices (background thread) -----

    def save(self, symbol, result):
        """Remember a fresh quote. If the lookup failed, keep showing the old one."""
        if result:
            self.quotes[symbol] = result
            self.failed.discard(symbol)
        elif symbol not in self.quotes:
            self.failed.add(symbol)  # never loaded at all, so the screen says "No data"

    def update(self):
        self.update_us([s for s in WATCHLIST if not self.is_canadian(s)])
        for symbol in (s for s in WATCHLIST if self.is_canadian(s)):
            self.save(symbol, self.yahoo_quote(symbol))
            time.sleep(0.3)  # be polite to Yahoo, it blocks fast repeat requests

    def update_us(self, symbols):
        if not FINNHUB_KEY:
            return  # the screen tells the user to add a key
        # The key goes in a header, not the URL, so it can't end up in logs.
        headers = {"X-Finnhub-Token": FINNHUB_KEY}
        # Ask once whether the US market is open, then reuse the answer for every stock.
        status = fetch_json(f"{self.FINNHUB}/stock/market-status?exchange=US", headers)
        if "isOpen" in status:
            session = str(status.get("session") or "")
            is_open = status["isOpen"] and session in ("", "regular-market")
            self.us_tag = "" if is_open else (self.SESSIONS.get(session) or "CLOSED")
        for symbol in symbols:
            data = fetch_json(f"{self.FINNHUB}/quote?symbol={quote(symbol)}", headers)
            if data.get("http_error") == 401:  # Finnhub says 401 for a wrong key
                self.bad_key = True
                return  # every other stock would fail the same way
            result = self.finnhub_quote(data)
            if result:
                self.bad_key = False
            self.save(symbol, result)
            time.sleep(0.1)  # stay well under Finnhub's free rate limit

    def finnhub_quote(self, data):
        """Turn Finnhub's reply into (price, change, percent, tag), or None."""
        try:
            price = float(data["c"])  # "c" = current price
            if price <= 0:
                return None  # Finnhub sends 0 for unknown symbols
            # "d" = change, "dp" = percent change (either can be missing)
            return price, to_float(data.get("d")), to_float(data.get("dp")), self.us_tag
        except (ValueError, KeyError, TypeError):
            return None

    def yahoo_quote(self, symbol):
        """Same as finnhub_quote, but for Yahoo Finance (Canadian stocks)."""
        data = fetch_json(f"{self.YAHOO}{quote(symbol)}?interval=1d&range=1d",
                          {"User-Agent": "Mozilla/5.0"})  # Yahoo refuses requests with no browser name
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
            fresh = now - float(meta.get("regularMarketTime", 0)) < 1800  # under 30 minutes old
            is_open = period["start"] <= now < period["end"] and fresh
            return price, change, percent, "" if is_open else "CLOSED"
        except (ValueError, KeyError, TypeError, IndexError):
            return None

    # ----- choosing which stock to show -----

    def draw(self):
        """Pick the next stock. Every stock shows once per round, in random order."""
        if not self.queue:  # round finished (or first call): shuffle a fresh round
            self.queue = list(WATCHLIST)
            random.shuffle(self.queue)
            # pop() takes from the end, so if that stock is the one we just
            # showed, swap it with the first to avoid an immediate repeat.
            if len(self.queue) > 1 and self.history and self.queue[-1] == self.history[-1]:
                self.queue[0], self.queue[-1] = self.queue[-1], self.queue[0]
        return self.queue.pop()

    def scroll(self, step):
        """Go to the next (+1) or previous (-1) stock."""
        if step < 0 and self.history:
            self.pos = max(0, self.pos - 1)  # back, but stop at the oldest one
        elif self.pos + 1 < len(self.history):
            self.pos += 1  # forward through stocks we already showed
        else:  # going forward past the end (or "back" before any stock was shown)
            self.history.append(self.draw())
            self.pos = len(self.history) - 1
            if len(self.history) > self.HISTORY_LIMIT:
                self.history.pop(0)  # forget the oldest...
                self.pos -= 1        # ...and keep pointing at the same stock
        self.next_at = time.monotonic() + ROTATE_SECONDS  # restart the countdown
        return True

    def tap(self):
        self.scroll(1)

    # ----- drawing the screen -----

    @staticmethod
    def price_text(price):
        """Format a price to fit the screen: fewer decimals for big numbers."""
        if price >= 100000:
            return f"{price:,.0f}"
        if price >= 10000:
            return f"{price:,.1f}"
        return f"{price:,.2f}"

    def screen(self):
        # Move on automatically once the current stock has been up long enough.
        if self.pos < 0 or time.monotonic() >= self.next_at:
            self.scroll(1)
        symbol = self.history[self.pos]
        canadian = self.is_canadian(symbol)
        shown = symbol.upper()[:-3] if canadian else symbol.upper()  # drop ".TO"
        if not canadian and not FINNHUB_KEY:
            return shown[:WIDTH], "Need API key"
        if not canadian and self.bad_key:
            return shown[:WIDTH], "Bad API key"
        got = self.quotes.get(symbol)
        if not got:
            return shown[:WIDTH], "No data" if symbol in self.failed else "Loading..."
        price, change, percent, tag = got
        # Top line: name on the left (7 wide), price on the right (9 wide).
        top = f"{shown[:7]:<7}{self.price_text(price):>9}"
        if change is None or percent is None:
            return top, "Change n/a"
        # Bottom line: "+1.23%" on the left; the market tag (or the dollar
        # change when the market is open) on the right.
        left = f"{percent:+.2f}%"
        right = tag or f"{change:+.2f}"
        gap = WIDTH - len(left) - len(right)
        return top, (left + " " * gap + right) if gap >= 1 else left  # drop the right side if it won't fit


# ---------- Talking to the Arduino ----------

def find_port():
    """Pick the Arduino. You can also name the port: python hub.py /dev/cu.usbmodemXXXX"""
    if len(sys.argv) > 1:
        return sys.argv[1]
    # On a Mac, Arduinos show up as /dev/cu.usbmodem... or /dev/cu.usbserial...
    candidates = [p for p in list_ports.comports()
                  if "usbmodem" in p.device or "usbserial" in p.device]
    for port in candidates:
        text = f"{port.manufacturer} {port.description} {port.product}".lower()
        # 0x2341 / 0x2A03 = Arduino, 0x1A86 = CH340 chip (used by Elegoo and other clones)
        if port.vid in (0x2341, 0x2A03, 0x1A86) or "arduino" in text:
            return port.device
    # No obvious Arduino: fall back to the first USB serial device, if any.
    return candidates[0].device if candidates else None


class Screen:
    """The LCD and buttons, seen through the serial port."""

    def __init__(self, port):
        # timeout=0: reads never wait. write_timeout=2: a stuck write raises an
        # error (so we reconnect) instead of freezing forever.
        self.serial = serial.Serial(port, 115200, timeout=0, write_timeout=2)
        time.sleep(2.2)  # opening the port restarts the Arduino, so let it boot
        self.serial.reset_input_buffer()  # throw away anything it said while booting
        self.last = None         # the last frame we sent, to skip repeats
        self.quiet_until = 0     # don't send again before this time
        self.incoming = b""      # bytes received that don't make a full line yet

    def show(self, top, bottom):
        """Put two lines on the LCD (does nothing if the screen already shows them)."""
        frame = (lcd_safe(top)[:WIDTH], lcd_safe(bottom)[:WIDTH])
        if frame[0] == "BEEP":  # the Arduino would treat this as a command
            frame = ("Beep", frame[1])
        # Skip repeats (the LCD flickers when redrawn) and pace sends so we
        # don't flood the Arduino's small receive buffer.
        if frame == self.last or time.monotonic() < self.quiet_until:
            return
        # Protocol: two lines of text, each ending in a newline.
        self.serial.write(f"{frame[0]}\n{frame[1]}\n".encode("ascii"))
        self.last = frame
        self.quiet_until = time.monotonic() + 0.15

    def events(self):
        """Button and joystick events since last time: PRESS, HOLD, LEFT, RIGHT, UP, DOWN."""
        self.incoming += self.serial.read(64)
        # Everything before the last newline is a complete message. The
        # leftover (maybe half a message) stays for next time.
        *lines, self.incoming = self.incoming.split(b"\n")
        return [line.strip().decode("ascii", "ignore") for line in lines]

    def close(self):
        self.serial.close()


# ---------- Putting it together ----------

class Hub:
    """Keeps track of the current mode and reacts to button presses."""

    def __init__(self, modes):
        self.modes = modes
        self.index = 0         # which mode is showing (0 = first)
        self.intro_until = 0   # until this time, show the mode's title instead of its screen

    @property
    def mode(self):
        return self.modes[self.index]

    def handle(self, event):
        """React to one message from the Arduino."""
        if event in ("HOLD", "RIGHT", "LEFT"):
            step = -1 if event == "LEFT" else 1
            self.index = (self.index + step) % len(self.modes)  # % wraps around the ends
            self.intro_until = time.monotonic() + INTRO_SECONDS
            print("Mode:", self.mode.name)
        elif event == "PRESS":
            self.mode.tap()
            self.intro_until = 0  # show the result of the tap right away
        elif event in ("UP", "DOWN"):
            # Only modes that scroll (Stocks) use this; the others ignore it.
            if self.mode.scroll(-1 if event == "UP" else 1):
                self.intro_until = 0

    def run(self, screen):
        """Runs until the Arduino is unplugged."""
        self.intro_until = time.monotonic() + INTRO_SECONDS  # greet on (re)connect
        while True:
            for event in screen.events():
                self.handle(event)
            if time.monotonic() < self.intro_until:
                # e.g. "2/4 Mac stats" with the tap hint underneath
                screen.show(f"{self.index + 1}/{len(self.modes)} {self.mode.name}", self.mode.hint)
            else:
                screen.show(*self.mode.screen())
            time.sleep(0.03)  # ~30 checks a second is plenty and keeps the CPU idle


def keep_updating(mode):
    """Background thread: call mode.update() over and over, forever."""
    while True:
        try:
            mode.update()
        except Exception as error:
            # One failed lookup must never kill the thread (or the whole hub).
            print(f"[{mode.name}] {error}")
        time.sleep(mode.every)


def main():
    hub = Hub([Clock(), Mac(), Music(), Stocks()])
    # Slow work (internet, AppleScript) runs in its own thread per mode so it
    # can never freeze the screen. daemon=True: the threads die with the program.
    for mode in hub.modes:
        if mode.every:
            threading.Thread(target=keep_updating, args=(mode,), daemon=True).start()

    waiting = False  # so "Can't find the Arduino" prints once, not every second
    while True:  # reconnect forever: unplugging and replugging just works
        port = find_port()
        if not port:
            if not waiting:
                print("Can't find the Arduino. Check the USB cable. Still looking...")
                waiting = True
            time.sleep(1)
            continue
        screen = None
        try:
            print("Connecting to", port)
            screen = Screen(port)
            waiting = False
            print("Connected. Hold the button to change modes. Control+C to quit.")
            hub.run(screen)  # only returns by raising an error
        except (serial.SerialException, OSError) as error:
            print("Lost the Arduino:", error)
            print("If the Arduino IDE's Serial Monitor is open, close it. Trying again...")
            if screen:
                screen.close()  # free the port so the next try can open it
            time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:  # Control+C
        print("\nBye!")
