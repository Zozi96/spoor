# Shapes, shots and pacing

## The reference films

All three are 1920x1080 with sound, near-black with a red light, and show the real product early.

**Switchblade** (20 s, a launcher). The most watched of the three, and the simplest. Neon name over rippling dark water, a diagonal slash of light, the ⌘ Space keys. Then only the interface, tilted over blurred red cloth: every key press lights up and is answered at once. Slash again, same name. Almost no captions.

**Blood Trail** (48 s, a network monitor). Opens on a question typed over black before saying what the product is ("TO WHO?"). Title and a one-line promise, then the real interface with two-line captions: first line cream, second line red. A run of fast "NO ..." cards, two size numbers side by side, a link.

**Systole** (98 s, a video tool). A repeated pair: a claim on a full card ("SCENES ARE JSON."), then a shot that proves it. Three big numbers, the platforms, a typed command, and an end card with version, install command, repository and license.

What they share:

- The name opens and closes the film, in the same place and light.
- Cause and response stay in one shot: the key goes down and the result appears, with no cut between.
- Type is either huge or it is real interface. There is little in between.
- One transition motif for the whole film.
- The last card has one place to go.

## Shapes to start from

| Shape | Order | Good for |
|---|---|---|
| **Demo** (15-20 s) | name, slash, product answering two or three inputs, slash, name and link | something that looks good in use |
| **Problem first** (18-25 s) | name, the problem on screen, say it in one card, the product answering, one number, name and link | tools whose value is a comparison; the starter film |
| **Question** (25-45 s) | a question, name and promise, product with captions, fast cards, link | products people do not know they need |
| **Claim and proof** (45-90 s) | name, then three to five pairs of card and shot, numbers, install command | a first release with several features |
| **The hound's case** (18-25 s) | name, `lost` with the problem, `sniff`, the product answering with `search` in the corner, `found` with one number, name and link with `guard` | spoor, with its mascot; see [mascot.md](mascot.md) |

In a comparison, run both tools on the same input, name the versions, and let the other tool look as it does by default.

## Pacing

| Shot | Seconds |
|---|---|
| Opening name | 2 to 2.8 |
| Full card | 1.4 to 1.8, plus 0.3 for each word past four |
| Typed command | 20 to 30 characters per second, then the answer within 0.2 |
| Panel before the camera moves | 1.5 to 2.2, enough to see the whole sheet |
| Caption over a panel | 1.8 or more |
| End card | 3 or more |

- X and LinkedIn start videos muted, so the film must make sense without sound.
- The name should be readable within the first half second.
- Put cuts on the beat: `film.beat(n)` gives the time of beat `n` at the film's `bpm`.
- Large areas that jump between black and bright color count as flashes. Keep `cloth` behind something, and leave at least a second between cuts to and from it.

## Panels

- Eight to twelve lines read well. For longer output, keep the lines that matter in their original order and leave a `gap()` where some are missing.
- `out()` cuts a line at the edge with an ellipsis, as a narrow terminal would.
- `yaw` between 12 and 18 degrees looks solid; more makes the far side hard to read. Change its sign from one panel to the next.
- In `looks`, a zoom of 1.3 to 1.6 makes 42 px text readable on a phone. Bring the line you talk about to the upper half when a caption follows, since the caption covers the lower third.
- Use `mark=True` on one line per panel.
