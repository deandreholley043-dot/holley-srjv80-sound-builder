# User guide

Holley SR-JV80 Sound Builder 0.15.0. **Nothing here has been tested on a real synthesizer yet.**

## Make a card and its patches

1. **Sample library:** import WAV or SFZ files. Your originals are copied and never changed.
2. **Wave & pitch analyzer:** set the root note and choose a loop.
3. **Dry effects** (optional): shape the sound with filters, EQ and color.
4. **Combine two sounds** (optional): blend two sounds into one new WAV.
5. **Multisample mapping:** place sounds on keys and velocities, and tick each instrument for the card.
6. **ROM build & capacity:** build the BIN. It is only saved after a full read-back check.
7. **Four-tone patch editor:** choose **Make from instruments**, edit, then **Export package**.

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

**Even out.** New piano also evens the notes. For any instrument with at least five notes per layer, choose **Even out…** on the
same page. The app compares each note with the smooth trend across the keyboard and corrects its volume and overtone balance.
It also starts late strikes on time.

- **It can fix:** notes that are too loud, too soft, too dull or too bright.
- **It cannot fix:** wide gaps between recorded notes, distortion, buzzes, room noise or a different piano. Wide gaps are listed with
  the notes to record.
- Correction is limited to 9 dB of volume, 9 dB of tone cut and 6 dB of tone boost, because more would raise noise.
- Choose **Light correction** to keep more of the piano's own character, or **Remove correction** to undo it later.

**How the piano loop works.** A piano note never holds still, so repeating a piece of it pumps or changes tone. The app
keeps the real strike and early decay, then blends into a steady tone made from that note's own overtones. The fade-out
comes from an envelope: the app's while you audition, the patch's on the synth. The patch's fade times are starting points,
so adjust **Level (TVA)** times 2 and 3 by ear with **Live edit**.

- An exported WAV, and the **Card** button on the keyboard, hold the loop without fading.
- The highest notes die away too fast to need a loop, so they play once.
- The held tone is steadier than a real piano's. A later loop start sounds more natural and uses more card space;
  **Find loops** in the analyzer offers up to three choices.

## Make a drum and percussion kit

Select the drum sounds in **Sample library**, open **Multisample mapping**, and choose **New drum kit**. The app reads each
file name and puts the drum on its General MIDI key, so every kit has the same layout.

| Keys (C4 = 60) | | |
| --- | --- | --- |
| B1 (35) Bass drum 2 | F3 (53) Ride bell | B4 (71) Short whistle |
| C2 (36) Bass drum 1 | F#3 (54) Tambourine | C5 (72) Long whistle |
| C#2 (37) Side stick | G3 (55) Splash | C#5 (73) Short guiro |
| D2 (38) Snare 1 | G#3 (56) Cowbell | D5 (74) Long guiro |
| D#2 (39) Hand clap | A3 (57) Crash 2 | D#5 (75) Claves |
| E2 (40) Snare 2 | A#3 (58) Vibraslap | E5 (76) High wood block |
| F2 (41) Low floor tom | B3 (59) Ride 2 | F5 (77) Low wood block |
| F#2 (42) Closed hi-hat | C4 (60) High bongo | F#5 (78) Mute cuica |
| G2 (43) High floor tom | C#4 (61) Low bongo | G5 (79) Open cuica |
| G#2 (44) Pedal hi-hat | D4 (62) Mute conga | G#5 (80) Mute triangle |
| A2 (45) Low tom | D#4 (63) High conga | A5 (81) Open triangle |
| A#2 (46) Open hi-hat | E4 (64) Low conga | A#5 (82) Shaker |
| B2 (47) Low-mid tom | F4 (65) High timbale | B5 (83) Jingle bell |
| C3 (48) High-mid tom | F#4 (66) Low timbale | C6 (84) Bell tree |
| C#3 (49) Crash 1 | G4 (67) High agogo | C#6 (85) Castanets |
| D3 (50) High tom | G#4 (68) Low agogo | D6 (86) Mute surdo |
| D#3 (51) Ride 1 | A4 (69) Cabasa | D#6 (87) Open surdo |
| E3 (52) China cymbal | A#4 (70) Maracas |  |

- **Names:** common words and short forms work, such as `Kick`, `BD`, `SD`, `HH open`, `Conga mute`. Unknown names go from E6
  up and are listed, so you can pick the right drum from the menu.
- **Several takes:** some drums have two keys, such as Snare 1 and Snare 2. Further takes go on the same key of kit B, C and so on.
- **Strengths:** `Snare soft` and `Snare hard` become velocity layers in the app and in SFZ.
- **Mute groups:** a closed hi-hat stops an open one. Triangle, whistle, guiro, cuica and surdo pairs do the same.
- **Harder hits brighter:** on by default. As on synths of that era, one sample per key is made livelier by level and filter,
  not by switching samples. You hear the filter on the synth, not in the app. Untick it to leave the samples untouched.
