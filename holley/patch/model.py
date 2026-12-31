"""Editable patches and templates that turn card instruments into starting points."""
from __future__ import annotations
from dataclasses import dataclass, field
import uuid
from . import efx
from .params import C, T, N_COMMON, N_TONE, blank_common, blank_tone, get, put, name_bytes

BUILT_IN = {9: "Session (built in, XP-A)", 2: "Orchestral (built in, XP-B)", 11: "Techno (built in, XP-C)"}
OFFICIAL = set(range(1, 20)) | {97, 98, 99}


@dataclass
class Patch:
    id: str
    common: list = field(default_factory=blank_common)
    tones: list = field(default_factory=lambda: [blank_tone() for _ in range(4)])
    links: list = field(default_factory=lambda: [None] * 4)      # per tone: [instrument id, velocity layer] or None

    @property
    def name(self): return bytes(self.common[:12]).decode("ascii", "replace").rstrip()
    @name.setter
    def name(self, s): self.common[:12] = name_bytes(s)
    def c(self, k): return get(self.common, C[k])
    def t(self, i, k): return get(self.tones[i], T[k])
    def set(self, **k):
        for a, v in k.items():
            put(self.common, C[a], v)
            if a == "efx_type": self.common[0x0D:0x19] = efx.defaults(self.common[0x0C])
    def tone(self, i, **k):
        for a, v in k.items(): put(self.tones[i], T[a], v)

    @classmethod
    def new(cls, name="New patch"): p = cls(uuid.uuid4().hex[:12]); p.name = name; return p
    @classmethod
    def from_dict(cls, d):
        p = cls(str(d["id"]), [int(x) for x in d["common"]], [[int(x) for x in t] for t in d["tones"]], [list(l) if l else None for l in d["links"]])
        if len(p.common) != N_COMMON or [len(t) for t in p.tones] != [N_TONE] * 4 or len(p.links) != 4: raise ValueError("bad patch data")
        return p


# common settings, tone settings. No added fade-in: a recording brings its own attack. Starting points by ear and convention, not factory data.
TEMPLATES = {
    "strings": (dict(efx_type=10, rev_type=4, rev_time=80), dict(out=1, aenv_t1=0, aenv_t4=60, aenv_vel=60, cutoff=112, cho_send=40, rev_send=60)),
    "bell": (dict(rev_type=5, rev_time=70), dict(aenv_t4=95, rev_send=45, aenv_vel=75)),
    "wind": (dict(rev_type=5, rev_time=75), dict(aenv_t1=0, aenv_t4=45, rev_send=55, cutoff=118, cho_send=20)),
    "organ": (dict(efx_type=7, rev_type=1), dict(out=1, aenv_vel=50, aenv_t4=8, rev_send=25)),
    "lead": (dict(efx_type=16, rev_type=2), dict(out=0, aenv_t4=25, rev_send=35, cutoff=115, fenv_depth=73)),
    "bass": (dict(efx_type=8, rev_type=0, rev_time=40, bend_down=12), dict(out=1, aenv_t4=15, aenv_vel=75, cutoff=100, fenv_depth=78, fenv_vel=75, rev_send=5)),
    "piano": (dict(rev_type=4, rev_time=65), dict(aenv_vel=85, aenv_t4=30, cutoff=110, fenv_depth=73, fenv_vel=80, rev_send=35, cho_send=12)),
    "struck": (dict(rev_type=4, rev_time=65), dict(aenv_vel=85, aenv_t4=30, cutoff=110, fenv_depth=73, fenv_vel=80, rev_send=35, cho_send=12)),
    "single_cycle": (dict(rev_type=2), dict(aenv_t4=25, cutoff=95, reso=20, fenv_depth=88, rev_send=30)),
    "noise": (dict(rev_type=5, rev_time=85), dict(aenv_t1=50, aenv_t4=70, rev_send=60)),
    "drum": (dict(rev_type=0, rev_time=45), dict(aenv_vel=90, aenv_t4=100, rev_send=18)),
}


