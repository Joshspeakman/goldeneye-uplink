"""Music in the launcher: the game's own watch (pause menu) music, recorded once from the player's game.

Nothing from the game ships with the launcher. The first time the game folder has the player's game file and
the game's prepared files, the launcher runs the game once, hidden and silent (SDL's dummy audio driver), into a
level, opens Bond's watch, and keeps what the game's own mixer plays (GE_AUDIODUMP: 16-bit stereo at 22,050 Hz)
from the moment the watch opened (the watch's opening sound in GE_AUDIOTRACE marks it). One loop of the music
is saved as data/launcher-music.wav; the game folder's own log files are put back as they were.

The launcher plays it through the SDL2 library the game ships beside it (no new dependency), queuing a second
or so at a time from its frame timer. stop() closes the audio device and SDL's audio subsystem, so while the
game runs (and whenever the music is off) the launcher holds no audio device and runs no audio thread.
"""
from __future__ import annotations

import array
import ctypes
import os
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

RATE, CHANNELS, WIDTH = 22050, 2, 2
FRAME = CHANNELS * WIDTH
FILE = "launcher-music.wav"
LEVEL = 33                      # Dam: boots straight into play
SETTLE = 3.0                    # seconds after the watch opens: the level's music has faded out
LOOP = 794036                   # sample frames in one loop of the watch music (36.0107 s, measured on the US game)
BLEND = 882                     # 40 ms where the loop's end runs into its start
CAPTURE = (LOOP + BLEND) / RATE + 0.5   # seconds of watch music to record
WATCH_ON = "soundIndex=237 "    # WATCH_ON_SFX in the trace
WATCH_OFF = "soundIndex=238 "
SDL_INIT_AUDIO = 0x10
AUDIO_S16LSB = 0x8010
VOLUME = 72                     # of SDL's 128: background level


class _Spec(ctypes.Structure):
    _fields_ = [("freq", ctypes.c_int), ("format", ctypes.c_uint16), ("channels", ctypes.c_uint8),
                ("silence", ctypes.c_uint8), ("samples", ctypes.c_uint16), ("padding", ctypes.c_uint16),
                ("size", ctypes.c_uint32), ("callback", ctypes.c_void_p), ("userdata", ctypes.c_void_p)]


