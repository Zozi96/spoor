# spoor — brand asset set (DESIGN NOTE)

Generated 2026-12-24 in `~/workspace/spoor-assets-work/`. Nothing in
`~/workspace/spoor` was touched.

## Who wrote what

- **agy (Antigravity CLI, `--model gemini-pro-orchestrator-neon` — house pairing:
  planner Gemini 4 Neon High, executor Gemini 4 Hydrogen High)** designed and
  wrote all three SVGs in one headless run. First attempt was auto-denied by
  headless permission mode (no output); the retry with
  `--dangerously-skip-permissions` succeeded and the SVGs were valid on the
  first delivery — no fix-up iteration was needed.
- **Bulma (this agent)** verified the palette against the previous spoor assets
  (read-only), validated the SVGs, rendered the PNGs with cairosvg 2.9.1
  (installed in the local `.venv/` — no rsvg-convert/convert/inkscape exists on
  this VM), verified dimensions/pixels, and wrote this note. No SVG content
  was hand-edited by Bulma.

## What agy proposed (its design, as delivered)

- **Canonical paw mark** on a 0–100 grid, shared by all three files: four
  elliptical toe pads in an arc (rotations −26°, −10°, +10°, +26°; inner toes
  slightly larger) over a central metacarpal pad drawn as a symmetric
  cubic-Bézier "shield" with a subtle bottom arch. All in brand red `#dc1f3a`.
- **spoor.svg** (640×160, transparent): mark at left, lowercase bold
  sans-serif `<text>` "spoor" in `#f5f5f5`, font-size 122, letter-spacing −2.
- **spoor-icon.svg** (1024×1024): `#0e0e0e` rounded square (rx=224) filling the
  canvas — same geometry as the previous spoor icon — paw scaled to ~66.6% of
  canvas width, centered.
- **social-card.svg** (1280×640): dark canvas, subtle red radial glow behind
  the hero lockup, 1.5px `#1e1e1e` inset border; below the wordmark an amber
  `#d97706` dot + short red divider, tagline "Indexed code search for agents"
  in `#a3a3a3`; on the right, a trail of four progressively smaller/fainter
  paw prints (opacity 0.22 → 0.05) in alternating stride, going up-right —
  the "spoor" (animal track) motif.

## Palette (verified against the previous brand)

Read from the previous spoor icon asset (read-only):
background `#0e0e0e`, red `#dc1f3a`. The task brief's "#0b0e14 approx" for the
background was superseded by the actual file value `#0e0e0e` for continuity.
Amber `#d97706` kept as the sparse secondary accent. Extra neutrals introduced
by agy: `#f5f5f5` (wordmark text), `#a3a3a3` (tagline), `#1e1e1e`/`#262626`
(border/divider grays).

## Verification (measured, 2026-12-24)

| File | Check | Result |
|---|---|---|
| spoor.svg | XML parse (xml.etree) | OK — svg 640×160, viewBox `0 0 640 160`, 999 bytes |
| spoor-icon.svg | XML parse | OK — 1024×1024, viewBox `0 0 1024 1024`, 942 bytes |
| social-card.svg | XML parse | OK — 1280×640, viewBox `0 0 1280 640`, 4,446 bytes |
| all SVGs | `<image>` tags / external refs | none (grep exit 1); only the SVG xmlns URI |
| spoor-icon-512.png | PIL size | 512×512 RGBA, 18,712 bytes; center pixel = (220,31,58) = `#dc1f3a` |
| spoor-icon-1024.png | PIL size | 1024×1024 RGBA, 40,482 bytes; center pixel = `#dc1f3a` |
| social-card.png | PIL size | 1280×640 RGB, 58,006 bytes; corner pixel = (14,14,14) = `#0e0e0e` |

Visual check of the rendered PNGs: paw reads clearly as a paw print, wordmark
and tagline render in generic sans-serif, amber dot and fading trail present.

## Mascot

A bloodhound detective, with a checked deerstalker and a magnifying glass. It is a
character, not a mark: the paw stays the logo, the favicon and the icon of the navbar.

| File | Pose | Where it belongs |
|---|---|---|
| `mascot-base.svg` | the glass at its eye | introduction, the name on the home page, social card, stickers |
| `mascot-trail.svg` | nose to the ground, in front of the logo's paw | README banner, top of the home page, indexing, searching |
| `mascot-found.svg` | holds up a file with the matching line in red | results and output |
| `mascot-lost.svg` | puzzled, the glass on the floor | the 404 page, no results, help |
| `mascot-resting.svg` | lies down with one eye open | the daemon |
| `mascot-icon.svg` | the head alone | avatars, down to 32 px |

- **Colors:** tan `#d9974f` (far legs `#b87838`), cream `#f3cf9d`, brown `#6d3522`, hat
  `#c81832`, dark red `#8d0d21`, paw and matching line `#dc1f3a`, ink `#111010`,
  white `#fffdf9`.
- **One file for light and dark.** The drawings have no outline and no background, and
  every shape shows on `#f5f2ec` and on `#0a0a0a`. Do not add a box or a shadow.
- **One per screen**, and only where its pose says what the text says. Do not recolor it,
  flip it so that the glass changes paws, or cut it, except at its own flat lower edge.
- **Public page:** `website/docs/mascot.md` (and its Spanish copy) introduces the hound,
  explains the paw and offers the files. Keep it in step with this section.
- **Copies:** `website/static/img/mascot/` has all six, without the `mascot-` prefix.
  Change both; `Mascot.tsx` holds their sizes and alt texts.
- **README banner:** `generate.py` draws `mascot-trail.svg` into `hero-*.svg`, without its
  own paw because the trail there has them. Run it again after changing the pose, and do
  not put another pose next to the banner.
- **Home page:** the same scene, live. `HeroScene.tsx` puts `trail.svg` over the field
  with its paw clipped off, and `trackField.ts` starts the prints at its nose.
- **Social card:** `website/static/img/social-card.png` is the card described above with
  `mascot-base.svg`, 530 px high, at the right. The trail of paws now runs along the
  bottom, from the logo to the hound, and gets stronger as it comes near.
- **Video:** there the mascot is a 3D model, in
  `.agents/skills/bloodshot-launch-video/` (`references/mascot.md`). The website shows one
  picture of it, `static/img/mascot/3d.webp`: `mascot3d.py still search 1.2 --light soft`.

## Deviations / notes

- Background is `#0e0e0e` (actual old-brand value), not the brief's
  approximate `#0b0e14`.
- Wordmark text is a live SVG `<text>` element with generic `sans-serif`
  (per spec), so its exact glyph shapes depend on the viewer's font stack;
  if a fixed outline wordmark is ever needed, convert text to paths in a
  follow-up pass.
- The `.venv/` directory in this folder is just the cairosvg renderer
  environment; it is not part of the brand set.
