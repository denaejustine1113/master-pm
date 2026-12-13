# SCERENA: Artist Profile (Draft v0.2, awaiting director approval)

Built from: 4 reference images (`refs/`), the *Blue Hour Nocturne* cover, lyrics, the master WAV, and draft v0 (first 49 s).
Label on cover: Vantage Intelligence Records. **AI persona** (confirmed by director).
**Genres:** electro, cloudwave, electropop, vocoder pop, usually in a slowed style.
Status: **DRAFT.** Once you approve this, it becomes the locked Visual Bible entry `CHAR_SCERENA`, and every shot is checked against it.

---

## 1. Identity lock (what must never drift)

| Feature | Canonical value | Notes / drift seen in refs |
|---|---|---|
| Face | Soft oval face, defined cheekbones, full lips with a slight natural pout, straight narrow nose | Consistent across refs |
| Eyes | Pale ice-blue/grey, light winged liner | Consistent |
| Skin | Fair, **dense freckles across the nose and cheeks**, dewy finish | Freckles are her strongest face marker. Lighter in the updo portrait; keep them dense. |
| Brows | Medium-thick, ash brown, **darker than her hair** | Consistent |
| Hair | Long, shaggy layered, **platinum silver-white with a dark shadow root** | The updo portrait has no root; the turnaround and street refs do. **Lock: shadow root.** |
| Hair signature | **Blue horizontal "barred" sections** on the front strands, framing both sides of the face | Present in the turnaround, street and draft; absent in the updo. Lock as signature. |
| Neck | **Black leather choker with round silver studs** | In every ref except the updo. Lock. |
| Ears | **Silver earrings and hoops covering both ears fully, from the lobe up through the upper cartilage.** Silver only, no gold. | Director-confirmed. Some refs render gold or sparse piercings; treat those as drift. |

### Asymmetric QC marker
The QC loop needs one left/right-specific detail to catch mirrored or drifted renders. Her ears are symmetric (full silver on both), so they can't be the marker.

- **Full-body shots:** the **double black buckled thigh harness on her RIGHT thigh only.** The turnaround puts it there, and the neon-street image drifts it to the left.
- **Close-ups: open decision.** Nothing in her current look is one-sided above the waist. Options: (a) no face-level marker, relying on the identity score plus the harness in wider shots; (b) add a small one-sided detail, e.g. **one longer blue-barred strand falling on her left side**. Until you choose, the default is (a).

## 2. Wardrobe

**Look A, "Nocturne" (the music-video look, locked for this song):**
- Oversized black zip-up hooded jacket with a **shaggy grey-brown faux-fur hood trim** and a dark gothic embroidered graphic on the left front panel. Hood up for rain shots, down or off-shoulder otherwise.
- Powder-blue ribbed knit top: off-shoulder in the turnaround, reads teal under the neon. **Lock as powder blue**; neon tints it, the prompt never changes it.
- Black distressed micro denim shorts.
- Double black buckled thigh harness (right thigh).
- **Black shaggy faux-fur leg warmers over chunky black platform boots.**
- Studded choker.

**Look B, "Off-duty" (socials, behind the scenes):** black halter crop top, messy silver top-knot with loose face-framing strands, bare concrete backdrop (the updo portrait). Keep it out of the music video so the video look stays iconic.

## 3. World & lighting token (immutable for this song)

> Blue hour going into night, after rain. Cool ambient sky (~10,000 K deep blue), **cyan and magenta neon practicals**, wet asphalt with long colored reflections, light rain or mist, soft key from camera-left. **Cloudwave haze: soft bloom and halation on the neon, a light atmospheric glow, slightly lifted blacks.** Warm tungsten only as distant streetlights. No mixed warm key light on her face.

- **Locations seen so far:** neon diner/arcade storefront strip, wide wet street crossing, rooftop with neon signage and vents, narrow brick alley.
- **Kill list (never in frame):** readable on-screen text or subtitles (neon signs stay out of focus or unreadable), watermarks, extra limbs/fingers, umbrellas (the hood is her rain cover), daylight, warm golden-hour grading.

## 4. Persona: who she is

- **Core:** a nocturnal drifter. Calm, detached and dreamy, cool rather than cold. She moves through the city like it's playing back on a loop around her.
- **Voice (captions, comments):** lowercase, few words, sensory, no exclamation marks. *"half a tank, same beat."* / *"blue glow again."* Rarely explains herself.
- **Fan relationship:** quiet insider energy. She replies with short lyrical fragments, never hype.
- **Disclosure:** every post is labeled AI-generated (caption + platform flag) and C2PA-signed. These are hard constraints in the platform.

## 5. Platforms (start set)

