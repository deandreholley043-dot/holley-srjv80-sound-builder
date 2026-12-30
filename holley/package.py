"""The complete export: card image, patches, dry originals, SFZ, map, editable project and report."""
from __future__ import annotations
import csv, json, os, shutil, tempfile
from pathlib import Path
from . import __version__
from .analysis import note_name
from .card import build
from .card.build import options, report_text, CardError, Issue
from .drums import CHANNEL, NAMES, top_layers
from .patch import rhythm, syx
from .patch.model import resolve
from .patch.params import problems, T, get
from .patch.profiles import PROFILES
from .project import Project, ProjectError, safe_name, sha256


def unique_names(items):
    """A file name for each, numbered where two share one."""
    out, used = [], set()
    for i in items:
        base = safe_name(i.name); n, c = base, 2
        while n.lower() in used: n = f"{base[:44]} {c}"; c += 1
        used.add(n.lower()); out.append(n)
    return out


def finished_patches(p, use, number):
    """-> [(patch, common, tones)]; raises with every problem listed."""
    out, bad = [], []
    for q in p.patches.values():
        c, t, b = resolve(q, use, number); b += problems(c, t)
        if b: bad.append(Issue("error", q.name, "Patch: " + "; ".join(b[:3]) + "."))
        out.append((q, c, t))
    if bad: raise CardError(bad)
    return out


def checked_write(path, blob, want):
    """Write a SYX file, read it back and compare every byte of every patch."""
    if syx.read(blob) != want: raise ProjectError("The SysEx did not read back correctly")
    tmp = f"{path}.part"; Path(tmp).write_bytes(blob); os.replace(tmp, path)
    if syx.read(Path(path).read_bytes()) != want: raise ProjectError("The SYX file did not read back correctly")


def _kept(c, t, size): return (list(c[:size]) + [0] * (len(c) - size), [list(x) for x in t])      # what a model with a shorter common block stores


def write_single(path, common, tones, device=17, size=74): checked_write(path, syx.patch_messages(common, tones, syx.TEMP, device, size), {(0x03, 0): _kept(common, tones, size)})


def write_bank(path, items, first=1, device=17, size=74):
    """items: [(common, tones)] into USER memory starting at `first` (1-128)."""
    if not items: raise ProjectError("There are no patches to export")
    if first < 1 or first + len(items) - 1 > 128: raise ProjectError(f"{len(items)} patches starting at USER {first:03d} run past USER 128")
    checked_write(path, b"".join(syx.patch_messages(c, t, syx.user(first - 1 + i), device, size) for i, (c, t) in enumerate(items)), {(0x11, first - 1 + i): _kept(c, t, size) for i, (c, t) in enumerate(items)})


def finished_kits(p, use, number):
    out, bad = [], []
    for i in p.instruments.values():
        if i.on_card and i.rhythm and i.zones:
            c, n, b = rhythm.from_instrument(i, use, number); out.append((i, c, n)); bad += [Issue("error", i.name, "Rhythm Set: " + "; ".join(b[:3]) + ".")] if b else []
    if bad: raise CardError(bad)
    return out


def write_rhythm(path, common, notes, where=rhythm.TEMP, device=17):
    blob = b"".join(rhythm.packets(common, notes, where, device)); want = {where: (list(common), {k: list(v) for k, v in notes.items()})}
    if rhythm.read(blob) != want: raise ProjectError("The Rhythm Set did not read back correctly")
    tmp = f"{path}.part"; Path(tmp).write_bytes(blob); os.replace(tmp, path)
    if rhythm.read(Path(path).read_bytes()) != want: raise ProjectError("The Rhythm Set file did not read back correctly")


def kit_text(p, kits):
    L = ["DRUM KITS", f"  A Rhythm Set always plays on Part 10, which listens to MIDI channel {CHANNEL} unless you changed it. Use a Performance, not a single patch.",
         "  Rhythm Sets/... hear now.syx plays the kit without storing it. The other file OVERWRITES that USER rhythm set.", "  Every kit uses the same keys, from General MIDI:", ""]
    for i, _, _ in kits:
        L.append(f"  {i.name}"); L += [f"    {z.lo:>3} {note_name(z.lo):<4} {NAMES.get(z.lo, 'Extra sound'):<17} {p.assets[z.asset].name}" + (f"   (mute group {z.mute})" if z.mute else "") for z in top_layers(i)] + [""]
    return "\n".join(L) + "\n"


