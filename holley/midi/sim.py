"""A stand-in XP-30 that follows the rules in Roland's manual strictly. For tests; it proves nothing about real hardware."""
from __future__ import annotations
from ..patch import rhythm, syx
from ..patch.params import blank_common, blank_tone


class Clock:
    """Virtual time, so pacing can be tested without waiting."""
    def __init__(self): self.t = 100.0
    def now(self): return self.t
    def sleep(self, s): self.t += max(s, .001)


class SimXP30:
    def __init__(self, clock=None, device=17, common=74, split=True):
        self.clock, self.device, self.common, self.split = clock, device, common, split; self.exclusive_protect = self.rx_exc_off = self.dead = False; self.corrupt = 0
        self.mem, self.log, self.errors, self.notes = {}, [], [], []; self.free_at = 0; self.reply = lambda m: None
        self.sizes = {}
        for w, name in [(syx.TEMP, "Temp Patch")] + [(syx.user(i), f"Factory {i + 1:03d}") for i in range(128)]:
            for (a, n), d in zip(syx.blocks(w, common), [blank_common(name)] + [blank_tone() for _ in range(4)]):
                self.sizes[syx.linear(a)] = n
                for i, b in enumerate(d[:n]): self.mem[syx.linear(a) + i] = b

        for w in (rhythm.TEMP, rhythm.user(1), rhythm.user(2)):
            for (a, n), d in zip(rhythm.blocks(w), [list(b"Factory kit ")] + [list(rhythm.BLANK) for _ in rhythm.KEYS]):
                self.sizes[syx.linear(a)] = n; self.mem.update({syx.linear(a) + i: b for i, b in enumerate(d)})

    def rhythm(self, w): d = [[self.mem[syx.linear(a) + i] for i in range(n)] for a, n in rhythm.blocks(w)]; return d[0], dict(zip(rhythm.KEYS, d[1:]))
    def patch(self, w): d = [[self.mem[syx.linear(a) + i] for i in range(n)] for a, n in syx.blocks(w, self.common)]; return d[0], d[1:]

    def receive(self, m):
        if self.dead: return
        if m[0] != 0xF0: self.notes.append(m); return
        self.log.append(m); now = self.clock.now() if self.clock else 0
        if self.clock and now < self.free_at - 1e-9: self.errors.append("message sent too soon"); return
        self.free_at = now + len(m) / 3125 + .02
        if m == syx.IDENTITY: self.reply(bytes([0xF0, 0x7E, self.device - 1, 6, 2, 0x41, 0x6A, 0, 4, 0, 0, 1, 0, 0, 0xF7])); return
        if self.rx_exc_off or m[1] != 0x41 or m[2] != self.device - 1 or m[3] != 0x6A: return
        if sum(m[5:-1]) % 128: self.errors.append("checksum"); return
        a = syx.linear(m[5:9])
        if m[4] == 0x11:
            n = syx.linear(m[9:13])
            if self.sizes.get(a) != n: self.errors.append("request with wrong address or size"); return
            d = [self.mem[a + i] for i in range(n)]; step = 128 if self.split else n
            for i in range(0, n, step):
                r = bytearray(syx._message(0x12, syx.address(a + i), d[i:i + step], self.device))
                if self.corrupt: self.corrupt -= 1; r[9] ^= 1
                self.reply(bytes(r))
        elif m[4] == 0x12:
            d = m[9:-2]
            if len(d) > 128: self.errors.append("packet over 128 bytes"); return
            if any(a + i not in self.mem for i in range(len(d))): self.errors.append(f"unknown address {a:X}"); return
            if a >= syx.linear((0x10, 0, 0, 0)) and self.exclusive_protect: return
            for i, b in enumerate(d): self.mem[a + i] = b


def pair(**k):
    """-> (link, sim, clock) wired together in virtual time."""
    from .link import Link
    c = Clock(); s = SimXP30(c, **k); l = Link(s.receive, "xp30" if k.get("common", 74) == 74 else {73: "xp5080", 72: "jv1080"}[k["common"]], k.get("device", 17), c.sleep, c.now); s.reply = l.feed; l._get_real = l._get
    def get(until):                       # answers arrive at once in the simulation
        if l.rx.empty(): c.t = max(c.t, until); return None
        return l.rx.get_nowait()
    l._get = get; return l, s, c
