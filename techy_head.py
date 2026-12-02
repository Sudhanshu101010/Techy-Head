"""
Techy Head - voice assistant core for AI smart headphones.

Pipeline:  mic -> speech recognition -> intent router -> (music | phone | local | Claude) -> speech out

Run:
    pip install -r requirements.txt
    export ANTHROPIC_API_KEY=your_key      (Windows: set ANTHROPIC_API_KEY=your_key)
    python techy_head.py

Phone control uses ADB (free). Enable USB debugging on the phone and connect it.
"""

import os
import re
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from urllib.parse import quote_plus

import pyttsx3
import speech_recognition as sr
from anthropic import Anthropic

try:
    from pynput.keyboard import Controller, Key
    _kb = Controller()
except Exception:  # headless / unsupported platform
    _kb = None

# ---------------------------------------------------------------- config
WAKE_WORD = "hey techy"          # set to "" to listen all the time
MODEL = "claude-sonnet-5-5"
MAX_HISTORY = 12                 # messages kept for conversation memory

CONTACTS = {                     # name -> phone number (edit these)
    "mom": "+910000000000",
    "dad": "+910000000001",
}

APPS = {                         # spoken name -> Android package
    "youtube": "com.google.android.youtube",
    "whatsapp": "com.whatsapp",
    "instagram": "com.instagram.android",
    "gmail": "com.google.android.gm",
    "maps": "com.google.android.apps.maps",
    "spotify": "com.spotify.music",
    "camera": "com.android.camera",
    "chrome": "com.android.chrome",
}

SYSTEM_PROMPT = (
    "You are Techy Head, the voice assistant inside a pair of smart headphones. "
    "Your replies are spoken aloud, so: keep them short (1-3 sentences), plain "
    "spoken language, no markdown, no lists, no emojis. Be warm and direct. "
    "If you are unsure or the question needs live data you do not have, say so."
)

client = Anthropic()  # reads ANTHROPIC_API_KEY
history = []

# ---------------------------------------------------------------- speech
engine = pyttsx3.init()
engine.setProperty("rate", 175)


def speak(text: str) -> None:
    print(f"Techy: {text}")
    engine.say(text)
    engine.runAndWait()


recognizer = sr.Recognizer()
recognizer.pause_threshold = 0.8


def listen(timeout=6, phrase_limit=12) -> str:
    """Return recognized text (lowercase) or '' if nothing understood."""
    with sr.Microphone() as source:
        recognizer.adjust_for_ambient_noise(source, duration=0.3)
        try:
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
        except sr.WaitTimeoutError:
            return ""
    try:
        text = recognizer.recognize_google(audio).lower().strip()  # free web API
        print(f"You: {text}")
        return text
    except sr.UnknownValueError:
        return ""
    except sr.RequestError:
        speak("I can't reach the speech service right now.")
        return ""


# ---------------------------------------------------------------- music
def media_key(key) -> None:
    if _kb is None:
        speak("Media keys aren't available on this device.")
        return
    _kb.press(key)
    _kb.release(key)


