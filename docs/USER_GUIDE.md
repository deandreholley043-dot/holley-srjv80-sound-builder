# User guide

Holley SR-JV80 Sound Builder 0.5.0. **Nothing here has been tested on a real synthesizer yet.**

## Make a card and its patches

1. **Sample library:** import WAV or SFZ files. Your originals are copied and never changed.
2. **Wave & pitch analyzer:** set the root note and choose a loop.
3. **Combine two sounds** (optional): blend two sounds into one new WAV.
4. **Multisample mapping:** place sounds on keys and velocities, and tick each instrument for the card.
5. **ROM build & capacity:** build the BIN. It is only saved after a full read-back check.
6. **Four-tone patch editor:** choose **Make from instruments**, edit, then **Export package**.

## Sample layering and four tones are different things

- **Combine two sounds** prints Wave A and Wave B into one WAV. On the card it is one wave.
- **A patch** has four tones. Each tone plays its own wave with its own pitch, filter, level and effects, and stays
  separate inside the synthesizer.

You can use both: put a combined sound on the card, then use it in one tone of a patch.

## Make a piano

1. Import your piano notes. One is enough to start; a note every 3 to 5 keys sounds far better.
2. Select them in **Sample library**, open **Multisample mapping**, and choose **New piano**.

The app finds each pitch, loops each note, spreads the notes over the keyboard and makes a patch. One Undo reverses it all.

| You give it | You get |
| --- | --- |
| One strength per note | Three velocity tones from the same wave, darker and quieter when played softly |
| Several strengths per note | One velocity layer per strength, softest first. A patch holds four |

Put the strength in the file name, such as `C4 soft` and `C4 hard`, or `pp`, `mf`, `ff`, or `v4`. Without a name to go by,
the app orders them by loudness. One card wave holds 16 samples, so from a bigger set the app keeps 16 evenly spread notes.

To make velocity layers in any other patch, use a tone's **⋯** button, then **Make velocity layers from this tone**.

**How the piano loop works.** A piano note never holds still, so repeating a piece of it pumps or changes tone. The app
keeps the real strike and early decay, then blends into a steady tone made from that note's own overtones. The fade-out
comes from an envelope: the app's while you audition, the patch's on the synth. The patch's fade times are starting points,
so adjust **Level (TVA)** times 2 and 3 by ear with **Live edit**.

- An exported WAV, and the **Card** button on the keyboard, hold the loop without fading.
- The highest notes die away too fast to need a loop, so they play once.
- The held tone is steadier than a real piano's. A later loop start sounds more natural and uses more card space;
  **Find loops** in the analyzer offers up to three choices.

## Four-tone patch editor

| To do this | Do this |
| --- | --- |
| Turn a tone on or off | **On**. This is saved in the patch |
| Listen to some tones only | **M** (mute) or **S** (solo). These are never saved or exported |
| Edit several tones at once | Click the tone names, then tick **Edit selected tones together** |
| Choose a wave | Click the wave name. Pick a card wave, an internal wave or another board |
| Draw an envelope | Drag its points. **More** shows the same values as numbers |
| Copy, paste or initialize a tone | The **⋯** button on the tone |
| Set structure, ring modulation, portamento and so on | **Common** |
| Set the multi-effect, chorus, reverb and delay | **Effects**. These run on the synthesizer and are never recorded into samples |

The keyboard on this page plays the dry card waves of the tones that are on. It cannot imitate the Roland's filters,
envelopes or effects. To hear those, connect the synth and tick **Keys play the synth**.

The app does not include Roland's wave names, so internal waves show as numbers. In the wave browser, **Load names**
accepts a text or CSV file with one name per line. Patch category is also shown as a number.

## Connect the synthesizer

1. Connect MIDI OUT of the synth to your interface's input, and MIDI IN to its output.
2. In **Settings & QA**, choose the MIDI input and output.
3. On the XP-30, turn **Rx.Exc** ON and leave GM mode.
4. In the patch editor, choose **Synth**, then **Identify**.

| Command | Changes the synth's memory? |
| --- | --- |
| Identify, Get the current patch, Get USER patches, Back up USER patches | No |
| Hear this patch now, Live edit | No. They use the temporary area, which is lost when you change patch |
| Write to USER memory | **Yes.** You choose the location and tick a confirmation. The app first saves the patches that are there, then writes, then reads everything back. On the XP-30, Exclusive Protect must be OFF |

Backups made before a write are in the project folder, under `synth backups`. To restore one, use **Files**, **Import SYX**
and write it back, or send the file with any SysEx program.

A SYX **bank** file overwrites USER patches as soon as any program sends it. A **single patch** file does not.

## Supported synthesizers

| Model | Patch editor, SYX and MIDI |
| --- | --- |
| XP-30 | Yes. Main target |
| JV-2080, JV-1010 | Yes |
| XP-50, XP-60, XP-80 | Yes, without patch category |
| JV-1080 | Yes, without patch category or clock source |
| JV-80, JV-880, JV-90, JV-1000 | Not yet: different patch format |
| JD-990 | Not yet: different patch format |
| XV-88, XV-3080, XV-5080, Fantom FA-76 | Not yet: different patch format |

"Yes" means built from documentation and tested in software only.