def write_map(path, rep, use, pats):
    used = {}
    for n, (q, _, t) in enumerate(pats):
        for i, x in enumerate(t):
            if x[0] and get(x, T["group"]) == 2 and get(x, T["group_id"]) == rep["board_number"]: used.setdefault(get(x, T["wave"]), []).append(f"{n + 1:03d} {q.name} tone {i + 1} (vel {x[0x0C]}-{x[0x0D]}, keys {note_name(x[0x0E])}-{note_name(x[0x0F])})")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f); w.writerow("Wave no.,Wave name,Instrument,Velocity low,Velocity high,Low key,High key,Low note,High note,Sound,Root,Tune (cents),Mode,Start address,Loop address,End address,Frames,KB,Used by patches".split(","))
        by = {}
        for s in rep["samples"]: by.setdefault(s["name"], s)
        for n, (wv, u) in enumerate(zip(rep["waves"], use)):
            for (lo, hi, _, k), z in zip(u["zones"], wv["zones"]):
                s = rep["samples"][k]; safe = lambda v: "'" + v if str(v)[:1] in "=+-@" else v      # never let a name act as a spreadsheet formula
                w.writerow([wv["number"], safe(wv["name"]), safe(u["instrument"]), u["lovel"], u["hivel"], lo, hi, note_name(lo), note_name(hi), safe(s["name"]), s["root"], s["tune_cents"], s["mode"], s["start"], s["loop_start"], s["end"], s["frames"], round(s["bytes"] / 1024, 1), safe("; ".join(used.get(n, [])))])


def install_text(p, rep, pats, first, bank):
    s, n = p.settings["card_slot"], rep["board_number"]; lsb = {"D": 6, "E": 8}.get(s); last = first + len(pats) - 1
    L = ["HARDWARE STATUS: EXPERIMENTAL. Not yet tested on an XP-30.", "Every software check passed, but the card format is reverse-engineered and no synthesizer has played this image.", "",
         "BEFORE YOU START", "  - Do not buy or program a card until its seller confirms it takes custom images on an XP-30. See docs/CARD_FORMAT.md in the source.",
         "  - Back up USER memory first with your SysEx librarian. Some of the files below overwrite USER patches.", "",
         f"INSTALL THE CARD (slot EXP-{s})", f"  1. Program Card/{safe_name(p.name)}.bin onto the card with the card maker's own programmer and instructions.", "  2. Turn the XP-30 off and unplug it. Discharge static. Follow Roland's expansion board instructions.",
         f"  3. Fit the board in EXP-{s} without forcing it, close the cover, then turn the volume down and power on.", "  4. If the synth does not start normally, or you hear loud noise, turn it off and remove the board.", "",
         "CHECK THE BOARD NUMBER (do this once)", f"  Patches find a card by its board number, not by its slot. This card and its patches use number {n}.", f"  1. On the XP-30, edit any patch and set a tone's wave group to EXP-{s}. The wave names should match the WAVES list below.",
         "  2. Save it, dump that one patch, and open the dump in the app with Import SYX on the XP-30 patches page.", f"  3. The app shows the board number the XP-30 used. If it is not {n}, accept the number it offers and export this package again.", ""]
    if pats:
        L += ["LOAD THE PATCHES", f"  - The XP-30 must receive SysEx (SYSTEM/MIDI: Rx.Exc ON) with device ID {p.settings['device_id']}. Leave at least 40 ms between messages (Roland's minimum is 20).",
              "  - Patches/Single: each file goes to the temporary area. You hear the patch at once and nothing is saved until you write it.",
              f"  - Patches/{bank}: OVERWRITES USER {first:03d} to {last:03d}. On the XP-30, Exclusive Protect must be OFF for this (UTILITY, PROTECT).",
              "    Note: Internal Write Protect does not stop SysEx from changing USER memory. Turn Exclusive Protect back ON afterwards.",
              "  - The app can also do this over MIDI: Write to USER memory backs up the old patches first and checks the result.", "", "PATCHES"]
        for i, (q, c, t) in enumerate(pats):
            L.append(f"  USER {first + i:03d}  {q.name}")
            for k, x in enumerate(t):
                if x[0]: L.append(f"            tone {k + 1}: " + (f"wave {get(x, T['wave']) + 1:03d}" + (f" {rep['waves'][get(x, T['wave'])]['name']}" if x[1] == 2 and x[2] == n and get(x, T['wave']) < len(rep['waves']) else f" of group {x[1]}, board {x[2]}")) + f", velocity {x[0x0C]}-{x[0x0D]}, keys {note_name(x[0x0E])}-{note_name(x[0x0F])}")
        L.append("")
    if rep["card_patches"]: L += ["PATCHES ON THE CARD (experimental)", f"  Press [EXP {s}]" + (f" or send bank select MSB 84, LSB {lsb}," if lsb else "") + " to look for them. If they are missing or wrong, use the SYX bank.", ""]
    return "\n".join(L)


