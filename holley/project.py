"""Project folder: project.json + originals/<sha256>.wav (never modified)."""
from __future__ import annotations
import hashlib, json, os, re, shutil, threading, uuid
from collections import OrderedDict
from dataclasses import dataclass, field, asdict, fields, replace
from datetime import datetime, timezone
from pathlib import Path
from . import __version__, DSP_VERSION
from .wavio import read_wav
from . import fx as rack
from .recipe import Recipe, render, publish_audio, out_rate, rendered_frames
from .loopstyles import STYLES
from .analysis import analyze, levels
from . import sfz, smartloop, padloop, pianoloop
from .piano import named_note, rings_on, strike_order
from .patch.model import Patch
from .patch.params import problems as patch_problems
from .patch.profiles import PROFILES
from .wavio import write_wav

SCHEMA = 1
BACKUPS = 5


class ProjectError(ValueError): pass


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def safe_name(s: str, limit=48) -> str:
    """Valid on Windows too: no special characters, no trailing dot or space, short enough for its 260-character paths."""
    s = re.sub(r"[^\w .()#+-]", "_", s).strip(" .")[:limit].rstrip(" .") or "Untitled"
    return "_" + s if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", s.split(".")[0]) else s


@dataclass
class Asset:
    id: str
    name: str
    sha256: str
    rate: int
    channels: int
    bits: int
    fmt: str
    frames: int
    data_bytes: int
    source_path: str = ""
    imported: str = ""
    rights: str = ""
    category: str = ""
    favorite: bool = False
    warnings: list = field(default_factory=list)
    analysis: dict = field(default_factory=dict)
    kind: str = ""                 # user override of the detected sound type
    loop_state: str = "none"       # none | passed | review | manual | locked
    recipe: Recipe = field(default_factory=Recipe)
    half_rate: bool = False        # on the card only: stored at 16 kHz to use half the space
    rating: str = ""               # how it sounds to the user, see feedback.RATINGS
    note: str = ""
    layer: dict = field(default_factory=dict)      # how a combined sound was made; empty for imports

    @property
    def sound_kind(self): return self.kind or self.analysis.get("kind", {}).get("kind", "lead")
    @property
    def seconds(self): return self.frames / self.rate


@dataclass
class Zone:
    asset: str
    lo: int
    hi: int
    lovel: int = 1
    hivel: int = 127
    # used by drum kits only
    level: int = 100
    pan: int = 0                 # -64 left to 63 right
    tune: float = 0.0            # semitones
    mute: int = 0                # sounds in the same group cut each other off; 0 = none
    reverb: int = 20             # the synth's own reverb, never recorded


@dataclass
class Instrument:
    id: str
    name: str
    zones: list = field(default_factory=list)
    drum: bool = False
    on_card: bool = True
    rhythm: bool = False         # drum kit on fixed keys: one card wave per drum, played by a Rhythm Set on channel 10
    bright: bool = True          # Rhythm Set: the synth's filter opens as you hit harder
    stereo: bool = False         # left and right as two card waves, played by two tones
    card_name: str = ""          # up to 12 characters; empty = use the name


def _make(cls, d):
    names = {f.name for f in fields(cls)}; return cls(**{k: v for k, v in d.items() if k in names})