- **Channel 10:** notes arriving on MIDI channel 10 always play the drum kit; other channels play whatever you are working on.

**On the synthesizer** a kit becomes a **Rhythm Set**. It always plays on Part 10, which listens to MIDI channel 10 unless you
changed it, so use a Performance and not a single patch. A Rhythm Set covers B1 to D7 with one sound per key. It cannot switch
by velocity, so only the hardest hit goes on the card. The package holds a file to hear each kit and a file that overwrites a
USER rhythm set. There are two USER rhythm sets. In the patch editor, the **Synth** menu can send a kit, or write it after a
confirmation and backup.

Rhythm Sets are available for the XP-30 and JV-1080. For the other models the layout is not confirmed, so the app will not
send one. Kits made before version 0.6.0 keep working as patches.

## Stereo instruments

One card wave is mono. A stereo instrument uses two waves, left and right, played by two tones panned apart.

- **Multisample mapping** has a **Stereo** box. It says **recommended** when the recordings really differ between the sides.
  Hover over it to see the measured reason.
- **ROM build & capacity** has **Stereo where it helps**. It checks every instrument and changes only those that gain.
- **New piano** and **New from selected** turn stereo on by themselves when it helps and you have not set the sounds to mono.

| | Mono | Stereo |
| --- | --- | --- |
| Card space | 1 | 2 times |
| Tones for each strength | 1 | 2 |
| Strengths in one patch | up to 4 | up to 2 |
| Notes at once on an XP-30 with one strength | 64 | 32 |
| Notes at once if every tone of a full patch counts | 16 | 16 |

- Many stereo files hold the same sound on both sides. The app calls these mono, because stereo would only use twice the space.
- Bass, single-cycle waves and drum kits stay mono. A Rhythm Set plays one wave per key.
- With three or more strengths, stereo keeps the softest and the hardest. The others stay in the project, not on the card.
- Both sides share one length, loop, root and level change, so they stay in step. The loop is checked on each side.
- Patches that use the instrument are rebuilt with panned pairs. Their insert effect is bypassed, because some effects can merge
  the sides. You can turn it on again under **Output**.
- **Make velocity layers** on a stereo pair makes two strengths and fills all four tones.
- Existing projects stay as they are until you turn stereo on. One Undo reverses it.

## Save space with half rate

A card always plays at 32 kHz. A dark sound can be stored at half that rate and marked an octave higher, so it plays at the right
pitch and uses half the space. Everything above about 7 kHz is lost.

1. Open **ROM build & capacity** and choose **Save space…**.
2. The darkest sounds are listed first. Only sounds that suit half rate can be ticked. Bright ones are shown in grey.
3. Pick a sound and compare **Hear full rate** with **Hear half rate**.
4. Tick the ones you want, or choose **Tick all good ones**, then **Apply**. Undo reverses it.

- It suits basses, dark pads, low strings and low piano notes. One bright moment, such as a click at the start, rules a sound out.
- The app adds back the extra softening the synth would give a half-rate sound. That is calculated, not tested on hardware.
- If you later make a sound brighter, the card page warns you.
- WAV and SFZ exports are not affected. In the card report these sounds show **1/2** and a root one octave higher.

## Pads, strings and other held sounds

If a sound holds its level and is then released, the app calls it **Strings / pad** and gives it a **Pad loop**. The attack stays
exactly as recorded, even when it comes from another sound. The held part repeats while you hold the key, with its movement kept.
The recorded release is not used; the synth's own release takes over.

- Hold the key for 6 to 10 seconds when you sample. A longer hold gives a longer loop, and a loop under a second can flutter.
- Record one steady note without a sweep, or let the sweep finish first. A sound that never settles is left whole.
- For a wide pad, turn on **Stereo**. See Stereo instruments.

## Dry effects

Select a sound and open **Dry effects**. The rack runs from top to bottom: an equalizer and up to eight effects.

- **Add effect** opens the list. The arrows change the order. The check mark switches one effect off without losing its settings.
- **Mix** blends an effect with the sound before it. **Output** sets its level.
- **With effects / Without** compares the two. **Same loudness** keeps the comparison fair and never changes the export.
- The graphs are measured from the real sound and the real effect.
- **Save preset** keeps a rack. **Apply to** copies it to the selected sounds, a whole instrument or the project, then rechecks every loop.

**Apply effects to all** is on by default. Any change to the rack goes to every sound in the same instrument, at the same settings, so the WAV,
SFZ and card files all match. One undo takes it back everywhere, and the loops are checked again.

