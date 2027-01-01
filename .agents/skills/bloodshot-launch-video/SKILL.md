---
name: bloodshot-launch-video
description: Make a short launch, teaser or demo video for a product, CLI, repo, release or feature with Bloodshot, in the dark, glowing, big-type style of the Systole, Blood Trail and Switchblade films, with the spoor mascot animated in 3D when the film is about spoor. Use it whenever the user names Bloodshot, shares one of those films as a reference, wants the spoor mascot (the bloodhound detective) in a video, or wants a launch film, trailer or terminal demo clip to post on X or LinkedIn. For video built from HTML, use hyperframes instead.
---

# Bloodshot launch videos

A film is one Python file, `video.py`. It calls scenes from `scripts/launchfilm.py`, which writes a Bloodshot JSON project, synthesizes the sound and renders a 1920x1080, 60 fps MP4. The `bloodshot` program does the rendering; no source checkout or compiler is involved.

`<skill>` below is the folder that holds this file.

## 1. Check the tools

```sh
bash <skill>/scripts/check_deps.sh
```

If it ends in `NOT READY`, give the user the missing items with the commands it printed, and stop until they say it is done. Installing is their decision: the script and you only report. Blender is optional and only films with the mascot need it.

## 2. Collect the facts

Run the product for real and keep the output. Work on a scratch copy when a command writes files. Everything that reads as a claim on screen (commands, output lines, numbers, versions, links) must come from a run or a file you can point to, because people will try to reproduce it.

Done when each planned claim has its source written down. Drop a claim that has none, and say so.

## 3. Agree on the storyboard

Read [references/shots.md](references/shots.md) for the three reference films, the shapes they use and pacing. Then show the user a table and wait for their approval:

| Time | On screen | Words | Source |
|---|---|---|---|

One film makes one point. 15 to 25 seconds suits a post; go longer only if the user asks. Words on screen are in the language of the post, six or fewer per card.

Borrow the grammar of the reference films, never their names, mascots, copy or exact compositions.

A film about spoor can have its mascot as an actor, a bloodhound detective, always in 3D. Offer it in the storyboard: which act goes with which shot, and what it sets off when it touches something, from [references/mascot.md](references/mascot.md). Read that file before you use the mascot. Films about other products do not get it.

## 4. Build

Put the film in its own folder outside any repository. Drafts are large, and the user's project should not gain files or dependencies. The script refuses a folder inside a git repository.

```sh
python3 <skill>/scripts/launchfilm.py new ~/Movies/<product>-<yyyy-mm-dd>
```

This writes a working example `video.py`; add `mascot` after the folder for one with the spoor mascot in it. Keep its structure and replace every scene, word and number. Record the sources from step 2 in its comments.

Scenes paint in call order, so put the ground first, then the subject, then the caption:

| Call | Use it for |
|---|---|
| `void`, `cloth` | the ground: near-black with a faint light, or slow colored folds behind a panel |
| `wordmark`, `end_card` | the name in lights over dark water; the end adds one line and one link |
| `Terminal` + `panel` | a real session, typed and answered, on a tilted sheet; `looks` moves the camera |
| `panel("shot.png", ...)` | a real screenshot on the same sheet |
| `caption` | two short lines at the lower left while the panel keeps moving |
| `headline`, `stat` | a full card with one sentence, or one number with its source |
| `mascot` | the spoor mascot in 3D, acting: it hops across the frame, breaks a word, presses a key; render its takes first with `scripts/mascot3d.py` |
| `paw`, `trail` | the paw of spoor's logo as a lit sign; its prints on the floor, lighting up as the hound follows them |
| `keycaps`, `slash` | the shortcut that starts the action; a cut of light, twice per film at most |

`Look(accent=..., display=..., poster=..., mono=...)` carries the brand: take the accent from the product's own site or logo. Arguments and defaults are in the docstrings of `launchfilm.py`. For an effect that no scene covers, call `film.clip(media, t0, t1, rect, effects=[...])` with fields from `bloodshot project schema --section effects` (or `generators`, `transform`, `media`).

## 5. Look, then render

```sh
python3 video.py stills       # a few seconds
python3 video.py still 12.4   # one frame at full size
python3 video.py draft        # about 2x the film's length, no motion blur
python3 video.py render       # about 8x the film's length; run it in the background
```

These times are from an Apple M4.

1. After every change, run `stills` and open the image. Fix text that collides, runs off the frame or is too small to read on a phone, and any scene whose subject is not clear at a glance.
2. When the stills hold up, run `draft` and sample its motion: `bloodshot sheet --in <name>-draft.mp4 --count 40 --cols 8 --tile-w 240 --labels --out motion.png`. Look for dead time, captions gone before they can be read and cuts in the middle of a move.
3. Show the user the draft. Once they are happy with it, render the mascot's takes at full size, if there are any, and then run `render`.

`draft` and `render` both check for flashing that can trigger seizures (WCAG 2.3.1) and for broken sound, and fail if either is wrong. Fix the film, not the check: slow the change down, or make the bright area smaller. `qa.json` has the details.

## 6. Deliver

Give the path, the length and size, and the source of each claim. You cannot hear the sound, so ask the user to listen before they post it. Offer the text of the post if it helps. Posting is a separate step that needs their explicit approval.
