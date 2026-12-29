"""Portable SFZ export and a small, forgiving SFZ importer."""
from __future__ import annotations
import math
import os, re
from pathlib import Path

_NAMES = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}


def parse_key(v: str) -> int:
    v = v.strip().lower()
    if re.fullmatch(r"-?\d+", v): return int(v)
    m = re.fullmatch(r"([a-g])([#b]?)(-?\d+)", v)
    if not m: raise ValueError(f"Unknown key {v!r}")
    return _NAMES[m[1]] + {"#": 1, "b": -1, "": 0}[m[2]] + (int(m[3]) + 1) * 12


def parse_sfz(path):
    """-> (regions, warnings). Each region: path, lo, hi, lovel, hivel, root, cents, loop, style."""
    path = Path(path); text = path.read_text("utf-8-sig", errors="replace")
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S); text = re.sub(r"//[^\n]*", "", text)
    scope = {"control": {}, "global": {}, "master": {}, "group": {}}; regions, warn, cur = [], [], None
    below = {"global": ("master", "group"), "master": ("group",)}
    for part in re.finditer(r"<(\w+)>([^<]*)", text):
        head, body = part[1].lower(), part[2]
        ops = {m[1].lower(): m[2].strip() for m in
               re.finditer(r"([\w$]+)=(.*?)(?=\s+[\w$]+=|\s*\n|\s*$)", body, re.S)}
        if head in scope:
            scope[head] = ops
            for s in below.get(head, ()): scope[s] = {}
        elif head == "region": regions.append({**scope["global"], **scope["master"], **scope["group"], **ops,
                                               "_dir": scope["control"].get("default_path", "")})
        else: warn.append(f"Ignored <{head}> section")
    out = []; known = {"sample", "key", "lokey", "hikey", "lovel", "hivel", "pitch_keycenter", "tune", "transpose",
                       "loop_mode", "loopmode", "loop_start", "loopstart", "loop_end", "loopend", "direction", "_dir"}
    skipped = set()
    for r in regions:
        if "sample" not in r: warn.append("Skipped a region without a sample"); continue
        if r["sample"].startswith("*"): warn.append(f"Skipped built-in generator {r['sample']}"); continue
        try:
            key = parse_key(r["key"]) if "key" in r else None
            g = lambda n, d: parse_key(r[n]) if n in r else d
            lo, hi = g("lokey", 0 if key is None else key), g("hikey", 127 if key is None else key)
            root = None if r.get("pitch_keycenter") == "sample" else g("pitch_keycenter", 60 if key is None else key)
            lov, hiv = int(r.get("lovel", 0)), int(r.get("hivel", 127))
            tune = float(r.get("tune", 0)) + 100 * float(r.get("transpose", 0))
            ls, le = r.get("loop_start", r.get("loopstart")), r.get("loop_end", r.get("loopend"))
        except ValueError as e:
            warn.append(f"Skipped {r['sample']}: {e}"); continue
        mode = r.get("loop_mode", r.get("loopmode")); rev = r.get("direction") == "reverse"
        if hi < 0 or lo > hi: warn.append(f"Skipped {r['sample']}: it has no playable keys"); continue
        out.append(dict(path=path.parent / (r["_dir"] + r["sample"]).replace("\\", "/"),
                        lo=max(0, lo), hi=min(127, hi), lovel=max(0, min(127, lov)), hivel=max(0, min(127, hiv)),
                        root=root, cents=-tune, mode=mode, reverse=rev,
                        loop=(int(ls), int(le) + 1) if ls and le else None))
        skipped |= set(r) - known
    if skipped: warn.append("Settings not imported: " + ", ".join(sorted(skipped)))
    return out, warn


def write_sfz(path, name, regions):
    """regions: dicts with file (relative), lo, hi, lovel, hivel, root, cents, loop, style."""
    L = [f"// {name}", "// Made with Holley SR-JV80 Sound Builder", ""]
    for r in regions:
        L += ["<region>", f"sample={r['file']}", f"lokey={r['lo']} hikey={r['hi']} pitch_keycenter={r['root']}"]
        if (r["lovel"], r["hivel"]) not in ((0, 127), (1, 127)): L.append(f"lovel={r['lovel']} hivel={r['hivel']}")
        if round(r["cents"]): L.append(f"tune={-round(r['cents'])}")
        if r["loop"]:
            L.append(f"loop_mode={'loop_sustain' if r['style'] == 'sustain_release' else 'loop_continuous'} "
                     f"loop_start={r['loop'][0]} loop_end={r['loop'][1] - 1}")
        else: L.append("loop_mode=" + ("one_shot" if r.get("drum") else "no_loop"))
        z = r.get("kit")
        if z:
            L.append(f"volume={20 * math.log10(max(z.level, 1) / 100):.1f} pan={round(z.pan / 64 * 100)}" + (f" transpose={int(z.tune)} tune={round((z.tune - int(z.tune)) * 100)}" if z.tune else "") + (f" group={z.mute} off_by={z.mute}" if z.mute else ""))
        if r.get("decay") and r["loop"]: L.append(f"ampeg_hold={r['hold']:.3f} ampeg_decay={90 / r['decay']:.2f} ampeg_sustain=0 ampeg_release=0.3")
        L.append("")
    tmp = str(path) + ".part"; Path(tmp).write_text("\n".join(L), "utf-8"); os.replace(tmp, path)
