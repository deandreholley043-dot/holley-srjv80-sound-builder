"""Polyphonic audition engine.

render() is the whole signal path and needs no sound card, so tests exercise the
same code the speakers get. The callback only does bounded NumPy work on audio
that is already in memory; the UI talks to it through a lock-free deque.
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass
import math
import numpy as np
from .loopstyles import frame_map, ONESHOT

MAX_VOICES = 32


@dataclass(frozen=True)
class Sound:
    """Everything a voice needs, prepared off the audio thread."""
    data: np.ndarray               # float32 (frames, 2)
    rate: int
    pitch: float                   # MIDI pitch of the recording
    style: str
    ls: int
    le: int
    track: bool = True             # follow the keyboard
    gain: float = 1.0
    hold: bool = False             # drum: ignore note-off
    group: int = 0                 # drum mute group
    pan: float = 0.0               # -1 to 1
    tune: float = 0.0              # semitones
    decay: float = 0.0             # dB per second once the loop is reached (piano loops)

    @staticmethod
    def make(x, rate, pitch, style="oneshot", ls=0, le=0, **k):
        d = np.asarray(x, np.float32); d = np.repeat(d, 2, 1) if d.shape[1] == 1 else d[:, :2].copy()
        d = np.concatenate([d, np.zeros((1, 2), np.float32)])   # index -1 is silence
        return Sound(d, rate, pitch, style, int(ls), int(le), **k)


class Voice:
    __slots__ = ("s", "note", "pos", "inc", "gain", "env", "step", "style", "held", "sus", "dead", "last", "src", "erate", "end")

    def __init__(s, snd: Sound, note, vel, rate, src):
        s.s, s.note, s.src = snd, note, src
        s.inc = snd.rate / rate * 2 ** (((note - snd.pitch) if snd.track else 0) / 12 + snd.tune / 12)
        s.erate = rate; s.end = snd.ls + 90 / snd.decay * s.inc * rate if snd.decay else math.inf
        s.pos, s.gain, s.env, s.step = 0.0, snd.gain * (vel / 127) ** 1.5, 1.0, 0.0
        s.style, s.held, s.sus, s.dead, s.last = snd.style, True, False, False, 0

    def release(s, rate, secs=.12):
        if s.held and s.style == "sustain_release":
            p = int(s.pos); fr = s.pos - p     # leave the loop and play the rest of the recording
            s.pos = float(frame_map(p, "forward", len(s.s.data) - 1, s.s.ls, s.s.le)) + fr; s.style = "oneshot"; s.held = False
            return
        s.held = False; s.step = min(s.step, -1 / (secs * rate))

    def add(s, out):
        n = len(out); d = s.s.data; N = len(d) - 1
        p = s.pos + s.inc * np.arange(n); i = np.floor(p).astype(np.int64); f = (p - i).astype(np.float32)[:, None]
        idx = frame_map(np.stack([i - 1, i, i + 1, i + 2]), s.style, N, s.s.ls, s.s.le)
        idx[0][i == 0] = idx[1][i == 0]
        y0, y1, y2, y3 = d[idx[0]], d[idx[1]], d[idx[2]], d[idx[3]]
        c1 = .5 * (y2 - y0); c2 = y0 - 2.5 * y1 + 2 * y2 - .5 * y3; c3 = .5 * (y3 - y0) + 1.5 * (y1 - y2)
        y = ((c3 * f + c2) * f + c1) * f + y1
        g = np.full(n, s.env, np.float32) if not s.step else np.clip(s.env + s.step * np.arange(1, n + 1), 0, 1).astype(np.float32)
        if s.pos == 0: k = min(n, 32); g[:k] *= np.linspace(0, 1, k, dtype=np.float32) if s.style in ONESHOT else 1
        if s.s.decay and p[-1] > s.s.ls: g = g * np.power(10, -s.s.decay / 20 * np.maximum(0, p - s.s.ls) / (s.inc * s.erate), dtype=np.float32)
        out += y * (g * s.gain)[:, None] * (np.array([min(1, 1 - s.s.pan), min(1, 1 + s.s.pan)], np.float32) if s.s.pan else 1)
        s.env = float(g[-1]) if not s.s.decay else max(0.0, min(1.0, s.env + s.step * n)); s.last = int(idx[1][-1]); s.pos += s.inc * n
        if s.last < 0 or s.pos > s.end or (s.step and s.env <= 0): s.dead = True


class Engine:
    def __init__(self, rate=48000):
        self.rate, self.volume, self.zones, self.kit, self.voices = rate, .7, [], [], []
        self.q: deque = deque(); self.pedal = False; self.peak = 0.0; self.clips = 0; self.cursor = -1; self.note = -1
        self.stream = None; self.error = ""; self.dropouts = 0; self.device = None; self.block = 512; self.active = 0

    # ---- any thread
    def set_zones(self, zones):    # [(lo, hi, lovel, hivel, Sound)]
        self.q.append(("zones", tuple(zones)))
    def set_kit(self, zones): self.q.append(("kit", tuple(zones)))      # what MIDI channel 10 plays; empty = same as the rest
    def on(self, note, vel=100, src="ui"): self.q.append(("on", int(note), int(vel), src))
    def off(self, note, src="ui"): self.q.append(("off", int(note), src))
    def sustain(self, down): self.q.append(("pedal", bool(down)))
    def release_source(self, src): self.q.append(("src", src))
    def stop(self): self.q.append(("stop", .05))
    def panic(self): self.q.append(("stop", .004))

    # ---- audio thread
    def _event(self, e):
        k = e[0]
        if k == "zones":
            for v in self.voices: v.step = min(v.step, -1 / (.03 * self.rate))
            self.zones = e[1]
        elif k == "kit": self.kit = e[1]
        elif k == "on":
            _, note, vel, src = e
            if vel <= 0: return self._event(("off", note, src))
            for v in self.voices:
                if v.note == note and not v.dead: v.held = False; v.step = min(v.step, -1 / (.02 * self.rate))
            hits = [s for lo, hi, lv, hv, s in (self.kit if src == "midi10" and self.kit else self.zones) if lo <= note <= hi and lv <= vel <= hv]; cut = {s.group for s in hits} - {0}
            for v in self.voices:
                if v.s.group in cut: v.held = False; v.step = min(v.step, -1 / (.01 * self.rate))
            for s in hits:
                self.voices.append(Voice(s, note, vel, self.rate, src))
            if len(self.voices) > MAX_VOICES: del self.voices[:len(self.voices) - MAX_VOICES]
            self.note = note
        elif k == "off":
            for v in self.voices:
                if v.note == e[1] and v.held and v.src == e[2] and not v.s.hold:
                    if self.pedal: v.sus = True
                    else: v.release(self.rate)
        elif k == "src":
            for v in self.voices:
                if v.src == e[1]: v.held = False; v.step = min(v.step, -1 / (.05 * self.rate))
        elif k == "pedal":
            self.pedal = e[1]
            if not e[1]:
                for v in self.voices:
                    if v.sus and v.held: v.release(self.rate)
                    v.sus = False
        elif k == "stop":
            self.pedal = False
            for v in self.voices: v.held = False; v.step = min(v.step, -1 / (e[1] * self.rate))

    def render(self, n):
        for _ in range(256):
            try: self._event(self.q.popleft())
            except IndexError: break
        out = np.zeros((n, 2), np.float32)
        for v in self.voices: v.add(out)
        self.voices = [v for v in self.voices if not v.dead]
        self.active = len(self.voices)
        self.cursor = self.voices[-1].last if self.voices else -1
        if not self.voices: self.note = -1
        out *= self.volume; pk = float(np.abs(out).max()) if n else 0.0
        self.peak = max(pk, self.peak * math.exp(-n / self.rate / .25))
        if pk > 1: self.clips += 1; np.clip(out, -1, 1, out)
        return out

    def _callback(self, out, frames, _t, status):
        if status: self.dropouts += 1
        try: out[:] = self.render(frames)
        except Exception as e: out.fill(0); self.voices = []; self.error = f"Playback error: {e!r}"

    # ---- device
    @staticmethod
    def devices():
        try:
            import sounddevice as sd
            api = sd.query_hostapis()
            return [(i, f"{d['name']}  ({api[d['hostapi']]['name']})") for i, d in enumerate(sd.query_devices())
                    if d["max_output_channels"] >= 2]
        except Exception: return []

    def start(self, device=None, block=512):
        self.close(); self.device, self.block, self.error = device, block, ""
        try:
            import sounddevice as sd
            info = sd.query_devices(device, "output"); self.rate = int(info["default_samplerate"])
            self.stream = sd.OutputStream(samplerate=self.rate, channels=2, dtype="float32", device=device,
                                          blocksize=block, latency=max(.02, 3 * block / self.rate), callback=self._callback)
            self.stream.start(); return True
        except Exception as e:
            self.stream = None; self.error = f"No audio output: {e}"; return False

    def close(self):
        if self.stream:
            try: self.stream.stop(); self.stream.close()
            except Exception: pass
        self.stream = None; self.voices = []


class MidiIn:
    """MIDI input: notes go to the engine, SysEx to the synthesizer link."""
    def __init__(self, engine, on_note=lambda *_: None, on_sysex=lambda m: None): self.e, self.port, self.name, self.cb, self.sysex = engine, None, "", on_note, on_sysex

    @staticmethod
    def ports():
        try:
            import rtmidi
            m = rtmidi.MidiIn(name="Holley Sound Builder"); p = m.get_ports(); m.delete(); return p
        except Exception: return []

    def open(self, name):
        self.close()
        import rtmidi
        m = rtmidi.MidiIn(name="Holley Sound Builder"); ports = m.get_ports()
        if name not in ports: m.delete(); raise OSError(f"MIDI input '{name}' is not connected")
        m.open_port(ports.index(name)); m.ignore_types(sysex=False, timing=True, active_sense=True); m.set_callback(self._msg); self.port, self.name = m, name

    def _msg(self, ev, _d=None): self.handle(ev[0])

    def handle(self, b):
        if b and b[0] == 0xF0: self.sysex(bytes(b)); return
        if len(b) < 3: return
        k = b[0] & 0xF0; src = "midi10" if b[0] & 15 == 9 else "midi"
        if k == 0x90 and b[2]: self.e.on(b[1], b[2], src); self.cb(b[1], True)
        elif k in (0x80, 0x90): self.e.off(b[1], src); self.cb(b[1], False)
        elif k == 0xB0 and b[1] == 64: self.e.sustain(b[2] >= 64)
        elif k == 0xB0 and b[1] in (120, 123): self.e.release_source(src)

    def close(self):
        if self.port: self.port.cancel_callback(); self.port.close_port(); self.port.delete()
        self.port, self.name = None, ""; self.e.release_source("midi"); self.e.release_source("midi10")


class MidiOut:
    """MIDI output. Opened only when the user picks a port in Settings."""
    def __init__(self): import threading; self.port, self.name, self.lock = None, "", threading.Lock()

    @staticmethod
    def ports():
        try:
            import rtmidi
            m = rtmidi.MidiOut(name="Holley Sound Builder"); p = m.get_ports(); m.delete(); return p
        except Exception: return []

    def open(self, name):
        self.close()
        import rtmidi
        m = rtmidi.MidiOut(name="Holley Sound Builder"); ports = m.get_ports()
        if name not in ports: m.delete(); raise OSError(f"MIDI output '{name}' is not connected")
        m.open_port(ports.index(name)); self.port, self.name = m, name

    def send(self, msg):
        with self.lock:
            if not self.port: raise OSError("No MIDI output is open")
            self.port.send_message(list(msg))

    def close(self):
        with self.lock:
            if self.port: self.port.close_port(); self.port.delete()
            self.port, self.name = None, ""