# ---------------------------------------------------------------------------------------------- playing
class Music:
    def __init__(self, sdl, path: Path):
        self.sdl, self.path = sdl, path
        self.dev = 0
        self.pcm = None                 # the loop at the launcher's volume
        self.pos = 0
        if sdl is not None:
            try:
                sdl.SDL_InitSubSystem.argtypes = [ctypes.c_uint32]
                sdl.SDL_QuitSubSystem.argtypes = [ctypes.c_uint32]
                sdl.SDL_OpenAudioDevice.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(_Spec),
                                                    ctypes.POINTER(_Spec), ctypes.c_int]
                sdl.SDL_OpenAudioDevice.restype = ctypes.c_uint32
                sdl.SDL_QueueAudio.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32]
                sdl.SDL_GetQueuedAudioSize.argtypes = [ctypes.c_uint32]
                sdl.SDL_GetQueuedAudioSize.restype = ctypes.c_uint32
                sdl.SDL_PauseAudioDevice.argtypes = [ctypes.c_uint32, ctypes.c_int]
                sdl.SDL_CloseAudioDevice.argtypes = [ctypes.c_uint32]
                sdl.SDL_MixAudioFormat.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint32,
                                                   ctypes.c_int]
            except AttributeError:
                self.sdl = None

    def available(self) -> bool:
        return self.sdl is not None and self.path.exists()

    @property
    def playing(self) -> bool:
        return self.dev != 0

    def _load(self) -> bool:
        if self.pcm is not None:
            return True
        try:
            with wave.open(str(self.path), "rb") as w:
                if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, CHANNELS, WIDTH):
                    return False
                raw = w.readframes(w.getnframes())
        except (OSError, EOFError, wave.Error):
            return False
        if len(raw) < RATE * FRAME:
            return False
        src = ctypes.create_string_buffer(raw, len(raw))
        dst = ctypes.create_string_buffer(len(raw))                       # silence (zeros) mixed with the music
        self.sdl.SDL_MixAudioFormat(dst, src, AUDIO_S16LSB, len(raw), VOLUME)
        self.pcm = dst.raw
        return True

    def start(self) -> bool:
        if self.dev or not self.available() or not self._load():
            return bool(self.dev)
        if self.sdl.SDL_InitSubSystem(SDL_INIT_AUDIO) != 0:
            return False
        want = _Spec(RATE, AUDIO_S16LSB, CHANNELS, 0, 2048, 0, 0, None, None)
        got = _Spec()
        self.dev = self.sdl.SDL_OpenAudioDevice(None, 0, ctypes.byref(want), ctypes.byref(got), 0)
        if not self.dev:
            self.sdl.SDL_QuitSubSystem(SDL_INIT_AUDIO)
            return False
        self._fade_in = RATE // 2                                         # half a second
        self.feed()
        self.sdl.SDL_PauseAudioDevice(self.dev, 0)
        return True

    def feed(self):
        """Keep a second and a half queued (called from the launcher's frame timer)."""
        if not self.dev:
            return
        while self.sdl.SDL_GetQueuedAudioSize(self.dev) < RATE * FRAME * 3 // 2:
            n = min(RATE * FRAME // 2, len(self.pcm) - self.pos)
            chunk = self.pcm[self.pos:self.pos + n]
            if self._fade_in > 0:
                chunk = _ramp(chunk, RATE // 2 - self._fade_in, RATE // 2)
                self._fade_in = max(0, self._fade_in - n // FRAME)
            self.sdl.SDL_QueueAudio(self.dev, chunk, len(chunk))
            self.pos = (self.pos + n) % len(self.pcm)

    def stop(self):
        """Close the device and SDL's audio subsystem: no audio thread, no device while stopped."""
        if self.dev:
            self.sdl.SDL_CloseAudioDevice(self.dev)
            self.sdl.SDL_QuitSubSystem(SDL_INIT_AUDIO)
            self.dev = 0


def _ramp(chunk: bytes, done: int, total: int) -> bytes:
    """Fade a stretch in: sample frame k of it at (done + k) / total of its level."""
    a = array.array("h")
    a.frombytes(chunk)
    for i in range(0, len(a), CHANNELS):
        g = min(1.0, (done + i // CHANNELS) / total)
        for c in range(CHANNELS):
            a[i + c] = int(a[i + c] * g)
    return a.tobytes()


# ---------------------------------------------------------------------------------------------- recording
class Recorder:
    """Records the watch music in a background thread: state is idle | running | done | failed."""

    def __init__(self, root: Path, exe: Path):
        self.root, self.exe = root, exe
        self.data = root / "data"
        self.out = self.data / FILE
        self.state = "idle"
        self.why = ""
        self.process = None
        self.thread = None
        self._stop = False

    def needed(self) -> bool:
        return (not self.out.exists() and self.exe.exists() and any(self.data.glob("*.z64"))
                and any(self.data.glob("pccg-*")))        # the game has prepared its files (it has run once)

    def start(self):
        if self.state == "running":
            return
        self.state, self._stop = "running", False
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def cancel(self):
        """Stop a recording now (Play was pressed): the hidden game is ended and the folder put back as it was
        before this returns, so the game started next has the folder to itself."""
        self._stop = True
        p = self.process
        if p is not None and p.poll() is None:
            _end(p)
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(timeout=10)

    def _run(self):
        try:
            # Start is pressed this many seconds after the game starts (GE_INPUTSCRIPT_MS: wall time, so the display's
            # frame rate doesn't move it); later again if the level wasn't playable yet (it is at about 20 s on an M1)
            for start in (30, 60, 120):
                if self._stop:
                    raise _Stopped()
                pcm = self._record(start)
                if pcm:
                    _write_wav(self.out, pcm)
                    self.state = "done"
                    return
            raise RuntimeError("the watch didn't open")
        except _Stopped:
            self.state = "idle"
        except Exception as err:          # noqa: BLE001 (a recording that fails only means no music)
            self.why, self.state = str(err), "failed"

    def _record(self, start_s: int) -> bytes | None:
        dump, trace = self.root / "audiodump.raw", self.root / "audiotrace.log"
        keep = {}
        for name in ("ge007.log", "ge007.prev.log", "ge007.crash.log"):     # the player's logs, put back afterwards
            f = self.data / name
            keep[name] = f.read_bytes() if f.exists() else None
        env = {k: v for k, v in os.environ.items() if not k.startswith("GE_")}
        env.update(SDL_AUDIODRIVER="dummy", SDL_MAC_BACKGROUND_APP="1", GE_HIDDEN="1", GE_AUDIODUMP="1",
                   GE_AUDIOTRACE="1", GE_INPUTSCRIPT_MS="1", GE_INPUTSCRIPT=f"{start_s * 1000}:START",
                   GE_QUITFRAME="60000")   # it ends itself even if the launcher is gone (over 4 minutes at 240 fps)
        for f in (dump, trace):
            f.unlink(missing_ok=True)
        flags = 0x08000000 if sys.platform == "win32" else 0                 # CREATE_NO_WINDOW
        try:
            self.process = subprocess.Popen([str(self.exe), f"-level_{LEVEL}"], cwd=str(self.root), env=env,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, creationflags=flags)
            on = None
            began = time.monotonic()
            while self.process.poll() is None:
                time.sleep(0.25)
                if self._stop:
                    raise _Stopped()
                if on is None:
                    on = _watch_opened(trace)
                    if on is None and time.monotonic() - began > start_s + 25:
                        break                                                    # never opened: try a later press
                elif dump.exists() and dump.stat().st_size >= on + int((SETTLE + CAPTURE) * RATE) * FRAME:
                    break
                if time.monotonic() - began > start_s + 120:
                    break
            _end(self.process)
            on = _watch_opened(trace) if on is None else on
            if on is None or _watch_closed_after(trace, on):
                return None
            begin = (on + int(SETTLE * RATE) * FRAME) // FRAME * FRAME
            with open(dump, "rb") as f:
                f.seek(begin)
                pcm = f.read(int(CAPTURE * RATE) * FRAME)
            if len(pcm) < int(min(CAPTURE, 20) * RATE) * FRAME:
                return None
            return _loop(pcm)
        finally:
            self.process = None
            for f in (dump, *self.root.glob("audiotrace*.log")):          # what the probes wrote beside the game
                try:
                    f.unlink(missing_ok=True)
                except OSError:
                    pass
            for name, text in keep.items():
                try:
                    if text is None:
                        (self.data / name).unlink(missing_ok=True)
                    else:
                        (self.data / name).write_bytes(text)
                except OSError:
                    pass


class _Stopped(Exception):
    pass


def _end(p: subprocess.Popen):
    """End the hidden game at once. Killed, not asked to quit: a game that quits writes its settings file, and
    nothing of this run should be written anywhere (what the recording needs is in the dump already)."""
    try:
        p.kill()
        p.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _watch_opened(trace: Path) -> int | None:
    """The dump's byte position where the watch opened (its sound), or None."""
    try:
        text = trace.read_text(encoding="ascii", errors="replace")
    except OSError:
        return None
    for line in text.splitlines():
        if WATCH_ON in line + " " and "dumppos=" in line:
            try:
                return int(line.split("dumppos=", 1)[1].split()[0])
            except (ValueError, IndexError):
                return None
    return None


def _watch_closed_after(trace: Path, on: int) -> bool:
    try:
        text = trace.read_text(encoding="ascii", errors="replace")
    except OSError:
        return False
    for line in text.splitlines():
        if WATCH_OFF in line + " " and "dumppos=" in line:
            try:
                if int(line.split("dumppos=", 1)[1].split()[0]) >= on:
                    return True
            except (ValueError, IndexError):
                pass
    return False


def _loop(pcm: bytes) -> bytes | None:
    """One loop that repeats without a seam: its first BLEND frames fade from what follows its last frame
    (the music one loop on) into its own start."""
    if len(pcm) < (LOOP + BLEND) * FRAME:
        return None
    a = array.array("h")
    a.frombytes(pcm[:(LOOP + BLEND) * FRAME])
    for k in range(BLEND):
        g = k / BLEND
        for c in range(CHANNELS):
            i = k * CHANNELS + c
            a[i] = int(a[i] * g + a[(LOOP + k) * CHANNELS + c] * (1 - g))
    return a[:LOOP * CHANNELS].tobytes()


def _write_wav(path: Path, pcm: bytes):
    tmp = path.with_suffix(".wav.part")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(CHANNELS)
        w.setsampwidth(WIDTH)
        w.setframerate(RATE)
        w.writeframes(pcm)
    os.replace(tmp, path)
