"""launchfilm: short product launch videos as Bloodshot JSON projects.

Standard library only. A film script imports this module, adds scenes in painting
order (later calls cover earlier ones) and ends with film.main(). All times are in
seconds and all positions in pixels on a 1920x1080 canvas at 60 fps.

    python3 launchfilm.py new FOLDER          start a film: writes FOLDER/video.py
    python3 launchfilm.py new FOLDER mascot   the same, with the spoor mascot in it

    python3 video.py stills            a labelled contact sheet of every scene
    python3 video.py still 3.2         one full-size frame
    python3 video.py draft             the whole movie without motion blur, checked
    python3 video.py render            the final movie, checked (about five times slower)
"""
import array
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import wave
from concurrent.futures import ThreadPoolExecutor

W, H, FPS, RATE = 1920, 1080, 60, 48000
SNAP = [0.16, 1, 0.3, 1]      # arrive fast, settle softly
PUSH = [0.65, 0, 0.35, 1]     # camera moves between two rests
MONO_ADVANCE = 0.60205        # Menlo advance width in em


# What is heard while the mascot acts, in seconds from the start of the act.
MASCOT_CUES = {"search": [("whoosh", 0.6), ("shing", 0.78)], "sniff": [("sniff", 0.55), ("sniff", 1.4), ("shing", 2.45)],
               "found": [("whoosh", 0.45), ("boom", 0.82), ("shing", 0.9)], "lost": [("whoosh", 0.85)],
               "poke": [("key", 1.2)], "press": [("whoosh", 3.0), ("shing", 3.12)], "reach": [("shing", 0.88)]}


# The paw of docs/assets/spoor-icon.svg: four toes as (x, y, rx, ry, degrees), and the pad.
PAW_TOES = [(17.5, 43, 8.2, 12.2, -26), (38, 25.5, 8.6, 13.2, -10), (62, 25.5, 8.6, 13.2, 10), (82.5, 43, 8.2, 12.2, 26)]
PAW_PAD = [["M", 50, 45], ["C", 62, 45, 71, 57, 75, 71], ["C", 78, 81.5, 71, 89, 61, 87], ["C", 56, 86, 54, 83, 50, 83],
           ["C", 46, 83, 44, 86, 39, 87], ["C", 29, 89, 22, 81.5, 25, 71], ["C", 29, 57, 38, 45, 50, 45], ["Z"]]


def paw_path(turn=0, flat=1.0):
    """The paw as path commands in a 100x100 box, turned clockwise and then laid down (flat < 1)."""
    k, out = 0.5523, []  # how far the handles of a cubic reach to draw a quarter of an ellipse
    for cx, cy, rx, ry, tilt in PAW_TOES:
        c, s = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
        at = lambda u, v: [cx + u * rx * c - v * ry * s, cy + u * rx * s + v * ry * c]
        out.append(["M"] + at(1, 0))
        for u, v in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            out.append(["C"] + at(u - k * v, v + k * u) + at(k * u - v, k * v + u) + at(-v, u))
        out.append(["Z"])
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    done = []
    for op in out + PAW_PAD:
        spots = [(op[i] - 50, op[i + 1] - 50.5) for i in range(1, len(op), 2)]
        done.append(op[:1] + [round(v, 3) for x, y in spots for v in (50 + x * c - y * s, 50 + (x * s + y * c) * flat)])
    return done


def frames(seconds):
    return int(round(seconds * FPS))


def even(v):
    return int(round(v / 2.0)) * 2


def linear(color):
    """#RRGGBB (sRGB) to a linear-light [r, g, b]."""
    out = []
    for i in (1, 3, 5):
        c = int(color[i:i + 2], 16) / 255.0
        out.append(round(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4, 4))
    return out


def key(at, value, curve=None):
    k = {"at": frames(at), "value": round(value, 4)}
    if curve == "hold":
        k["ease"] = "hold"
    elif curve:
        k["ease"], k["bezier"] = "bezier", curve
    return k


class Look:
    """Colors and faces. Fonts are exact PostScript names or .ttf/.otf paths."""

    def __init__(self, accent="#FF2A1E", paper="#F4EDE1", ink="#050304", panel="#0D0B0B",
                 dim="#8D8583", display="Didot-Bold", poster="Impact", mono="Menlo-Regular"):
        self.accent, self.paper, self.ink, self.panel, self.dim = accent, paper, ink, panel, dim
        self.display, self.poster, self.mono = display, poster, mono

    def color(self, name):
        return getattr(self, name) if name in ("accent", "paper", "ink", "panel", "dim") else name

    def tint(self):
        rgb = linear(self.accent)
        top = max(rgb) or 1.0
        return [round(c / top, 4) for c in rgb]