def kind_of(p, ins):
    k = [p.assets[z.asset].sound_kind for z in ins.zones if z.asset in p.assets]; return "drum" if ins.drum else max(set(k), key=k.count) if k else "lead"


def from_instrument(p, ins, number):
    """One patch per instrument: each velocity layer gets its own tone (first four), or a left and right pair."""
    from ..card.build import card_layers, card_waves
    q = Patch.new(ins.card_name or ins.name); com, ton = TEMPLATES[kind_of(p, ins)]; q.set(**com)
    L = card_layers(ins)
    for i, (key, lo, hi, _, side, _) in enumerate(card_waves(ins)[:4]):
        q.tone(i, on=1, group=2, group_id=number, vel_lo=lo, vel_hi=hi, **ton); q.links[i] = [ins.id, key]
        if side: q.tone(i, tone_pan=0 if side == "left" else 127, out=0)      # straight to the mix: an insert effect can merge the sides
    if any(p.assets[z.asset].recipe.tail for z in ins.zones if z.asset in p.assets): fade_out(q)
    return q, len(L)


def fade_out(q):
    """A piano loop holds its level, so the level envelope has to bring it down. Times are starting points: Roland does
    not publish them in seconds."""
    for i in range(4):
        if q.tones[i][0]: q.tone(i, aenv_t1=0, aenv_l1=127, aenv_t2=60, aenv_l2=115, aenv_t3=100, aenv_l3=0, aenv_t4=30)


SPLITS = {2: (1, 80), 3: (1, 51, 96), 4: (1, 41, 76, 106)}


def partner(q, t):
    """The tone holding the other side of a stereo wave, if any."""
    from ..stereo import RIGHT
    l = q.links[t]; want = l and [l[0], l[1] - RIGHT if l[1] >= RIGHT else l[1] + RIGHT]; return next((i for i in range(4) if want and q.links[i] == want and q.tones[i][0]), None)


def make_layers(q, t, n):
    """Spread tone t over n tones by velocity: the same wave, darker and quieter when played softly."""
    m = partner(q, t)
    if m is not None:                    # a stereo pair: two strengths of two sides fill the patch
        a, b = sorted((t, m), key=lambda i: q.links[i][1]); S = [(list(q.tones[i]), list(q.links[i])) for i in (a, b)]; lo = SPLITS[2]; top, lev = get(S[0][0], T["cutoff"]), get(S[0][0], T["tone_level"])
        for i in range(4):
            k = 1 - i // 2; q.tones[i], q.links[i] = list(S[i % 2][0]), list(S[i % 2][1])
            q.tone(i, on=1, vel_lo=lo[1 - k], vel_hi=127 if not k else lo[1] - 1, filter=1, cutoff=max(30, round(max(top, 100) - 45 * k)), cutoff_kf=8, tone_level=max(1, round(lev - 18 * k)))
        return 2
    lo = SPLITS[n]; src, link = list(q.tones[t]), q.links[t]; top = get(src, T["cutoff"]); lev = get(src, T["tone_level"])
    for i in range(4):
        if i >= n: q.tone(i, on=0); continue
        k = (n - 1 - i) / (n - 1); q.tones[i] = list(src); q.links[i] = list(link) if link else None
        q.tone(i, on=1, vel_lo=lo[i], vel_hi=lo[i + 1] - 1 if i + 1 < n else 127, filter=1, cutoff=max(30, round(max(top, 100) - 45 * k)), cutoff_kf=8, tone_level=max(1, round(lev - 18 * k)))
    return n


def resolve(patch: Patch, use, number):
    """Fill in wave numbers from the finished card. -> (common, tones, problems)"""
    where = {(u["id"], u["layer"]): n for n, u in enumerate(use)}; tones = [list(t) for t in patch.tones]; bad = []
    for i, l in enumerate(patch.links):
        if not l: continue
        n = where.get((l[0], l[1]))
        if n is None:
            if tones[i][0]: bad.append(f"tone {i + 1} uses a wave that is no longer on the card")
            continue
        put(tones[i], T["group"], 2); put(tones[i], T["group_id"], number); put(tones[i], T["wave"], n)
    return list(patch.common), tones, bad
