# The spoor mascot, in 3D

A bloodhound detective. spoor means the track an animal leaves, and a bloodhound follows one from very little. In films about spoor it is the actor: it does what the product does while the words and the terminal state the facts.

In a video it is always the 3D model of `scripts/mascot3d.py`, never the flat drawings of `docs/assets/mascot-*.svg`, which are for pages. It belongs to spoor, so leave it out of films about anything else. The red paw stays the logo: the mascot stands beside the name and never replaces it.

![Turnaround and acts](../assets/mascot-sheet.jpg)

## Who it is

An old hand: tired eyes, quick nose. It works in silence, is sure of itself, and is only plainly happy when it finds something.

| Part | Looks like | Color |
|---|---|---|
| Head | wide at the jowls, narrow at the brow; with the hat, three quarters of the height | tan `#d9974f` |
| Muzzle | two heavy lips and a bridge, in one soft piece | cream `#f3cf9d` |
| Nose | large, black and wet; the brightest highlight on the face | ink `#111010` |
| Ears | long and loose, from under the hat to the chest; they always arrive last | brown `#6d3522` |
| Eyes | small black balls with a lid each; the one on its right is half shut | ink, lids tan |
| Hat | checked deerstalker, a peak in front and behind, flaps tied in a bow | red `#c81832`, seams, peaks and bow `#8d0d21` |
| Glass | round, with a lacquered rim, held in its left paw; at the eye it shows that eye much larger | `#8d0d21` |
| Body | a pear that sits, with a tan belly, two toe lines on each paw and a curved tail | brown and tan |

It looks like a flocked collectible toy: soft, matte, with a fine grain. Only the nose, the eyes and the rim of the glass shine. No fur strands, no outlines, no textures from outside.

It has no voice and moves no lips to words. It does not point at claims, wear other clothes or change colors.

## Acts

`python3 <skill>/scripts/mascot3d.py acts` prints this list with the lengths.

| Act | What it does | Say it with |
|---|---|---|
| `idle` (loops) | breathes, blinks, looks around | the name, a pause |
| `sniff` | nose to the ground, follows a scent, looks up | an Index at work, the question before the answer; with `trail`, below |
| `search` | raises the glass and sweeps it | a command being typed, results arriving |
| `found` | jumps and shows a file with the matching line in red | the answer, the number |
| `lost` | lowers the glass, tips its head, lifts an ear | the problem: too many lines, no match |
| `guard` (loops) | chin down, one eye open | the daemon, the end card |

## Render a take

This needs Blender 4.2 or newer; `check_deps.sh` says if it is there. From the film's folder:

```sh
python3 <skill>/scripts/mascot3d.py still search 1.2 look.png                                 # check the look first
python3 <skill>/scripts/mascot3d.py render search takes/search --size 640x540 --samples 12     # for stills and drafts
python3 <skill>/scripts/mascot3d.py render search takes/search                                 # final: 1280x1080, 30 fps
```

- A final picture took 25 seconds on four processor cores, so an act of 3 seconds is over half an hour without a graphics card. The script uses one if Blender finds it. Draft with small takes, and render the final ones, in the background, once the user has approved the draft: `video.py` needs no change, the folders are the same.
- `--yaw 20` turns the hound a little toward the left of the picture, and `--yaw -20` toward the right.
- `--light red` is the light of these films. `--light soft` is neutral, for other grounds.
- `--frames 1-40` renders a part, to split a take or repeat a few pictures.
- `mascot3d.py sheet <skill>/assets/mascot-sheet.jpg --size 480x405` draws the sheet above again. Do it after any change to the model.

## Put it in the film

```python
film.void(2.4, 5.2, x=1440)                          # the glow goes behind the hound
film.mascot("takes/lost", 2.4, 5.2, x=1440)          # on a wet floor, with its sounds
film.headline(["ONE SEARCH.", "*2,182 LINES."], 2.4, 5.2, size=170, x=110, y=360, align="left")
```

The paw is still spoor's logo, so a film with the hound has the paw too. `film.paw(0, 2.4, y=265, size=190)` lights it above the name, at the start and at the end. `film.trail(t0, t1, walk)` puts its prints on the floor, for the hound to follow:

```python
film.mascot("takes/sniff", 5.4, 8.4, x=1440)
film.trail(5.4, 8.4, [(0.05, 110), (0.6, 1190), (2.2, 1650), (2.6, 1910)])   # after the hound, which it passes in front of
```

`walk` says where the scent is, as seconds from `t0` and `x`: these numbers go under the words, keep pace with the nose and leave the frame as the hound looks up. Give the trail to `sniff` only, and once per film.

`x` in `mascot` is the middle of the picture, `ground` the line it sits on and `height` the height of the picture; the hound fills about four fifths of that. An act that does not loop holds its last picture. `start=0.4` skips the first moments, for a cut on the action.

`launchfilm.py new FOLDER mascot` starts from a film that has all of this in place.

## Shots that work

- **Hound and headline.** Hound at a third of the frame, two short lines at the other side. Turn it toward the words: `--yaw 20` when it stands at the right, `--yaw -20` at the left.
- **In the corner of the panel.** `height=560, ground=1050, x=1640`, over a caption, while the terminal answers. The answer in the terminal and the action, glass up or file up, happen within 0.2 seconds of each other.
- **Beside the name.** `guard` at the end card, small, at the lower right. One eye still open is the last thing the viewer sees.

One act per shot, and cut when it is over: a character that repeats itself looks like a loading animation. Three to five shots with the hound are enough for 20 seconds; the real interface keeps at least a quarter of the film. The hound is never the proof. What it holds up is a prop, so the real output must be on screen too.

## Change or add an act

An act is a list of `(time, pose)` in `ACTS`, and a pose is a set of controls that are explained above it. Write the thought first ("it hears something behind it"), then three poses: before, the most committed one, and after. Eyes move first, then the head, then the ears. Look at the committed pose as a small still: if it is not clear at 200 pixels, push it further. Give the act its sounds in `MASCOT_CUES` of `launchfilm.py`.