def export_package(p, parent, first=1, progress=lambda i, n: True, date=""):
    """Build everything in a temporary folder beside the target; it appears only when complete and checked."""
    parent = Path(parent); out = parent / f"{safe_name(p.name)} XP-30 package"
    if out.exists(): raise ProjectError(f"'{out.name}' already exists there. Rename or move it first.")
    tmp = Path(tempfile.mkdtemp(prefix=".holley-", dir=parent))
    try:
        for d in ("Card", "Patches/Single", "Rhythm Sets", "Original WAV", "SFZ"): (tmp / d).mkdir(parents=True)
        opt = options(p, date); ins = [i for i in p.instruments.values() if i.on_card]; name = safe_name(p.name)
        rep, card = build(p, tmp / "Card" / f"{name}.bin", opt, lambda i, n: progress(i, n * 2)); 
        for x in ("json", "txt"): (tmp / "Card" / f"{name}.report.{x}").unlink()
        use = plan_use(p, opt); pats = finished_patches(p, use, opt.number); prof = PROFILES[p.settings["profile"]]; dev = prof.device or int(p.settings["device_id"]); bank = ""
        if pats and not prof.editable: raise ProjectError(f"{prof.name}: {prof.note} Choose another synthesizer in the patch editor, or delete the patches.")
        if pats:
            bank = f"{name} bank - overwrites USER {first:03d}-{first + len(pats) - 1:03d}.syx"; write_bank(tmp / "Patches" / bank, [(c, t) for _, c, t in pats], first, dev, prof.common)
            for i, (q, c, t) in enumerate(pats): write_single(tmp / "Patches" / "Single" / f"{i + 1:03d} {safe_name(q.name)}.syx", c, t, dev, prof.common)
        else: shutil.rmtree(tmp / "Patches")
        kits = finished_kits(p, use, opt.number)
        if kits and not prof.rhythm: raise ProjectError(f"The Rhythm Set layout of the {prof.name} is not confirmed. Choose the XP-30 or JV-1080, or untick the drum kits.")
        for n, ((i, c, d), kn) in enumerate(zip(kits, unique_names([k[0] for k in kits]))):
            write_rhythm(tmp / "Rhythm Sets" / f"{kn} - hear now.syx", c, d, rhythm.TEMP, dev)
            if n < 2: write_rhythm(tmp / "Rhythm Sets" / f"{kn} - overwrites USER rhythm {n + 1}.syx", c, d, rhythm.user(n + 1), dev)
        if not kits: (tmp / "Rhythm Sets").rmdir()
        used, files = set(), {}
        for n, a in enumerate(p.assets.values()):
            if not progress(len(p.assets) + n, len(p.assets) * 2): raise InterruptedError("Cancelled")
            if a.sha256 in files: continue
            fn = p._unique(a.name, used); shutil.copyfile(p.path(a), tmp / "Original WAV" / fn); files[a.sha256] = f"Original WAV/{fn}"
            if sha256(tmp / "Original WAV" / fn) != a.sha256: raise ProjectError(f"The original of {a.name} has changed or is damaged")
        for i, n in zip(ins, unique_names(ins)): p.export_sfz(i, tmp / "SFZ", title=n)
        write_map(tmp / f"{name} map.csv", rep, use, pats)
        d = p.to_dict(); d["wav_files"] = files; (tmp / "project.json").write_text(json.dumps(d, indent=1), "utf-8")
        (tmp / f"{name} report.txt").write_text(install_text(p, rep, pats, first, bank) + "\n" + (kit_text(p, kits) if kits else "") + "=" * 72 + "\n\n" + report_text(rep), "utf-8")
        q = Project.open(tmp)                      # the editable project must really reopen
        if q.verify() or list(q.assets) != list(p.assets) or q.patches != p.patches: raise ProjectError("The exported project did not reopen correctly")
        os.rename(tmp, out); return out, rep, card, len(pats)
    except BaseException: shutil.rmtree(tmp, ignore_errors=True); raise


def plan_use(p, opt):
    from .card import plan
    return plan(p, opt)["use"]