def handle_music(cmd: str) -> bool:
    if re.search(r"\b(pause|stop) (the )?(music|song|playback)\b|^pause$", cmd):
        media_key(Key.media_play_pause); speak("Paused."); return True
    if re.search(r"\b(resume|continue|play) (the )?(music|song)\b|^resume$", cmd):
        media_key(Key.media_play_pause); speak("Playing."); return True
    if re.search(r"\b(next|skip)\b.*\b(song|track)?\b", cmd) and ("next" in cmd or "skip" in cmd):
        media_key(Key.media_next); speak("Next track."); return True
    if re.search(r"\b(previous|last|go back)\b.*\b(song|track)\b", cmd):
        media_key(Key.media_previous); speak("Previous track."); return True
    if "volume up" in cmd or "louder" in cmd:
        media_key(Key.media_volume_up); media_key(Key.media_volume_up); speak("Louder."); return True
    if "volume down" in cmd or "quieter" in cmd or "lower the volume" in cmd:
        media_key(Key.media_volume_down); media_key(Key.media_volume_down); speak("Quieter."); return True
    if "mute" in cmd:
        media_key(Key.media_volume_mute); speak("Muted."); return True

    m = re.match(r"play (.+?)(?: on (youtube|spotify))?$", cmd)
    if m:
        query, where = m.group(1), m.group(2) or "youtube"
        if where == "spotify":
            webbrowser.open(f"https://open.spotify.com/search/{quote_plus(query)}")
        else:
            webbrowser.open(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
        speak(f"Playing {query} on {where}.")
        return True
    return False


# ---------------------------------------------------------------- phone (ADB)
def adb(*args) -> str:
    try:
        out = subprocess.run(["adb", *args], capture_output=True, text=True, timeout=10)
        return (out.stdout or out.stderr).strip()
    except FileNotFoundError:
        return "ERR_NO_ADB"
    except subprocess.TimeoutExpired:
        return "ERR_TIMEOUT"


def phone_ready() -> bool:
    out = adb("devices")
    if out == "ERR_NO_ADB":
        speak("ADB isn't installed on this computer.")
        return False
    if len(out.splitlines()) < 2 or "device" not in out.splitlines()[1]:
        speak("I can't find your phone. Check the USB debugging connection.")
        return False
    return True


def handle_phone(cmd: str) -> bool:
    m = re.match(r"(?:call|phone|dial) (.+)", cmd)
    if m:
        target = m.group(1).strip()
        number = CONTACTS.get(target) or (re.sub(r"\D", "", target) if re.search(r"\d{5,}", target) else None)
        if not number:
            speak(f"I don't have a number for {target}.")
            return True
        if phone_ready():
            adb("shell", "am", "start", "-a", "android.intent.action.CALL", "-d", f"tel:{number}")
            speak(f"Calling {target}.")
        return True

    if cmd in ("hang up", "end call", "end the call"):
        if phone_ready():
            adb("shell", "input", "keyevent", "KEYCODE_ENDCALL")
            speak("Call ended.")
        return True

    if cmd in ("answer", "answer the call", "pick up"):
        if phone_ready():
            adb("shell", "input", "keyevent", "KEYCODE_CALL")
            speak("Answered.")
        return True

    m = re.match(r"(?:open|launch|start) (.+)", cmd)
    if m and m.group(1).strip() in APPS:
        if phone_ready():
            adb("shell", "monkey", "-p", APPS[m.group(1).strip()], "-c",
                "android.intent.category.LAUNCHER", "1")
            speak(f"Opening {m.group(1).strip()}.")
        return True

    if "phone volume up" in cmd:
        if phone_ready():
            adb("shell", "input", "keyevent", "KEYCODE_VOLUME_UP"); speak("Phone volume up.")
        return True
    if "phone volume down" in cmd:
        if phone_ready():
            adb("shell", "input", "keyevent", "KEYCODE_VOLUME_DOWN"); speak("Phone volume down.")
        return True
    if "lock the phone" in cmd or "lock my phone" in cmd:
        if phone_ready():
            adb("shell", "input", "keyevent", "KEYCODE_SLEEP"); speak("Phone locked.")
        return True
    if "go home" in cmd:
        if phone_ready():
            adb("shell", "input", "keyevent", "KEYCODE_HOME"); speak("Home screen.")
        return True
    if "battery" in cmd and "phone" in cmd:
        if phone_ready():
            out = adb("shell", "dumpsys", "battery")
            lvl = re.search(r"level: (\d+)", out)
            speak(f"Your phone is at {lvl.group(1)} percent." if lvl else "I couldn't read the battery.")
        return True
    if "flashlight" in cmd or "torch" in cmd:
        speak("Flashlight control depends on your phone model, so I'm skipping that for now.")
        return True
    return False


# ---------------------------------------------------------------- local
def handle_local(cmd: str) -> bool:
    if re.search(r"\bwhat('?s| is) the time\b|\btime is it\b", cmd):
        speak(datetime.now().strftime("It's %I:%M %p.")); return True
    if re.search(r"\b(today'?s date|what day is it|what is the date)\b", cmd):
        speak(datetime.now().strftime("Today is %A, %B %d.")); return True
    if cmd in ("reset", "forget that", "start over"):
        history.clear(); speak("Okay, fresh start."); return True
    return False


# ---------------------------------------------------------------- Claude
def ask_claude(user_text: str) -> str:
    history.append({"role": "user", "content": user_text})
    del history[:-MAX_HISTORY]
    # history must start with a user turn
    while history and history[0]["role"] != "user":
        history.pop(0)
    try:
        resp = client.messages.create(
            model=MODEL,
            max_tokens=300,
            system=SYSTEM_PROMPT + f" Current date and time: {datetime.now():%A %d %B %Y, %I:%M %p}.",
            messages=history,
        )
        reply = "".join(b.text for b in resp.content if b.type == "text").strip()
    except Exception as e:
        history.pop()
        print("Claude error:", e)
        return "Sorry, I couldn't reach my brain just now."
    history.append({"role": "assistant", "content": reply})
    return reply


# ---------------------------------------------------------------- main loop
def route(cmd: str) -> None:
    if handle_local(cmd) or handle_music(cmd) or handle_phone(cmd):
        return
    speak(ask_claude(cmd))


def main() -> None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY first.")
    speak("Techy Head is ready.")
    while True:
        heard = listen()
        if not heard:
            continue
        if WAKE_WORD:
            if WAKE_WORD not in heard:
                continue
            heard = heard.split(WAKE_WORD, 1)[1].strip(" ,.")
            if not heard:
                speak("Yes?")
                heard = listen(timeout=6)
                if not heard:
                    continue
        if heard in ("goodbye", "good bye", "shut down", "exit"):
            speak("Goodbye!")
            break
        route(heard)
        time.sleep(0.1)


if __name__ == "__main__":
    main()
