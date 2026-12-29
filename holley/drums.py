"""Drum and percussion auto-mapping: one fixed key per instrument, following General MIDI (with the GS/GM2 extras) on channel 10."""
from __future__ import annotations
import re, uuid
from .piano import MARKS, strike_order

CHANNEL = 10
NAMES = {27: "High Q", 28: "Slap", 29: "Scratch push", 30: "Scratch pull", 31: "Sticks", 32: "Square click", 33: "Metronome click", 34: "Metronome bell",
         35: "Bass drum 2", 36: "Bass drum 1", 37: "Side stick", 38: "Snare 1", 39: "Hand clap", 40: "Snare 2", 41: "Low floor tom", 42: "Closed hi-hat", 43: "High floor tom", 44: "Pedal hi-hat", 45: "Low tom", 46: "Open hi-hat",
         47: "Low-mid tom", 48: "High-mid tom", 49: "Crash 1", 50: "High tom", 51: "Ride 1", 52: "China cymbal", 53: "Ride bell", 54: "Tambourine", 55: "Splash", 56: "Cowbell", 57: "Crash 2", 58: "Vibraslap", 59: "Ride 2",
         60: "High bongo", 61: "Low bongo", 62: "Mute conga", 63: "High conga", 64: "Low conga", 65: "High timbale", 66: "Low timbale", 67: "High agogo", 68: "Low agogo", 69: "Cabasa", 70: "Maracas", 71: "Short whistle", 72: "Long whistle",
         73: "Short guiro", 74: "Long guiro", 75: "Claves", 76: "High wood block", 77: "Low wood block", 78: "Mute cuica", 79: "Open cuica", 80: "Mute triangle", 81: "Open triangle", 82: "Shaker", 83: "Jingle bell", 84: "Bell tree", 85: "Castanets", 86: "Mute surdo", 87: "Open surdo"}
FREE = tuple(range(88, 99))                  # no standard drum here; the highest keys a Rhythm Set reaches
FIRST, LAST = 35, 98
MUTE = {42: 1, 44: 1, 46: 1, 80: 2, 81: 2, 71: 3, 72: 3, 73: 4, 74: 4, 78: 5, 79: 5, 86: 6, 87: 6}      # a new hit stops the ringing one
PAN = {42: 10, 44: 10, 46: 10, 49: -15, 57: 18, 51: 18, 59: 20, 53: 18, 55: -8, 52: 20, 50: 16, 48: 10, 47: 3, 45: -6, 43: -12, 41: -18, 60: 14, 61: 8, 62: -10, 63: -10, 64: -16, 65: 12, 66: 18, 67: -18, 68: -14, 69: 15, 70: 18, 76: 14, 77: 18, 80: -20, 81: -20, 82: 16, 54: 12, 56: -10}

_hi, _lo, _mute, _open = r"\b(hi|high|small|sm|quinto)\b", r"\b(lo|low|big|large|tumba)\b", r"\b(mute|muted|closed|damped|slap|short)\b", r"\b(open|long|ring|ringing)\b"
# (words that name the drum, [(extra words, keys)] tried in order; the last line has no extra words)
RULES = [
    (r"hi+t? ?hats?|\bhats?\b|\bhh\b|\b(ohh|chh|oh|ch|phh)\b", [(r"open|\bohh?\b|\bo hh\b", (46,)), (r"pedal|foot|\bphh\b", (44,)), (r"", (42,))]),
    (r"ride ?bell|bell of ride", [("", (53,))]), (r"cow ?bells?", [("", (56,))]), (r"bell ?tree|mark ?tree|wind ?chimes?|\bchimes?\b", [("", (84,))]),
    (r"side ?stick|cross ?stick|rim ?(shot|click)?s?\b", [("", (37,))]), (r"snares?|\b(sd|sn|snr)\b", [("", (38, 40))]),
    (r"kicks?|bass ?drums?|\b(bd|kd|kik)\b", [("", (36, 35))]), (r"claps?|\bcp\b", [("", (39,))]),
    (r"triangles?|triagles?|trianges?|\btri\b", [(_mute, (80,)), (_open, (81,)), ("", (81, 80))]),
    (r"congas?|\bquinto\b|\btumba\b", [(_mute, (62,)), (_lo, (64,)), (_hi, (63,)), (_open, (63, 64)), ("", (63, 64, 62))]), (r"bongos?", [(_lo, (61,)), (_hi, (60,)), ("", (60, 61))]),
    (r"timbales?", [(_lo, (66,)), (_hi, (65,)), ("", (65, 66))]), (r"agogos?", [(_lo, (68,)), (_hi, (67,)), ("", (67, 68))]),
    (r"wood ?blocks?|\bwb\b", [(_lo, (77,)), (_hi, (76,)), ("", (76, 77))]), (r"cuicas?", [(_mute, (78,)), (_open, (79,)), ("", (79, 78))]), (r"surdos?", [(_mute, (86,)), (_open, (87,)), ("", (87, 86))]),
    (r"guiros?", [(_mute, (73,)), (_open, (74,)), ("", (74, 73))]), (r"whistles?", [(_mute, (71,)), (_open, (72,)), ("", (71, 72))]),
    (r"shakers?|egg", [("", (82,))]), (r"maracas?", [("", (70,))]), (r"cabasas?|afuche", [("", (69,))]), (r"tambourines?|\btamb?\b", [("", (54,))]), (r"claves?", [("", (75,))]), (r"castanets?", [("", (85,))]), (r"vibra ?slaps?", [("", (58,))]),
    (r"china|chinese", [("", (52,))]), (r"splash", [("", (55,))]), (r"rides?|\brd\b", [("", (51, 59))]), (r"crash(es)?|cymbals?|\b(cr|cy|cym)\b", [("", (49, 57))]),
    (r"\btoms?\b|\btom(?=\d)", [(r"(low|lo) floor", (41,)), (r"(high|hi) floor", (43,)), (r"floor", (43, 41)), (r"(high|hi) mid", (48,)), (r"(low|lo) mid", (47,)), (r"\bmid\b", (47, 48)), (_hi, (50, 48)), (_lo, (45, 43, 41)), ("", ())]),
    (r"metronome", [("bell", (34,)), ("", (33,))]), (r"scratch", [("pull", (30,)), ("", (29, 30))]), (r"high ?q\b", [("", (27,))]), (r"\bsticks?\b", [("", (31,))]),
    (r"(jingle|sleigh|hand) ?bells?|\bbells?\b", [("", (83, 84))]),
]
TOMS = {1: (47,), 2: (48, 43), 3: (50, 47, 43), 4: (50, 47, 45, 41), 5: (50, 48, 47, 45, 41), 6: (50, 48, 47, 45, 43, 41)}