class Canvas:
    """A Bloodshot project under construction: the film itself or one panel."""

    def __init__(self, look, size, seconds):
        self.look, self.size, self.seconds = look, size, seconds
        self.media, self.clips, self.count = {}, [], 0
        self.keys = []

    def clip(self, media, t0, t1, rect=None, **fields):
        self.count += 1
        name = "%s%03d" % (media["type"] if isinstance(media, dict) else "file", self.count)
        self.media[name] = media
        c = {"id": name + "c", "src": name, "track": self.count - 1,
             "at": frames(t0), "in": 0, "duration": max(1, frames(t1) - frames(t0))}
        if rect:
            c["rect"] = [even(v) for v in rect]
        c.update({k: v for k, v in fields.items() if v is not None})
        self.clips.append(c)
        return c

    def solid(self, color, t0, t1, rect=None, radius=0, **fields):
        return self.clip({"type": "solid", "color": self.look.color(color), "radius": radius}, t0, t1, rect, **fields)

    def text(self, text, t0, t1, rect, size, color="paper", font="mono", align="center",
             valign="center", tracking=0.0, animator=None, weight=None, **fields):
        media = {"type": "text", "text": text, "size": round(size, 2), "color": self.look.color(color),
                 "font": getattr(self.look, font, font), "align": align, "valign": valign}
        if tracking:
            media["tracking_em"] = tracking
        if animator:
            media["animator"] = animator
        if weight:
            media["weight"] = weight
        return self.clip(media, t0, t1, rect, **fields)

    def project(self):
        return {"version": 1, "rate": str(FPS), "size": list(self.size), "media": self.media, "clips": self.clips}


class Terminal(Canvas):
    """A terminal panel. Times are relative to the moment the panel appears.

    Put only text a real run printed in out(); it is a claim about the product.
    """

    def __init__(self, look, title, seconds, size=(2000, 1200), text_size=42):
        super().__init__(look, size, seconds)
        self.px, self.row = text_size, 0
        w, h = size
        self.top, self.step, self.left = 150, round(text_size * 1.5), 76
        self.solid("panel", 0, seconds, [0, 0, w, h])
        self.text(title, 0, seconds, [self.left, 34, w - 2 * self.left, 56], 30, "dim", align="left")
        self.solid("#2A2423", 0, seconds, [0, 108, w, 2])

    def _y(self):
        y = self.top + self.row * self.step
        if y + self.step > self.size[1]:
            raise ValueError("the panel is full: use fewer lines, a taller size or a smaller text_size")
        return y

    def _fits(self, text, indent=0):
        room = (self.size[0] - 2 * self.left) / (self.px * MONO_ADVANCE)
        if len(text) + indent > room:
            raise ValueError("line is %d characters, the panel fits %d: %r" % (len(text) + indent, room, text))

    def cmd(self, text, at, cps=26):
        """Type a command after a prompt. Returns the time its last key lands."""
        self._fits(text, 2)
        y, adv = self._y(), self.px * MONO_ADVANCE
        x, took = self.left + 2 * adv, len(text) / float(cps)
        self.text("$", 0 if self.row == 0 else at, self.seconds, [self.left, y, 2 * adv, self.step], self.px, "accent", align="left")
        self.text(text, at, self.seconds, [x, y, self.size[0] - x, self.step], self.px, "paper", align="left",
                  animator={"opacity": 0, "selector": {"offset": [key(0, 0), key(took, 1)]}})
        steps = [key(0, 0, "hold")]
        for i in range(1, len(text) + 1):
            k = key(i / float(cps), i * adv, "hold")
            if k["at"] > steps[-1]["at"]:
                steps.append(k)
        self.solid("accent", at, min(self.seconds, at + took + 0.5), [x, y + self.step * 0.16, adv * 0.9, self.step * 0.68],
                   transform={"tx": steps})
        self.keys += [at + i / float(cps) for i in range(len(text))]
        self.row += 1
        return at + took

    def out(self, text, at, color="paper", mark=False):
        """Print one line of output, cut at the panel's edge; mark puts an accent bar behind it."""
        room = int((self.size[0] - 2 * self.left) / (self.px * MONO_ADVANCE))
        if len(text) > room:
            text = text[:room - 1] + "\u2026"
        y, w = self._y(), self.size[0]
        if mark:
            self.solid("accent", at, self.seconds, [self.left - 24, y, w - 2 * self.left + 48, self.step], 10,
                       opacity=0.3, transform={"scale_x": [key(0, 0, SNAP), key(0.3, 1)], "anchor_x": self.left - 24})
        if text.strip():
            self.text(text, at, self.seconds, [self.left, y, w - self.left, self.step], self.px, color, align="left", fade_in=4)
        self.row += 1
        return at

    def gap(self, rows=1):
        self.row += rows


