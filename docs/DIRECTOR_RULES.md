# Director Rules (standing; apply to every project unless the director overrides)

Collected from the director's decisions during the Blue Hour Nocturne test run. Every agent and every plan follows these.

## Lip-sync and vocals
1. **ShotCaller cards are the primary source for lip-sync.** A card's time span (start→end) defines where she sings real words. Nothing else overrides it: not the lyric sheet, not audio analysis, not the card's lyrics text.
2. **Never read word vs. no-word from a card's lyrics text.** The app auto-fills that text from the lyric sheet and it can include lines the director didn't mean.
3. **Never infer lyric placement from the lyric sheet's order.** If timing isn't covered by a card, treat it as no-word and ask.
4. **No mouth movement where there are no words.** Vocal sound outside the cards (vocoder textures, hums, `ooh/uh`) gets a closed mouth.
5. **During no-word stretches, prefer B-roll. Second choice: faceless shots of her.** Showing her face there needs director approval, and any open mouth is flagged for keep or replace.
6. Lip-sync audio is gated to the card spans before it's sent to an engine.

## Audio and timing
7. The **master WAV** is the single timeline. Cards, stems and beat grid must all come from that same version. Never use MP3 for timing.
8. The vocal stem comes from Suno's stem export of the same song, and is checked for alignment against the master on arrival.
9. Cuts land on the bar grid.

## Workflow
10. **The pipeline starts from no footage.** Don't build around pre-existing clips unless the director explicitly asks.
11. **Give reviews in plain words in chat.** The director reads the full content in the conversation; files are the record, not the delivery.
12. Ask before investing in side work the director didn't request.
13. Don't guess what an ambiguous answer refers to; confirm it first.
14. **Spend generation credits sparingly.** State the planned number of paid calls before running them; run one, check it, then decide; no side-by-side model comparisons unless asked; do anything fixable locally (recolor, crop, cleanup) for free first.

## SCERENA identity (see the project Visual Bible)
- AI persona. Silver earrings and hoops covering both ears fully (lobe to upper cartilage). **Silver only, every shot.** Gold or mixed tones fail QC and get regenerated or recolored: switching metals between shots reads as an inconsistency viewers notice (director). Locked identity sheet: projects/blue-hour-nocturne/refs/scerena_identity_lock_silver.png (the director's turnaround with the earrings recolored to silver).
- Asymmetric check: double thigh harness on her LEFT thigh (full-body shots; right side of the picture in a front view, as in the turnaround — director confirmed). No special left/right detail on her face or hair.
- Genres: electro, cloudwave, electropop, vocoder pop, usually slowed.