- A sound that is not in an instrument yet changes alone. Make the instrument first, then add effects.
- Untick it to treat one sound differently. The key map, the card report and the SFZ export then tell you which instruments are mixed.
- **Make them the same** appears when sounds differ, for example after you add a new one. It copies the selected sound's rack to the rest.
- **Move the root too** moves every root together. A locked loop stops only changes that would alter a sound's length.
- An older project that already has different racks inside an instrument opens with this off, so nothing is overwritten.

Your recording is never changed, and everything on this page may go on a card. Chorus, reverb and delay are not here on purpose: the synth
adds those itself.

### The five Curtis-derived filters

| Filter | Character | Good for |
| --- | --- | --- |
| 3320 type | Clean and firm; the low end thins out as resonance rises | Brass, drums, classic synths |
| 3328 type | You choose how much low end stays | Soft ensembles, old samplers |
| 3350 type | Two separate filters | Vocal and moving pads |
| 3372 type | The low end stays | Big pads and sweeps |
| 3396 type | Half the low end is given back, so the level stays even | Keys |

They are modelled on published descriptions of the Curtis chips. They are not measured copies of the chips.

**Clean** adds no distortion. **Driven** overloads inside the filter; use **Drive** to push it.

### JD-990 style effects

Found under **Add effect**, **JD-990 style**.

| Distortion step | Sound |
| --- | --- |
| 1 Mellow Drive | Soft, a little dark |
| 2 Overdrive | Tube amp turned up |
| 3 Cry Drive | Overdrive with strong highs |
| 4 Mellow Dist | Big amp |
| 5 Light Dist | Bright and intense |
| 6 Fat Dist | Thick: more lows and highs |
| 7 Fuzz Dist | Like 6, with much more distortion |

- **Distortion:** **Drive** sets how much, **Level** how loud.
- **Phaser:** a moving swirl. **Manual** sets where, **Rate** how fast, **Depth** how far, **Resonance** how sharp. On a looped sound, use **Match speed to loop**, or it
  jumps at every repeat. A loop of 1 second allows no slower than one swirl per second; for a slower one, use a longer loop or the synth's own phaser.
- **Spectrum:** six bands, 250 Hz to 8 kHz, up to 15 dB up or down. **Bandwidth** 1 is wide and smooth; 5 is narrow and ringing.
- **Enhancer:** **Sens** sets how easily new overtones are made, **Harmonics** how much of them you hear.

The XP-30 has its own overdrive, distortion, phaser, spectrum and enhancer. Use those in the patch editor if you may want to change the effect later. An effect
printed into the sample stays there, but leaves the synth's effect free for something else.

### Filter sweeps and loops

If a sweep is still moving inside the loop, the tone jumps back on every repeat. The page warns you. **Fit sweep and loop** finds
the longest sweep that still leaves a clean loop after it, and sets both.

For a slow sweep on a held note, use the filter in the **Four-tone patch editor** instead. The synth then sweeps for as long as you hold the key,
and the sample takes less room on the card.

### Tips

- Old 8-bit color adds noise to quiet, dark sounds. Lower **Mix** or use **12-bit**.
- **Motion pad** wobbles slowly. If its loop fails the check, use **Match speed to loop**, or lower **Movement range**.
- If the page says the sound is too loud, lower an **Output**.
- After a pitch shift, **Move the root too** keeps the keyboard in tune.
- Choose **Drums and hits** in the pitch effects for percussion.
- Stereo effects reach the card only in a stereo instrument. In a mono one, both sides are averaged.

## Bells, pianos and other sounds that end by themselves

If a pitched sound of up to 12 seconds fades to silence within the recording, the app leaves it whole: no loop, no trim, no added fade.
There are two types, and you can change the type in the analyzer:

- **Bell / plays whole, rings on:** keeps ringing after you release the key.
- **Piano / plays whole, stops on release:** stops when you release the key.

To loop such a sound anyway, choose **Piano / plucked**. **New piano** always looks for loops, to save card space.

Bells have uneven overtones that can mislead pitch detection. If the file name ends in a note, such as `Steel Bell C6`, and that note is
really present in the sound, the app uses it as the root. Different sounds on the same note become separate instruments.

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

## Help improve the app: ratings and the report for Claude

1. In **Sample library**, select a sound, play it, and choose an answer under **How does it sound?** With several sounds selected, all of them get the
   same answer. Add a short **Rating note**, such as "click at 2 seconds".
2. Fix what you can by hand. The report shows Claude what the app chose and what you changed.
3. Press **Report for Claude…**. It takes the first 40 sounds, or the ones you selected. Press **Save report…** and choose a folder.
4. Attach the ZIP file in your chat with Claude. A large report is saved in several parts of about 25 MB. Attach all of them.

The app stays offline and sends nothing. The report holds your recordings, their names, categories, ratings and settings, and no folder names. Untick
**Include the recordings** to leave the audio out, but then a fix cannot be tested on your sounds. The library filter can show only sounds that are
not rated, or only the ones with a problem.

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