| Platform | Role |
|---|---|
| YouTube | Full music video, lyric/visualizer version |
| TikTok / IG Reels / YT Shorts | 9:16 cutdowns built on the `ooh, uh` hook and "whole block look elastic" |
| Spotify Canvas | **8 s seamless loop.** Her "loop" motif makes this almost free from the echo-trail shots. |
| Instagram grid | Look B portraits plus stills from the video |

## 6. How the song maps to her look (input for the treatment step)

| Song fact | Visual consequence |
|---|---|
| 123 BPM, 1.95 s bars, A minor, low-key energy that builds from ~46 s | Unhurried walking pace synced to the beat. Cuts on bars, not on arbitrary seconds. |
| **Slowed style:** the groove feels half-time (~61.5 BPM) | Pace shots to the half-time feel: mostly 2- and 4-bar shots, slow motion and step-printed movement, no rapid-fire cutting except at the peak |
| **Cloudwave / vocoder pop** | Dreamy and synthetic rather than gritty: haze, bloom, soft focus falloff, glowing neon. The vocoder suits a slightly "processed" visual layer: echo trails, light chromatic shimmer on hook shots. |
| **Electro / electropop** | Rhythmic neon pulses (signs flicker on the beat), clean graphic compositions on the drops |
| "let it loop till the crew go" (×3+) | **The echo/ghost-trail effect from your draft becomes the song's signature motif.** Your instinct there was right. |
| "whole block look elastic" | Space stretches: elastic time-remaps, a lens warp on the street, step-printed motion |
| "hum through the static" | One datamosh/static transition (the cinematography doc's "melt"). Use it once, at a section change. |
| "floatin' past the bus stop", "hoodie got the rain off" | Literal anchor images: allowed once each, then the treatment goes non-literal |
| Repeated `ooh, uh` hook | **Lip-sync hero close-ups go here** (Lane B), with the hood up and soft frontal neon |
| **Director rule: no mouth movement without words** | Her mouth moves only on actual lyrics. **During no-word vocal stretches, cut away from her to B-roll** (rain, neon, empty street, reflections). Second choice: faceless shots of her (feet, from behind, hands, silhouette). Showing her face there needs your OK, and any visibly open mouth is flagged to you for keep or replace. Gaps shorter than half a bar stay on her with a closed-mouth directive, because a split-second B-roll flash looks like a glitch. (`master_pm/lipsync.py`) |
| **Vocoded vocals** | Lip-sync risk: vocoder smears consonants, so mouth shapes are harder for lip-sync engines to read. Keep lip-sync to open-vowel lines (the `ooh, uh` hook, "elastic") and use performance or cutaway shots for dense verse lines. |

## 7. Draft v0 review (first 49 s; shots after that are still to come)

What's working: the echo-trail walk, the hood-framed singing close-ups, and the rooftop location. The look is consistent with the turnaround.

Fixes going forward:
1. **Cut on bars.** Your clips run ~5 s, which isn't a whole number of bars, so the cuts drift **-165 to +170 ms** off the beat (up to 4 frames at 24 fps). Use **2 bars = 3.9 s, 4 bars = 7.8 s, 8 bars = 15.6 s**. Conveniently, 4 bars sits right at the narrative engines' 8 s coherence ceiling, and your 15 s Suno cards trim cleanly to 8 bars (15.6 s).
2. **Grid anchor:** first downbeat at **0.21 s**, bar length **1.95 s**. Your app can snap every cut to `0.21 + 1.95 × n` (or to half-bars, ×0.975, for fast sections).
3. **Harness side** flips between shots. That will be caught by the QC marker above once it's locked.

## 8. Song timeline (provisional; see `mir_timeline.json`)

| Block | Time | Bars | Likely content (to be confirmed by lyric alignment) |
|---|---|---|---|
| 1 | 0:00–0:41 | 1–21 | Intro / first hook into Verse 1 A (low energy) |
| 2 | 0:41–0:48 | 22–25 | Transition (half-bar boundary) |
| 3 | 0:48–1:20 | 25–42 | Energy lift: "let it loop" + `ooh, uh` run |
| 4 | 1:20–1:28 | 42–46 | Turnaround |
| 5 | 1:28–1:36 | 46–50 | Hook |
| 6 | 1:36–2:08 | 50–66 | Verse 2 A |
| 7–8 | 2:08–2:23 | 66–74 | "whole block look elastic" build |
| 9 | 2:23–2:47 | 74–86 | Peak: "lastic, lastic…" hook + `ooh, uh` run; **breakdown ~2:38–2:46** |
| 10 | 2:47–2:56 | 86–91 | Outro |

---

### Decisions needed from you
1. **Approve or change** the identity lock (§1), and pick the close-up marker option, (a) or (b).
2. **Vocal stem:** if your Suno plan can export stems, send the **vocal stem**, ideally before the vocoder or effects. That skips the rented-GPU separation job and gives lip-sync the cleanest input. If not, we'll separate it.