class Project:
    def __init__(self, folder):
        self.folder = Path(folder); self.name = self.folder.name.removesuffix(".holley")
        self.assets: OrderedDict[str, Asset] = OrderedDict(); self.instruments: OrderedDict[str, Instrument] = OrderedDict()
        self.patches: OrderedDict[str, Patch] = OrderedDict(); self.wav_files: dict = {}
        self.settings = dict(keyboard=True, a4=440.0, card_number=100, card_slot="D", device_id=17, profile="xp30", fx_all=True)
        self._cache: OrderedDict = OrderedDict(); self._lock = threading.RLock()

    # ---- storage
    @classmethod
    def create(cls, folder):
        p = cls(folder)
        if (p.folder / "project.json").exists(): raise ProjectError("A project already exists in that folder")
        (p.folder / "originals").mkdir(parents=True, exist_ok=True); p.save(); return p

    @classmethod
    def open(cls, folder):
        p = cls(folder); f = p.folder / "project.json"
        if not f.exists(): raise ProjectError("No project.json in that folder")
        try: d = json.loads(f.read_text("utf-8"))
        except ValueError as e: raise ProjectError(f"project.json is damaged ({e}). Earlier versions are in 'history'.")
        if d.get("schema", 0) > SCHEMA: raise ProjectError("This project was made by a newer version of the app")
        try:
            for a in d["assets"]:
                a = dict(a); a["recipe"] = Recipe.from_dict(a["recipe"]); x = _make(Asset, a)
                if not re.fullmatch(r"[0-9a-f]{64}", x.sha256): raise ValueError("bad file hash")
                r = x.recipe; m = rendered_frames(r, x.frames, x.rate)
                if not 0 <= r.trim_start < (r.trim_end or x.frames) <= x.frames: raise ValueError("bad trim")
                if not 0 <= r.loop_start <= r.loop_end <= m: raise ValueError("bad loop")
                p.assets[x.id] = x
            for i in d["instruments"]:
                i = dict(i); i["zones"] = [_make(Zone, z) for z in i["zones"] if z["asset"] in p.assets]
                x = _make(Instrument, i); p.instruments[x.id] = x
                if any(not (0 <= z.level <= 127 and -64 <= z.pan <= 63 and -24 <= z.tune <= 24 and 0 <= z.mute <= 31 and 0 <= z.reverb <= 127) for z in x.zones): raise ValueError("bad drum settings")
            for q in d.get("patches", []):
                x = Patch.from_dict(q)
                if patch_problems(x.common, x.tones): raise ValueError("bad patch: " + patch_problems(x.common, x.tones)[0])
                p.patches[x.id] = x
            for h, rel in d.get("wav_files", {}).items():      # exported packages keep originals under readable names
                f = (p.folder / rel).resolve()
                if re.fullmatch(r"[0-9a-f]{64}", h) and f.is_relative_to(p.folder.resolve()): p.wav_files[h] = rel
            p.name = str(d.get("name") or p.name) if p.wav_files else p.name
            p.settings.update(d.get("settings", {}))
            if "fx_all" not in d.get("settings", {}): p.settings["fx_all"] = not any(p.odd_effects(i) for i in p.instruments.values())      # an older project with different racks on purpose keeps them
            if not 1 <= int(p.settings["card_number"]) <= 127 or p.settings["profile"] not in PROFILES or p.settings["card_slot"] not in tuple("ABCDEFGH") or not 1 <= int(p.settings["device_id"]) <= 32: raise ValueError("bad card settings")
        except (KeyError, TypeError, ValueError) as e: raise ProjectError(f"project.json is damaged: {e}")
        return p

    def to_dict(self):
        return dict(schema=SCHEMA, app=__version__, dsp=DSP_VERSION, name=self.name, settings=self.settings,
                    assets=[asdict(a) for a in self.assets.values()], instruments=[asdict(i) for i in self.instruments.values()],
                    patches=[asdict(q) for q in self.patches.values()], wav_files=self.wav_files)

    def save(self):
        with self._lock:
            f = self.folder / "project.json"; d = self.to_dict()
            text = json.dumps(d, indent=1)
            if f.exists() and f.read_text("utf-8") == text: return
            tmp = f.with_suffix(".part"); tmp.write_text(text, "utf-8"); os.replace(tmp, f)

    def snapshot(self):
        """Keep the last few saved versions (called when a project is opened)."""
        h = self.folder / "history"; h.mkdir(exist_ok=True)
        t = datetime.now().strftime("%Y%m%d-%H%M%S"); shutil.copy2(self.folder / "project.json", h / f"project-{t}.json")
        for old in sorted(h.glob("project-*.json"))[:-BACKUPS]: old.unlink()

    def copy_to(self, folder):
        folder = Path(folder)
        if folder.exists() and any(folder.iterdir()): raise ProjectError("That folder is not empty")
        self.save(); shutil.copytree(self.folder, folder, dirs_exist_ok=True)
        p = Project.open(folder); p.save(); return p

    # ---- originals
    def path(self, a: Asset):
        f = self.folder / "originals" / f"{a.sha256}.wav"
        return self.folder / self.wav_files[a.sha256] if a.sha256 in self.wav_files and not f.exists() else f

    def missing(self): return [a for a in self.assets.values() if not self.path(a).exists()]

    def verify(self):
        """Names of originals that are missing or no longer match their hash."""
        return [a.name for a in self.assets.values() if not self.path(a).exists() or sha256(self.path(a)) != a.sha256]

    def relink(self, a: Asset, path):
        if sha256(path) != a.sha256: raise ProjectError("That file is not the same recording")
        shutil.copyfile(path, self.path(a))

    def import_wav(self, path, name=None, rights="") -> Asset:
        path = Path(path); w = read_wav(path); h = sha256(path)
        dst = self.folder / "originals" / f"{h}.wav"; dst.parent.mkdir(exist_ok=True)
        if not dst.exists():
            tmp = dst.with_suffix(".part"); shutil.copyfile(path, tmp)
            if sha256(tmp) != h: tmp.unlink(); raise ProjectError("The file changed while it was being copied")
            os.replace(tmp, dst); os.chmod(dst, 0o444)
        an = analyze(w.samples, w.rate, self.settings["a4"], named_note(name or path.stem)); p = an["pitch"]; r = Recipe(); k = an["kind"]
        if k["kind"] == "bell" and not rings_on(name or path.stem, k["harmonic"]): k["kind"] = "struck"
        if w.root is not None: r.root, r.cents = w.root, round(w.cents, 1)
        elif p["pitched"]: r.root, r.cents = p["midi"], round(p["cents"], 1)
        else: r.pitched = False
        state = "none"
        if w.loops:
            r.loop_start, r.loop_end, r.loop_style = w.loops[0]; state = "manual"
            if r.loop_end - r.loop_start < 4: r.loop_start = r.loop_end = 0; r.loop_style = "oneshot"; state = "none"
        a = Asset(uuid.uuid4().hex[:12], name or path.stem, h, w.rate, w.channels, w.bits, w.fmt, w.frames,
                  w.data_bytes, str(path), datetime.now(timezone.utc).isoformat(timespec="seconds"), rights,
                  warnings=w.warnings, analysis=an, loop_state=state, recipe=r)
        with self._lock: self.assets[a.id] = a
        return a

    def import_sfz(self, path):
        """-> (instrument, warnings)"""
        regions, warn = sfz.parse_sfz(path); made = {}; ins = Instrument(uuid.uuid4().hex[:12], Path(path).stem)
        for g in regions:
            key = (str(g["path"]), g["root"], g["cents"], g["loop"], g["mode"], g["reverse"])
            if key not in made:
                try: a = self.import_wav(g["path"])
                except (OSError, ValueError) as e: warn.append(f"{g['path'].name}: {e}"); continue
                r = a.recipe
                if g["root"] is not None: r.root, r.cents = g["root"], g["cents"]
                if g["loop"] and g["loop"][0] < g["loop"][1] - 3 and g["loop"][1] <= a.frames:
                    r.loop_start, r.loop_end, r.loop_style, a.loop_state = *g["loop"], "forward", "manual"
                if g["mode"] in ("no_loop", "one_shot"): r.loop_style, a.loop_state = "oneshot", "none"
                elif g["mode"] == "loop_sustain" and r.looped: r.loop_style = "sustain_release"
                if g["reverse"]: r.loop_style = "reverse" if r.looped else "reverse_oneshot"
                made[key] = a
            ins.zones.append(Zone(made[key].id, g["lo"], g["hi"], max(1, g["lovel"]), g["hivel"]))
        if not ins.zones: raise ProjectError("No usable samples in that SFZ. " + " ".join(warn[:3]))
        self.instruments[ins.id] = ins; return ins, warn

    # ---- audio
    def _cached(self, key, make):
        with self._lock:
            if key in self._cache: self._cache.move_to_end(key); return self._cache[key]
        v = make(); v.setflags(write=False)
        with self._lock:
            self._cache[key] = v; total = sum(x.nbytes for x in self._cache.values())
            while total > 600e6 and len(self._cache) > 1: total -= self._cache.popitem(last=False)[1].nbytes
        return v

    def original(self, a: Asset): return self._cached("o" + a.sha256, lambda: read_wav(self.path(a)).samples)

    def processed(self, a: Asset, recipe: Recipe | None = None):
        r = recipe or a.recipe; return self._cached(r.key(a.sha256), lambda: render(self.original(a), a.rate, r).copy())

    def find_loops(self, a: Asset, recipe: Recipe | None = None, kind=None, crossfade_ms=25.0):
        r = recipe or a.recipe; rate = out_rate(r, a.rate); t = rack.sweep_time(r.fx); L = []
        if t and t * rate < .8 * rendered_frames(r, a.frames, a.rate): L = self._find_loops(a, r, kind, crossfade_ms, int(t * rate))      # look only where the sweep has finished
        if not any(l.passed for l in L): L = L + self._find_loops(a, r, kind, crossfade_ms)
        return sorted([self._moving(l, r, rate, l.crossfade / rate) for l in L], key=lambda l: not l.passed)[:3]

    def fit_sweep(self, a: Asset, recipe: Recipe | None = None, progress=lambda i, n: True):
        """The longest sweep that still leaves room for a clean loop after it -> (effects, loop) or None."""
        r = recipe or a.recipe; t = rack.sweep_time(r.fx); n = rendered_frames(r, a.frames, a.rate) / out_rate(r, a.rate); T = [t] + [n * k for k in (.6, .5, .4, .33, .27, .2, .15, .1) if .08 < n * k < t]
        for i, s in enumerate(T):
            if not progress(i, len(T)): raise InterruptedError("Cancelled")
            d = rack.fit_sweeps(r.fx, s); L = self.find_loops(a, replace(r, fx=d))
            for l in L:
                if l.passed and rack.drift(d, l.start / out_rate(r, a.rate), l.end / out_rate(r, a.rate), l.crossfade / out_rate(r, a.rate)) < .15: return d, l
        return None

    def _find_loops(self, a: Asset, recipe: Recipe | None = None, kind=None, crossfade_ms=25.0, skip=0):
        L = self._search(a, recipe, kind, crossfade_ms, skip)
        for l in L: l.start += skip; l.end += skip
        return L

    def _search(self, a: Asset, recipe, kind, crossfade_ms, skip):
        r = Recipe.from_dict((recipe or a.recipe).to_dict()); r.crossfade_ms = 0
        y = self.processed(a, r)[skip:]; f0 = a.analysis["pitch"]["f0"] * 2 ** (rack.moved(r.fx) / 12) if a.analysis["pitch"]["pitched"] else None
        rate, k = out_rate(r, a.rate), kind or a.sound_kind
        if k in ("bell", "struck"): return []                              # its own ending is already there; a loop would only cut it off
        old = smartloop.find(y, rate, k, f0, crossfade_ms=crossfade_ms, curve=r.crossfade_curve)
        if k in ("strings", "wind") or k in ("lead", "organ", "bass") and not (old and old[0].passed):
            pad = padloop.find(y, rate, smartloop.POLICY["strings"]); good = [l for l in pad if l.passed]
            if good: return (good + [l for l in old if l.passed])[:3]
        if k not in ("piano", "bass") or not r.pitched: return old
        new = pianoloop.find(y, rate, r.f0, smartloop.POLICY["piano"])
        if k == "bass" and new and new[0].metrics["decay_db_s"] < 2: return old          # a held bass has a steady part to repeat
        good = [l for l in new if l.passed]; return (good + [l for l in old if l.passed] + [l for l in new if not l.passed] + [l for l in old if not l.passed])[:3]

    def tail_decay(self, a: Asset, recipe: Recipe | None = None):
        """dB per second to fade by once a piano loop is reached; 0 for every other sound."""
        r = recipe or a.recipe
        if not r.tail: return 0.0
        d = Recipe.from_dict(r.to_dict()); d.crossfade_ms = 0; rate = out_rate(r, a.rate); return pianoloop.decay(self.processed(a, d), rate, r.loop_start)

    def check_loop(self, a: Asset, recipe: Recipe | None = None):
        r = recipe or a.recipe; l = self._check_loop(a, r); return self._moving(l, r, out_rate(r, a.rate), 0.0 if r.loop_style == "piano" else r.crossfade_ms / 1000) if l else l

    @staticmethod
    def _moving(l, r: Recipe, rate, blend):
        if rack.drift(r.fx, l.start / rate, l.end / rate, blend) > .5: l.failures = [*l.failures, "the effect is still moving when the loop returns"]; l.passed = False
        return l

    def _check_loop(self, a: Asset, recipe: Recipe | None = None):
        r = recipe or a.recipe
        if not r.looped: return None
        y = self.processed(a, r); rate = out_rate(r, a.rate); p = a.analysis["pitch"]
        tonal = p["pitched"] and a.sound_kind not in ("noise", "drum")
        b, loop = publish_audio(y, r)       # judge what listeners hear, including baked styles
        if r.loop_style == "pad":              # a moving sound never repeats its level and tone exactly: judge the return itself
            l = smartloop.measure(b, rate, *loop, None, False, smartloop.POLICY["strings"]); l.metrics["seam"] = padloop.seam(b, rate, *loop)
            l.failures = [f for f in l.failures if f not in ("tone changes across the loop", "level changes across the loop")] + (["the return is noticeable"] if l.metrics["seam"] > 1.5 else []); l.passed = not l.failures; return l
        if r.loop_style not in ("pingpong", "reverse", "reverse_pingpong"):
            return smartloop.measure(b, rate, *loop, rate / p["f0"] / 2 ** (rack.moved(r.fx) / 12) if tonal else None, tonal,
                                     smartloop.POLICY.get(a.sound_kind))
        return smartloop.measure(b, rate, *loop, None, False, smartloop.POLICY.get(a.sound_kind))

    # ---- the same effects on a whole instrument
    def mates(self, aid):
        """The other sounds of every instrument that uses this one."""
        return list(dict.fromkeys(z.asset for i in self.instruments.values() if any(q.asset == aid for q in i.zones) for z in i.zones if z.asset != aid))

    def odd_effects(self, ins: Instrument):
        """Sounds whose effects differ from the ones most of the instrument has."""
        G = {}
        for k in dict.fromkeys(z.asset for z in ins.zones): G.setdefault(json.dumps(rack.sounding(self.assets[k].recipe.fx), sort_keys=True), []).append(k)
        return [k for g in sorted(G.values(), key=len, reverse=True)[1:] for k in g]

    # ---- mapping
    def auto_map(self, ids, drum=False):
        """Zones for the given assets: split half-way between roots, or one key per drum."""
        A = [self.assets[i] for i in ids]
        if drum:
            order = {"kick": 36, "bd": 36, "snare": 38, "sd": 38, "clap": 39, "closed": 42, "hat": 42, "hh": 42,
                     "open": 46, "crash": 49, "ride": 51, "tom": 45, "rim": 37, "cowbell": 56}
            used, z = set(), []; nxt = 36
            for a in A:
                k = next((v for w, v in order.items() if re.search(rf"(?i)(?<![a-z]){w}", a.name)), None)
                if k is None or k in used:
                    while nxt in used or nxt in order.values() and k is None: nxt += 1
                    k = nxt
                if k > 127: break
                used.add(k); z.append(Zone(a.id, k, k))
            return sorted(z, key=lambda q: q.lo)
        A.sort(key=lambda a: (a.recipe.root, a.name)); roots = sorted({a.recipe.root for a in A}); z = []
        for i, r in enumerate(roots):
            lo = 0 if i == 0 else (roots[i - 1] + r) // 2 + 1
            hi = 127 if i == len(roots) - 1 else (r + roots[i + 1]) // 2
            grp = strike_order([a for a in A if a.recipe.root == r]); step = 127 / len(grp)
            for j, a in enumerate(grp): z.append(Zone(a.id, lo, hi, int(round(j * step)) + 1, int(round((j + 1) * step))))
        return z

    def map_problems(self, ins: Instrument):
        out = []; Z = ins.zones
        for z in Z:
            if z.lo > z.hi or z.lovel > z.hivel: out.append(f"{self.assets[z.asset].name}: low value is above the high value")
        for i, a in enumerate(Z):
            for b in Z[i + 1:]:
                if max(a.lo, b.lo) <= min(a.hi, b.hi) and max(a.lovel, b.lovel) <= min(a.hivel, b.hivel):
                    out.append(f"{self.assets[a.asset].name} and {self.assets[b.asset].name} overlap")
        if not ins.drum:
            cov = sorted({k for z in Z for k in range(z.lo, z.hi + 1)}); gaps = []
            for a, b in zip(cov, cov[1:]):
                if b - a > 1: gaps.append(f"{a + 1}-{b - 1}")
            if gaps: out.append("Keys with no sound: " + ", ".join(gaps[:6]))
        return out

    # ---- export
    def export_wav(self, a: Asset, path, bits=24, fmt="pcm", cut=False) -> dict:
        r = a.recipe; rate = out_rate(r, a.rate); y, loop = publish_audio(self.processed(a), r, cut)
        if bits == 0: bits, fmt = (a.bits if a.fmt == "pcm" else 32), a.fmt
        clipped = write_wav(path, y, rate, bits, fmt, r.root if r.pitched else None, r.cents if r.pitched else 0,
                            [(loop[0], loop[1], "forward")] if loop else [])
        back = read_wav(path)              # independent check of what is really on disk
        if back.frames != len(y) or (loop and back.loops != [(loop[0], loop[1], "forward")]):
            raise ProjectError("The exported WAV did not read back correctly")
        baked = r.loop_style in ("pingpong", "reverse", "reverse_pingpong", "reverse_oneshot")
        return dict(file=Path(path).name, name=a.name, original_sha256=a.sha256, sha256=sha256(path), rate=rate,
                    bits=back.bits, format=back.fmt, frames=back.frames, channels=back.channels,
                    file_bytes=os.path.getsize(path), root=r.root if r.pitched else None, cents=r.cents,
                    loop=list(loop) if loop else None, loop_style=STYLES[r.loop_style][0], baked_to_forward=baked,
                    clipped_samples=clipped, levels=levels(y, rate), rights=a.rights, recipe=r.to_dict())

    def _manifest(self, folder, title, rows):
        d = dict(title=title, app=__version__, dsp=DSP_VERSION, loop_end="exclusive", files=rows)
        p = Path(folder) / f"{safe_name(title)}.manifest.json"; p.write_text(json.dumps(d, indent=1), "utf-8"); return p

    def export_wavs(self, ids, folder, bits=24, fmt="pcm", cut=False, progress=lambda i, n: True):
        folder = Path(folder); folder.mkdir(parents=True, exist_ok=True); rows, used = [], set()
        for i, k in enumerate(ids):
            if not progress(i, len(ids)): break
            rows.append(self.export_wav(self.assets[k], folder / self._unique(self.assets[k].name, used, folder), bits, fmt, cut))
        if rows: self._manifest(folder, f"{self.name} WAV export", rows)
        return rows

    @staticmethod
    def _unique(name, used, folder=None):
        base = safe_name(name); n, c = f"{base}.wav", 2
        while n.lower() in used or (folder and (folder / n).exists()): n = f"{base} {c}.wav"; c += 1
        used.add(n.lower()); return n

    def export_sfz(self, ins: Instrument, folder, bits=24, cut=False, title=None):
        """Self-contained folder: SFZ beside its WAVs, plus a manifest."""
        if not ins.zones: raise ProjectError("The instrument has no zones")
        bad = [p for p in self.map_problems(ins) if "above the high" in p]
        if bad: raise ProjectError(bad[0])
        out = Path(folder) / safe_name(title or ins.name)
        if out.exists() and any(out.iterdir()): raise ProjectError(f"'{out.name}' already exists there and is not empty")
        out.mkdir(parents=True, exist_ok=True); used, files, rows, regs = set(), {}, [], []
        for z in ins.zones:
            a = self.assets[z.asset]
            if a.id not in files:
                fn = self._unique(a.name, used); rows.append(self.export_wav(a, out / fn, bits, "pcm", cut)); files[a.id] = rows[-1]
            f = files[a.id]
            regs.append(dict(file=f["file"], lo=z.lo, hi=z.hi, lovel=z.lovel, hivel=z.hivel,
                             root=z.lo if ins.rhythm or ins.drum and not a.recipe.pitched else a.recipe.root,
                             cents=0 if ins.rhythm or not a.recipe.pitched else a.recipe.cents, loop=f["loop"], kit=z if ins.rhythm else None,
                             style=a.recipe.loop_style, drum=ins.drum,
                             decay=self.tail_decay(a), hold=a.recipe.loop_start / out_rate(a.recipe, a.rate)))
        sfz.write_sfz(out / f"{safe_name(ins.name)}.sfz", ins.name, regs); self._manifest(out, ins.name, rows)
        return out