class Sound:
    """A small synthesizer: every sound is made here, so nothing needs a licence."""

    def __init__(self, seconds):
        self.n = int(round(seconds * RATE))
        self.l, self.r = array.array("f", bytes(4 * self.n)), array.array("f", bytes(4 * self.n))
        self.rng = random.Random(11)

    def _add(self, t, seconds, gain, pan, fn):
        start, count = int(t * RATE), int(seconds * RATE)
        gl, gr = gain * min(1, 1 - pan), gain * min(1, 1 + pan)
        for i in range(max(0, -start), min(count, self.n - start)):
            v = fn(i / RATE, i / float(count))
            self.l[start + i] += v * gl
            self.r[start + i] += v * gr

    def _noise(self, smooth):
        state = [0.0]

        def step():
            state[0] += (self.rng.uniform(-1, 1) - state[0]) * smooth
            return state[0]
        return step

    def key(self, t, gain=0.10):
        n, f = self._noise(0.7), self.rng.uniform(1700, 2300)
        self._add(t, 0.03, gain, self.rng.uniform(-0.2, 0.2),
                  lambda s, u: (n() + 0.4 * math.sin(6.283 * f * s)) * math.exp(-190 * s))

    def boom(self, t, gain=0.75):
        n = self._noise(0.25)
        self._add(t, 1.1, gain, 0, lambda s, u: math.sin(6.283 * (44 * s + 5.2 * (1 - math.exp(-16 * s)))) * math.exp(-4.2 * s) * (1 - u)
                  + 0.5 * n() * math.exp(-55 * s))

    def whoosh(self, t, seconds=0.5, gain=0.35):
        n = self._noise(0.12)
        self._add(t - seconds * 0.7, seconds, gain, 0, lambda s, u: n() * 2.2 * math.sin(math.pi * u ** 1.8) ** 2)

    def sniff(self, t, gain=0.3):
        n = self._noise(0.55)
        for i in range(3):
            self._add(t + 0.17 * i, 0.11, gain * (1 - 0.15 * i), 0, lambda s, u: n() * math.sin(math.pi * u ** 0.6) ** 2)

    def shing(self, t, gain=0.16):
        parts = [(2093, 1.0), (3140, 0.6), (4427, 0.45), (6011, 0.3)]
        self._add(t, 0.9, gain, 0.15, lambda s, u: sum(a * math.sin(6.283 * f * s) for f, a in parts)
                  * math.exp(-6 * s) * min(1, s * 300) * (1 - u))

    def bed(self, t0, t1, bpm=120, root=55.0, gain=0.16):
        """A low pulse on the beat under a slow drone, with overtones that phone speakers can play."""
        beat = 60.0 / bpm
        t = t0 + beat  # a sound at full strength on the first frame reads as a cut-off start
        while t < t1 - 0.05:
            self._add(t, min(beat, t1 - t), gain * 1.5, 0,
                      lambda s, u: (math.sin(6.283 * root * s) * math.exp(-7 * s) + 0.35 * math.sin(6.283 * root * 4 * s) * math.exp(-15 * s))
                      * min(1, s * 400) * (1 - u))
            t += beat
        span = t1 - t0
        self._add(t0, span, gain * 0.55, 0, lambda s, u: (math.sin(6.283 * root * s) + 0.5 * math.sin(6.283 * root * 1.498 * s)
                  + 0.3 * math.sin(6.283 * root * 2.003 * s)) * min(1, s / 0.6, (span - s) / 0.6))

    def write(self, path, peak=0.80, tail=0.25):
        drive = [math.tanh(1.3 * v) for v in self.l], [math.tanh(1.3 * v) for v in self.r]
        top = max(1e-6, max(max(map(abs, drive[0]), default=0), max(map(abs, drive[1]), default=0)))
        out, fade = array.array("h"), int(tail * RATE)
        for i in range(self.n):
            g = 32767 * peak / top * min(1.0, i / 240.0, (self.n - i) / float(fade))
            out.append(int(drive[0][i] * g))
            out.append(int(drive[1][i] * g))
        if sys.byteorder == "big":
            out.byteswap()
        with wave.open(path, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(out.tobytes())


class Film(Canvas):
    def __init__(self, name, seconds, look=None, folder=None, bpm=120, music=True):
        super().__init__(look or Look(), (W, H), seconds)
        self.name, self.bpm, self.music = name, bpm, music
        self.folder = os.path.abspath(folder or os.path.dirname(os.path.abspath(sys.argv[0])))
        self.panels, self.cues, self.moments = [], [], []

    # --- helpers -----------------------------------------------------------------
    def beat(self, n):
        """Time of beat n (0 is the first), so cuts and sounds share one clock."""
        return n * 60.0 / self.bpm

    def cue(self, kind, t, **args):
        self.cues.append((kind, t, args))

    def _glow(self, radius=70, intensity=1.5):
        return {"type": "glow", "threshold": 0.02, "knee": 0.02, "tint": self.look.tint(), "radius": radius, "intensity": intensity}

    def _moment(self, t0, t1):
        self.moments.append(round(t0 + (t1 - t0) * 0.62, 3))

    # --- grounds -----------------------------------------------------------------
    def void(self, t0, t1, glow=0.22, x=W / 2):
        """Near-black ground with a faint accent light behind the subject, which stands at x."""
        self.solid("ink", t0, t1)
        if glow:
            self.solid("accent", t0, t1, opacity=glow, effects=[
                {"type": "mask", "shape": "ellipse", "center_x": x, "center_y": H * 0.5,
                 "half_width": 120, "half_height": 60, "feather": 620}])

    def cloth(self, t0, t1, stops=-1.2, seed=7):
        """Slow accent-colored folds, out of focus. Good behind a tilted panel."""
        self.solid("ink", t0, t1)
        span = t1 - t0
        self.solid("paper", t0, t1, effects=[
            {"type": "fractal_noise", "seed": seed, "scale_x": 330, "scale_y": 980, "octaves": 2,
             "evolution": [key(0, 0), key(span, span * 0.16)]},
            {"type": "turbulent_displace", "seed": seed + 1, "scale_x": 700, "scale_y": 520, "octaves": 2, "dx": 420, "dy": 60,
             "evolution": [key(0, 0), key(span, span * 0.1)]},
            {"type": "grade", "stops": stops, "contrast": 2.4, "pivot": 0.2, "saturation": 1, "gain": self.look.tint()},
            {"type": "blur", "radius": 10}])

    def shade(self, t0, t1, top):
        """Darken the frame from y=top down, so a caption never fights the text behind it."""
        top, ramp = even(top), 240
        self.clip({"type": "gradient", "from": self.look.ink + "00", "to": self.look.ink, "angle": 90},
                  t0, t1, [0, top - ramp, W, ramp], fade_in=8)
        self.solid("ink", t0, t1, [0, top, W, H - top], fade_in=8)

    # --- scenes ------------------------------------------------------------------
    def wordmark(self, text, t0, t1, size=330, waterline=640, sound=True, kick=None):
        """The name as a lit sign, mirrored in dark water. At kick, in seconds from t0, something heavy lands beside it."""
        self._moment(t0, t1)
        span = t1 - t0
        box = [0, waterline - size * 1.12, W, size * 1.3]
        reveal = {"ty": 40, "opacity": 0, "selector": {"shape": "ramp_up", "end": 0.45,
                  "offset": [key(0, -0.45, SNAP), key(0.7, 1)]}}
        # The capital letters stand on the waterline, so the mirror meets their feet.
        push = {"scale_x": [key(0, 1), key(span, 1.045)], "scale_y": [key(0, 1), key(span, 1.045)],
                "anchor_x": W / 2, "anchor_y": waterline}
        flip = dict(push, scale_y=[key(0, -0.86), key(span, -0.9)])
        if kick is not None:
            jolt = [key(0, 0), key(kick, 0), key(kick + 0.1, -22, SNAP), key(kick + 0.24, 0), key(kick + 0.33, -7), key(kick + 0.43, 0)]
            push = dict(push, ty=jolt)
            flip = dict(flip, ty=[dict(k, value=-k["value"]) for k in jolt])
        base = waterline - size * 1.12 + size * 1.3 / 2 + size * 0.36
        for up in (False, True):
            fx = [self._glow(80, 1.5)] if up else [
                {"type": "mask", "shape": "rounded_box", "center_x": W / 2, "center_y": waterline, "half_width": W,
                 "half_height": 10, "feather": 0, "outer_feather": size * 0.62},
                {"type": "turbulent_displace", "seed": 3, "scale_x": 260, "scale_y": 24, "octaves": 2, "dx": 46, "dy": 7,
                 "edge": "transparent", "evolution": [key(0, 0), key(span, span * 0.7)]},
                {"type": "blur", "radius": 2.5, "edge": "transparent"}, self._glow(60, 0.9)]
            box_y = box[1] + (waterline - base)
            self.text(text, t0, t1, [box[0], box_y, box[2], box[3]], size, "accent", "display", tracking=-0.01,
                      animator=reveal, transform=push if up else flip, effects=fx, opacity=1 if up else 0.5)
        self.solid("paper", t0, t1, [0, waterline + 6, W, H - waterline - 6], opacity=0.55, fade_in=20, effects=[
            {"type": "fractal_noise", "seed": 21, "scale_x": 520, "scale_y": 15, "octaves": 3,
             "evolution": [key(0, 0), key(span, span * 0.5)]},
            {"type": "grade", "stops": -2.3, "contrast": 3.2, "pivot": 0.24, "gain": self.look.tint()},
            {"type": "mask", "shape": "ellipse", "center_x": W / 2, "center_y": waterline, "half_width": 420, "half_height": 60,
             "feather": 330}], blend="add")
        if sound:
            self.cue("boom", t0 + 0.12)

    def slash(self, t, start=(330, 1080), end=(1330, 0)):
        """One bright cut across the frame; use it once or twice to mark a change."""
        length = 0.55
        self.clip({"type": "path", "viewbox": [W, H], "commands": [["M", start[0], start[1]], ["L", end[0], end[1]]],
                   "stroke": "#FFE9E2", "stroke_width": 3.5,
                   "trim_end": [key(0, 0, SNAP), key(0.2, 100)], "trim_start": [key(0.12, 0, SNAP), key(length, 100)]},
                  t, t + length, effects=[self._glow(46, 2.4)], blend="add")
        self.cue("shing", t)

    def keycaps(self, labels, t0, t1, y=900, press=None, x=W / 2):
        """Keyboard keys, for the shortcut that starts the action."""
        pad, gap, tall = 34, 14, 76
        widths = [max(tall, len(k) * 23 + 2 * pad) for k in labels]
        x -= (sum(widths) + gap * (len(labels) - 1)) / 2.0
        press = (t0 + t1) / 2 if press is None else press
        p = press - t0
        dip = [key(0, 1), key(max(0.02, p - 0.05), 1), key(p, 0.92), key(p + 0.14, 1)]
        for label, w in zip(labels, widths):
            move = {"scale_x": dip, "scale_y": dip, "anchor_x": x + w / 2, "anchor_y": y + tall / 2}
            self.solid("#191413", t0, t1, [x, y, w, tall], 16, transform=move, fade_in=6, effects=[
                {"type": "frame", "radius": 16, "border_width": 2, "border": [0.25, 0.2, 0.2, 1]}])
            self.solid("accent", press, min(t1, press + 0.3), [x, y, w, tall], 16, opacity=0.85, fade_out=12)
            self.text(label, t0, t1, [x, y, w, tall], 34, "paper", "system", weight="medium", transform=move, fade_in=6)
            x += w + gap
        self.cue("key", press, gain=0.4)

    def panel(self, content, t0, t1, yaw=-14, pitch=5, width=1500, center=(960, 545), looks=(), enter=True):
        """Show a Terminal or an image file as a sheet tilted in space.

        looks: camera stops as (time, u, v, zoom); u and v are 0..1 across the sheet and
        name the point brought to the middle of the frame. The move ends at that time.
        """
        self._moment(t0, t1)
        if isinstance(content, Canvas):
            cw, ch = content.size
            media = {"type": "comp", "path": "panel%d.json" % (len(self.panels) + 1)}
            self.panels.append((media["path"], content))
            for t in content.keys:
                self.cue("key", t0 + t)
        else:
            cw, ch = image_size(content)
            media = os.path.abspath(content)
        high = width * ch / float(cw)
        x0, y0 = center[0] - width / 2.0, center[1] - high / 2.0
        ry, rx, lens = math.radians(yaw), math.radians(pitch), 2300.0

        def place(u, v):
            x, y = (u - 0.5) * width, (v - 0.5) * high
            x, z = x * math.cos(ry), x * math.sin(ry)
            y, z = y * math.cos(rx) - z * math.sin(rx), y * math.sin(rx) + z * math.cos(rx)
            s = lens / (lens + z)
            return center[0] + x * s, center[1] + y * s

        corners = [[round(c, 2) for c in place(u, v)] for u, v in ((0, 0), (1, 0), (1, 1), (0, 1))]
        span, zoom, tx, ty = t1 - t0, [], [], []
        stops = [(0.0, 0.5, 0.5, 1.0)] + [(t - t0, u, v, z) for t, u, v, z in looks]
        last = (0.0, (1.0, 0.0, 0.0))
        for i, (t, u, v, z) in enumerate(stops):
            px, py = place(u, v)
            pose = (z, -(px - W / 2) * z, -(py - H / 2) * z)
            if i and t - last[0] > 0.62:
                for track, value in zip((zoom, tx, ty), last[1]):
                    track.append(key(t - 0.55, value, PUSH))
            for track, value in zip((zoom, tx, ty), pose):
                track.append(key(t, value, None if len(stops) == 1 else PUSH))
            if i:
                self.cue("whoosh", t0 + t - 0.2, gain=0.22)
            last = (t, pose)
        if len(stops) == 1:
            zoom.append(key(span, 1.05))
        else:
            zoom.append(key(max(span, last[0] + 0.05), last[1][0] * 1.03))
        move = {"scale_x": zoom, "scale_y": zoom, "tx": tx, "ty": ty, "anchor_x": W / 2, "anchor_y": H / 2}
        self.clip(media, t0, t1, [x0, y0, width, high], fit="stretch", audio=False if isinstance(content, Canvas) else None,
                  transform=move, fade_in=8 if enter else None, effects=[
                      {"type": "frame", "radius": 26, "border_width": 2, "border": [0.12, 0.09, 0.09, 1]},
                      {"type": "corner_pin", "corners": corners}])
        if enter:
            self.cue("whoosh", t0 + 0.1)

    def mascot(self, take, t0, t1, x=960, ground=900, height=900, start=0.0, reflect=True, sound=True, hops=()):
        """The spoor mascot: a folder that scripts/mascot3d.py rendered.

        x is the middle of the picture, ground the line it sits on, height that of the whole picture;
        the hound itself fills about four fifths of it. start skips into the act. An act that loops
        goes on until t1; any other holds its last picture. For an act that moves by hops, hops says
        where it stands before the first one and where it lands after each: hops=(2180, 1800, 1440).
        """
        self._moment(t0, t1)
        folder = os.path.abspath(os.path.join(self.folder, take))
        try:
            with open(os.path.join(folder, "take.json")) as f:
                shot = json.load(f)
        except OSError:
            sys.exit("%s has no take.json: render it with scripts/mascot3d.py render ACT %s" % (folder, take))
        lost = [i for i in range(1, shot["count"] + 1) if not os.path.exists(os.path.join(folder, "f_%04d.png" % i))]
        if lost:
            sys.exit("%s lacks %d of its %d pictures, the first is f_%04d.png" % (folder, len(lost), shot["count"], lost[0]))
        height *= shot.get("span", 1)
        width = height * shot["size"][0] / float(shot["size"][1])
        rect = [x - width / 2.0, ground - height * shot["ground"], width, height]
        moving = {"type": "image_sequence", "rate": str(shot["fps"]), "frame_origin": 1, "count": shot["count"],
                  # Bloodshot wants this path relative to the project, unlike that of a single picture.
                  "pattern": os.path.relpath(folder, self.folder).replace(os.sep, "/").replace("%", "%%") + "/f_%04d.png"}
        length, spans, t = shot["count"] / float(shot["fps"]), [], t0
        skipped = start
        while t < t1 - 0.5 / FPS:
            stop = min(t1, t + length - start)
            if stop > t:
                spans.append((moving, t, stop, start))
            t = max(t, stop)
            if not shot["loops"] and t < t1:
                spans.append((os.path.join(folder, "f_%04d.png" % shot["count"]), t, t1, 0.0))
                break
            start = 0.0
        flip = {"scale_x": 1, "scale_y": -1, "anchor_x": x, "anchor_y": ground}
        walk, jumps = [], shot.get("hops", ())
        if hops:
            if len(hops) != len(jumps) + 1:
                sys.exit("%s makes %d hops, so hops needs %d places" % (shot["act"], len(jumps), len(jumps) + 1))
            for (a, b, high), (left, right) in zip(jumps, zip(hops, hops[1:])):
                walk += [key(a - start, left - x), key(b - start, right - x)]
                if sound:
                    self.cue("whoosh", t0 + (a + b) / 2, seconds=0.3, gain=0.12)
                    self.cue("boom", t0 + b, gain=0.22 + 0.2 * high)
        wet = [{"type": "mask", "shape": "rounded_box", "center_x": W / 2, "center_y": ground, "half_width": W, "half_height": 6,
                "feather": 0, "outer_feather": height * 0.3}, {"type": "blur", "radius": 5, "edge": "transparent"}]
        for up in ((False, True) if reflect else (True,)):
            for media, a, b, skip in spans:
                move = {} if up else dict(flip)
                if walk:
                    move["tx"] = walk if a == t0 else hops[-1] - x
                c = self.clip(media, a, b, rect, fit="stretch", opacity=None if up else 0.3,
                              transform=move or None, effects=None if up else wet)
                c["in"] = frames(skip)
        if sound:
            for kind, at in MASCOT_CUES.get(shot["act"], ()):
                if t0 <= t0 + at - skipped < t1:
                    self.cue(kind, t0 + at - skipped)

    def paw(self, t0, t1, x=W / 2, y=190, size=170, turn=0, flat=1.0, opacity=None, glow=1.2, fade=10):
        """The paw of spoor's logo as a lit sign, with its middle at x, y."""
        self.clip({"type": "path", "viewbox": [100, 100], "commands": paw_path(turn, flat), "fill": self.look.accent},
                  t0, t1, [x - size / 2.0, y - size / 2.0, size, size], opacity=opacity, fade_in=fade,
                  effects=[self._glow(size * 0.3, glow)] if glow else None)

    def trail(self, t0, t1, walk, y=990, size=104, step=112, sound=True):
        """Paw prints on the floor, faint at first; each lights up when the scent reaches it.

        walk is where the nose is, as (seconds from t0, x) pairs from left to right. The prints
        cross the floor in front of the mascot, so call this after mascot().
        """
        first, last = walk[0][1], walk[-1][1]
        for i in range(int((last - first) / step) + 1):
            x = first + i * step
            (ta, xa), (tb, xb) = next(p for p in zip(walk, walk[1:]) if x <= p[1][1])
            at = t0 + ta + (tb - ta) * (x - xa) / float(xb - xa)
            spot = dict(x=x, y=y + (24 if i % 2 else -24), size=size, turn=90, flat=0.46)
            # The faint print ends once the lit one covers it: Bloodshot limits the shapes in one frame.
            self.paw(t0, min(t1, at + 8.0 / FPS), opacity=0.13, glow=0, **spot)
            if at < t1:
                self.paw(at, t1, glow=0.9, fade=8, **spot)
                if sound:
                    self.cue("key", at, gain=0.05)

    def headline(self, lines, t0, t1, size=230, x=None, y=None, align="center", font="poster", sound=True):
        """Two or three short lines of poster type. Start a line with * for the accent color."""
        self._moment(t0, t1)
        step = size * (1.04 if font == "poster" else 1.0)
        top = (H - step * len(lines)) / 2 if y is None else y
        left, width = (0, W) if align == "center" else (110 if x is None else x, W - (110 if x is None else x))
        for i, line in enumerate(lines):
            at = t0 + 0.09 * i
            pivot = W / 2 if align == "center" else left
            grow = [key(0, 1.22, SNAP), key(0.28, 1), key(t1 - at, 1.02)]
            self.text(line.lstrip("*"), at, t1, [left, top + i * step - size * 0.2, width, size * 1.44], size,
                      "accent" if line.startswith("*") else "paper", font, align, fade_in=5,
                      transform={"scale_x": grow, "scale_y": grow, "anchor_x": pivot, "anchor_y": top + (i + 0.5) * step},
                      effects=[self._glow(60, 0.7)] if line.startswith("*") else None)
        if sound:
            self.cue("boom", t0, gain=0.6)

    def caption(self, lines, t0, t1, size=120):
        """A headline at the lower left, over a panel that keeps moving."""
        top = H - 70 - size * 1.04 * len(lines)
        self.shade(t0, t1, top)
        self.headline(lines, t0 + 0.05, t1, size, 96, top, "left", sound=False)

    def stat(self, value, label, note, t0, t1, size=460):
        """One number that carries the claim, what it counts and where it comes from."""
        self._moment(t0, t1)
        self.headline([value], t0, t1, size, y=170)
        self.moments.pop()
        self.text(label, t0 + 0.15, t1, [0, 690, W, 130], 92, "paper", "poster", fade_in=8)
        if note:
            self.text(note, t0 + 0.3, t1, [0, 842, W, 60], 34, "dim", fade_in=10)

    def end_card(self, name, tagline, link, t0, t1, note=None, size=300, kick=None):
        """Name, one line, one place to go. Hold it at least 2.5 seconds."""
        self.wordmark(name, t0, t1, size, 520, kick=kick)
        self.text(tagline, t0 + 0.5, t1, [0, 690, W, 80], 50, "paper", "system", weight="medium", fade_in=14)
        self.text(link, t0 + 0.75, t1, [0, 796, W, 70], 44, "accent", fade_in=14)
        if note:
            self.text(note, t0 + 0.9, t1, [0, 886, W, 50], 30, "dim", fade_in=14)

    # --- output ------------------------------------------------------------------
    def finish(self):
        """Edge falloff and a light grain over everything."""
        end = self.seconds
        self.solid("#000000", 0, end, opacity=0.5, effects=[
            {"type": "mask", "shape": "ellipse", "center_x": W / 2, "center_y": H / 2, "half_width": 900, "half_height": 520,
             "feather": 420, "invert": True}])
        self.clip({"type": "adjustment"}, 0, end, effects=[{"type": "film_grain", "amount": 0.45, "size": 1.2, "seed": 5}])

    def build(self, sound=True, blur=False):
        os.makedirs(self.folder, exist_ok=True)
        for path, panel in self.panels:
            save(os.path.join(self.folder, path), panel.project())
        doc = self.project()
        if blur:
            doc["shutter_deg"], doc["shutter_samples"] = 180, 8
        if sound:
            mix = Sound(self.seconds)
            if self.music:
                mix.bed(0, self.seconds, self.bpm)
            for kind, t, args in self.cues:
                getattr(mix, kind)(t, **args)
            mix.write(os.path.join(self.folder, "audio.wav"))
            doc["media"]["sound"] = "audio.wav"
            doc["clips"].append({"id": "soundc", "src": "sound", "track": self.count, "at": 0, "in": 0,
                                 "duration": frames(self.seconds)})
        path = os.path.join(self.folder, "project.json")
        save(path, doc)
        run(["bloodshot", "project", "validate", path])
        for name in [path] + [os.path.join(self.folder, p) for p, _ in self.panels]:
            for clip in json.loads(run(["bloodshot", "project", "measure", name])).get("clips", {}).values():
                if clip["overflow"]["width"] > 1:
                    with open(name) as f:
                        text = json.load(f)["media"][clip["src"]]["text"]
                    sys.exit("%r is %d px too wide for its place: shorten it or pass a smaller size" % (text, clip["overflow"]["width"]))
        return path

    def main(self):
        what = sys.argv[1] if len(sys.argv) > 1 else "stills"
        if what not in ("stills", "still", "draft", "render") or (what == "still" and len(sys.argv) < 3):
            sys.exit(__doc__)
        stay_outside_repository(self.folder)
        self.finish()
        if what == "still":
            project, t = self.build(sound=False), float(sys.argv[2])
            out = os.path.join(self.folder, "still-%06.2f.png" % t)
            still(project, t, out)
            print(out)
        elif what == "stills":
            project = self.build(sound=False)
            times = []
            for t in sorted(self.moments + [0.4, self.seconds - 0.1]):
                if not times or t - times[-1] > 0.5:
                    times.append(round(t, 2))
            with tempfile.TemporaryDirectory() as tmp:
                names = [os.path.join(tmp, "%06.2fs.png" % t) for t in times]
                with ThreadPoolExecutor(3) as pool:
                    list(pool.map(lambda p: still(project, *p), zip(times, names)))
                out = os.path.join(self.folder, "stills.png")
                run(["bloodshot", "sheet", "--in", ",".join(names), "--cols", "3", "--tile-w", "640", "--labels", "--out", out])
            print("%s\ntimes: %s" % (out, ", ".join("%.2f" % t for t in times)))
        else:
            self.render(final=what == "render")

    def render(self, final):
        project = self.build(blur=final)
        movie = os.path.join(self.folder, self.name + (".mp4" if final else "-draft.mp4"))
        run(["bloodshot", "project", "render", project, "-o", movie, "--codec", "h264", "--quality", "17", "--replace"])
        # Flashes over the WCAG 2.3.1 limit can cause seizures, so a failed check blocks delivery.
        done = subprocess.run(["bloodshot", "qa", "--video", movie, "--check-audio", "--json"], capture_output=True, text=True)
        report = os.path.join(self.folder, "qa.json")
        save(report, parse(done.stdout or done.stderr))
        print("%s\n%.1f MB, flash and sound checks %s (%s)" % (movie, os.path.getsize(movie) / 1e6,
              "FAILED" if done.returncode else "passed", report))
        sys.exit(1 if done.returncode else 0)


def save(path, doc):
    with open(path, "w") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)


