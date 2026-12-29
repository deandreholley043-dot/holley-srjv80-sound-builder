"""Talk to a JV/XP synthesizer: identify, read, send to the temporary area, back up, and protected writes.

Transport-agnostic: `send` transmits one complete message, and incoming SysEx is passed to feed().
USER memory is written only by write_user(), which needs confirmed=True and a verified backup first.
"""
from __future__ import annotations
import os, queue, threading, time
from pathlib import Path
from ..patch import rhythm, syx
from ..patch.params import COMMON, TONE, N_COMMON
from ..patch.profiles import PROFILES, identify

GAP = 0.04            # Roland asks for at least 20 ms between packets
BYTES_PER_SECOND = 3125


class LinkError(RuntimeError): pass


def _units(params, n, extra=()):
    """Byte groups that must travel together: two-byte values, the name, the effect block."""
    u = [(p.at, 2 if p.two else 1) for p in params] + list(extra); have = {a + i for a, k in u for i in range(k)}
    return sorted(u + [(i, 1) for i in range(n) if i not in have])
_UC, _UT = _units([p for p in COMMON if p.key != "efx_type"], 74, [(0, 12), (0x0C, 13)]), _units(TONE, 129)


class Link:
    def __init__(self, send, profile="xp30", device=17, sleep=time.sleep, clock=time.monotonic, timeout=1.5):
        self._send, self.sleep, self.clock, self.timeout = send, sleep, clock, timeout; self.rx: queue.Queue = queue.Queue(); self.lock = threading.RLock(); self._next = 0.0
        self.set(profile, device); self._mirror = None; self._want = None; self._ev = threading.Event(); self._thread = None; self.on_error = lambda t: None

    def set(self, profile, device): self.profile = PROFILES[profile]; self.device = self.profile.device or device; self._mirror = None
    def feed(self, msg): self.rx.put(bytes(msg))
    def _need(self):
        if not self.profile.editable: raise LinkError(self.profile.note)

    def tx(self, m):
        with self.lock:
            w = self._next - self.clock()
            if w > 0: self.sleep(w)
            self._send(bytes(m)); self._next = self.clock() + len(m) / BYTES_PER_SECOND + GAP
    def _get(self, until):
        while True:
            left = until - self.clock()
            if left <= 0: return None
            try: return self.rx.get(timeout=min(left, .05))
            except queue.Empty: self.sleep(0)
    def _drain(self):
        while not self.rx.empty(): self.rx.get_nowait()

    # ---- reading
    def identify(self):
        with self.lock:
            self._drain(); self.tx(syx.IDENTITY); until = self.clock() + self.timeout
            while (m := self._get(until)) is not None:
                r = identify(m)
                if r: return r
        raise LinkError("No answer. Check both MIDI cables, and the MIDI input and output chosen in Settings.")

    def request(self, addr, size):
        """One RQ1, answered by one or more DT1 packets. Retries once."""
        with self.lock:
            for attempt in (0, 1):
                self._drain(); self.tx(syx.rq1(addr, size, self.device)); base = syx.linear(addr); got = [None] * size; until = self.clock() + self.timeout
                while None in got:
                    m = self._get(until)
                    if m is None: break
                    try: hit = syx.parse(m, self.device)
                    except syx.SyxError: break                    # damaged on the way: ask again
                    if hit:
                        for i, b in enumerate(hit[1]):
                            if 0 <= hit[0] - base + i < size: got[hit[0] - base + i] = b
                        until = self.clock() + self.timeout
                if None not in got: return got
        raise LinkError("The synthesizer did not send the data. Check SYSTEM/MIDI: Rx.Exc must be ON and the device ID must match.")

    def read_patch(self, where=syx.TEMP):
        self._need(); d = [self.request(a, n) for a, n in syx.blocks(where, self.profile.common)]; return d[0] + [0] * (N_COMMON - len(d[0])), d[1:]

    def backup(self, path, first=1, last=128, progress=lambda i, n: True):
        """Read USER patches, write them to a SYX file, and check the file."""
        self._need(); want = {}
        if not 1 <= first <= last <= 128: raise LinkError("USER patches are 1-128")
        for i, n in enumerate(range(first - 1, last)):
            if not progress(i, last - first + 1): raise InterruptedError("Cancelled")
            want[0x11, n] = self.read_patch(syx.user(n))
        blob = b"".join(syx.patch_messages(c, t, syx.user(n), self.device, self.profile.common) for (_, n), (c, t) in want.items())
        if os.path.exists(path): raise LinkError("That backup file already exists. Backups are never replaced.")
        tmp = f"{path}.part"; Path(tmp).write_bytes(blob)
        if syx.read(Path(tmp).read_bytes()) != want: os.remove(tmp); raise LinkError("The backup file did not read back correctly")
        os.replace(tmp, path); return want

    # ---- writing
    def send_temp(self, common, tones):
        """Hear a patch now. Nothing is stored on the synthesizer."""
        self._need()
        with self.lock:
            for m in syx.patch_packets(common, tones, syx.TEMP, self.device, self.profile.common): self.tx(m)
            self._mirror = (list(common), [list(t) for t in tones])

    def write_user(self, items, first, backup_path, confirmed=False, progress=lambda i, n: True):
        """items: [(common, tones)] to USER `first`... Backs up what is there, writes, then reads back."""
        self._need(); n = len(items)
        if confirmed is not True: raise LinkError("Writing to USER memory needs your confirmation")
        if not items or first < 1 or first + n - 1 > 128: raise LinkError("Those patches do not fit in USER 001-128")
        size = self.profile.common; norm = lambda c, t: (list(c[:size]), [list(x) for x in t])
        old = self.backup(backup_path, first, first + n - 1, lambda i, k: progress(i, 3 * n)); bad, kept = [], 0
        for i, (c, t) in enumerate(items):               # past this point a cancel would leave a half-written bank
            progress(n + i, 3 * n)
            for m in syx.patch_packets(c, t, syx.user(first - 1 + i), self.device, size): self.tx(m)
        for i, (c, t) in enumerate(items):
            progress(2 * n + i, 3 * n); now = norm(*self.read_patch(syx.user(first - 1 + i)))
            if now != norm(c, t): bad.append(first + i); kept += now == norm(*old[0x11, first - 1 + i])
        if bad and kept == len(bad) == n: raise LinkError(f"The synthesizer kept its old patches. On the XP-30, turn Exclusive Protect OFF (UTILITY, PROTECT) and try again. Backup: {backup_path}")
        if bad: raise LinkError(f"USER {', '.join(f'{b:03d}' for b in bad[:8])} did not read back correctly. Your old patches are safe in {backup_path}")
        return backup_path

    # ---- Rhythm Sets
    def _kit(self):
        self._need()
        if not self.profile.rhythm: raise LinkError(f"The Rhythm Set layout of the {self.profile.name} is not confirmed, so the app will not send one to it.")
    def read_rhythm(self, where=rhythm.TEMP, progress=lambda i, n: True):
        self._kit(); out = []
        for i, (a, n) in enumerate(rhythm.blocks(where)):
            if not progress(i, 65): raise InterruptedError("Cancelled")
            out.append(self.request(a, n))
        return out[0], dict(zip(rhythm.KEYS, out[1:]))
    def send_rhythm(self, common, notes):
        """To the temporary area of Part 10. Nothing is stored."""
        self._kit()
        with self.lock:
            for m in rhythm.packets(common, notes, rhythm.TEMP, self.device): self.tx(m)
    def write_rhythm(self, common, notes, slot, backup_path, confirmed=False, progress=lambda i, n: True):
        """USER rhythm set 1 or 2: verified backup, write, read back."""
        self._kit(); w = rhythm.user(slot)
        if confirmed is not True: raise LinkError("Writing to USER memory needs your confirmation")
        if rhythm.problems(common, notes): raise LinkError("The drum kit has invalid values")
        old = self.read_rhythm(w, lambda i, n: progress(i, 3 * n))
        if os.path.exists(backup_path): raise LinkError("That backup file already exists. Backups are never replaced.")
        Path(backup_path).write_bytes(b"".join(rhythm.packets(*old, w, self.device)))
        if rhythm.read(Path(backup_path).read_bytes()) != {w: old}: raise LinkError("The backup file did not read back correctly")
        for i, m in enumerate(rhythm.packets(common, notes, w, self.device)): progress(65 + i, 195); self.tx(m)
        now = self.read_rhythm(w, lambda i, n: progress(130 + i, 195) or True); want = (list(common), {k: list(v) for k, v in notes.items()})
        if now == old and old != want: raise LinkError(f"The synthesizer kept its old rhythm set. On the XP-30, turn Exclusive Protect OFF (UTILITY, PROTECT) and try again. Backup: {backup_path}")
        if now != want: raise LinkError(f"The rhythm set did not read back correctly. Your old one is safe in {backup_path}")
        return backup_path

    # ---- live editing: send only what changed, newest state wins
    def changes(self, common, tones):
        old = self._mirror; size = self.profile.common; out = []
        for k, ((addr, n), new, units) in enumerate(zip(syx.blocks(syx.TEMP, size), [common, *tones], [_UC] + [_UT] * 4)):
            prev = ([old[0]] + old[1])[k]; runs = []
            for a, w in units:
                if a + w > n or list(new[a:a + w]) == list(prev[a:a + w]): continue
                if runs and runs[-1][1] == a: runs[-1][1] = a + w
                else: runs.append([a, a + w])
            for a, b in runs: out += syx.packets(syx.address(syx.linear(addr) + a), new[a:b], self.device)
        return out

    def live(self, common, tones):
        """Queue the current patch for the temporary area. Returns at once."""
        self._need(); self._want = (list(common), [list(t) for t in tones]); self._ev.set()
        if not self._thread or not self._thread.is_alive(): self._thread = threading.Thread(target=self._loop, daemon=True); self._thread.start()
    def flush(self):
        w, self._want = self._want, None
        if not w: return
        with self.lock:
            if self._mirror is None: self.send_temp(*w); return
            for m in self.changes(*w): self.tx(m)
            self._mirror = w
    def _loop(self):
        while True:
            self._ev.wait(); self._ev.clear()
            try: self.flush()
            except Exception as e: self._mirror = None; self.on_error(str(e))
    def forget(self): self._mirror = None; self._want = None

    def note(self, key, vel, channel=1): self._send(bytes([(0x90 if vel else 0x80) | (channel - 1), key, vel or 64]))      # notes skip the SysEx queue
    def silence(self, channel=1):
        for c in (64, 123, 120): self._send(bytes([0xB0 | (channel - 1), c, 0]))