def words(name):
    s = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", name); return " ".join(re.split(r"[^a-z0-9]+", s.lower())).strip()


def recognise(name):
    """-> (rule number, keys to try in order) or None"""
    w = words(name)
    for n, (pat, sub) in enumerate(RULES):
        if re.search(pat, w):
            for extra, keys in sub:
                if not extra or re.search(extra, w): return n, keys
    return None


def _base(name): return " ".join(x for x in re.sub(r"\b(v|vel|velocity) ?\d+\b", "", words(name)).split() if x not in MARKS)
def _marked(name): return bool(re.search(r"\b(v|vel|velocity) ?\d+\b", words(name)) or any(x in MARKS for x in words(name).split()))


def number(name):
    """"Snare" before "Snare 2" before "Snare 10"."""
    w = words(_base(name)); m = re.search(r"\d+", w); return int(m[0]) if m else 0, w


def assign(assets, taken=()):
    """-> list of kits, each {key: [assets, softest first]}, and the names that were not recognised.
    A further take of the same drum goes on the same key of the next kit, so every kit is laid out alike."""
    takes = {}
    for a in assets: takes.setdefault(_base(a.name) if _marked(a.name) else ("", a.id), []).append(a)
    G = [strike_order(g) for g in takes.values()]; kits = [{k: None for k in taken}]; lost = []; fam = {}
    for g in G:
        r = recognise(g[0].name)
        if r: fam.setdefault(r, []).append(g)
        else: lost.append(g)
    def put(g, keys):
        for n in range(200):
            if n == len(kits): kits.append({})
            for k in keys:
                if k not in kits[n]: kits[n][k] = g; return
    # sounds whose names say exactly which one they are go first; "Conga 1, Conga 2" take the keys that are left
    order = lambda q: (len(q[0][1]) != 1, q[0][0])
    for (n, keys), L in sorted(fam.items(), key=order):
        f = [g[-1].analysis.get("pitch", {}).get("f0") for g in L]
        L = [g for _, g in sorted(zip(f, L), key=lambda q: -q[0])] if len(L) > 1 and None not in f and max(f) > 1.06 * min(f) and (not keys or keys[0] in (60, 63, 65, 67, 76)) else sorted(L, key=lambda g: number(g[-1].name))
        if not keys:                            # plain toms: spread high to low
            for i in range(0, len(L), 6):
                for g, k in zip(L[i:i + 6], TOMS[len(L[i:i + 6])]): put(g, (k,))
        else: [put(g, keys) for g in L]
    for g in lost: put(g, FREE)
    return [{k: v for k, v in q.items() if v} for q in kits], [g[-1].name for g in lost]


def zones(kit):
    from .project import Zone
    out = []
    for k, g in sorted(kit.items()):
        s = 127 / len(g); out += [Zone(a.id, k, k, round(j * s) + 1, round((j + 1) * s), mute=MUTE.get(k, 0), pan=PAN.get(k, 0)) for j, a in enumerate(g)]
    return out


def setup(p, ids, name):
    """-> dict(instruments, unknown). Drum sounds become one-shots unless their loop was set by hand."""
    from .project import Instrument
    kits, lost = assign([p.assets[i] for i in ids]); return dict(instruments=[Instrument(uuid.uuid4().hex[:12], name + (f" {chr(65 + n)}" if n else ""), zones(q), True, rhythm=True) for n, q in enumerate(kits) if q], unknown=lost)


def top_layers(ins):
    """One zone per key, the hardest hit: a card wave or a Rhythm Set key cannot switch by velocity."""
    best = {}
    for z in ins.zones:
        if z.lo not in best or z.hivel > best[z.lo].hivel: best[z.lo] = z
    return [best[k] for k in sorted(best)]