def parse(text):
    try:
        return json.loads(text)
    except ValueError:
        return {"output": text}


def run(args):
    if not shutil.which(args[0]):
        sys.exit("%s is not installed; run scripts/check_deps.sh" % args[0])
    done = subprocess.run(args, capture_output=True, text=True)
    if done.returncode:
        sys.exit("%s\n%s%s" % (" ".join(args[:4]), done.stdout, done.stderr))
    return done.stdout


def still(project, t, out):
    run(["bloodshot", "project", "still", project, "--at", "f%d" % frames(t), "-o", out, "--replace"])


def image_size(path):
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", path])
    return [int(v) for v in out.strip().split(",")[:2]]


def stay_outside_repository(folder):
    """Films leave hundreds of megabytes of drafts behind; keep them out of the user's code."""
    probe = folder
    while not os.path.isdir(probe):
        probe = os.path.dirname(probe)
    done = subprocess.run(["git", "-C", probe, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if done.returncode == 0:
        sys.exit("%s is inside the repository %s. Make the video in a folder outside it, such as ~/Movies."
                 % (folder, done.stdout.strip()))


def new(folder, starter):
    folder = os.path.abspath(os.path.expanduser(folder))
    stay_outside_repository(folder)
    target, here = os.path.join(folder, "video.py"), os.path.dirname(os.path.abspath(__file__))
    if os.path.exists(target):
        sys.exit("%s already exists" % target)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(here, "..", "assets", starter)) as f:
        text = f.read().replace("@SCRIPTS@", here).replace("@FOLDER@", folder)
    with open(target, "w") as f:
        f.write(text)
    print(target)


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or sys.argv[1] != "new" or sys.argv[3:] not in ([], ["mascot"]):
        sys.exit(__doc__)
    new(sys.argv[2], "starter-mascot.py" if sys.argv[3:] else "starter.py")
