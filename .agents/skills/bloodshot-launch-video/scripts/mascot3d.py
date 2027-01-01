"""mascot3d: the spoor mascot in 3D, as transparent picture sequences for a Bloodshot film.

The model, its materials, its lights and its acts are all in this file; there is no
.blend to keep. Blender does the rendering, so this needs Blender 4.2 or newer, or the
`bpy` package in the Python that runs it.

    python3 mascot3d.py acts                          what it can do, with lengths
    python3 mascot3d.py still search 1.2 out.png      one picture of an act
    python3 mascot3d.py sheet out.jpg                 four sides and one pose of each act
    python3 mascot3d.py render search FOLDER          the act, FOLDER/f_0001.png and on
    python3 mascot3d.py blend search out.blend        a scene to open and adjust by hand

Options, after the rest: --size 1280x1080, --fps 30, --samples 48, --yaw 0 (degrees the
camera walks around it), --light red|soft, --frames 1-40 (render a part of an act).
"""
import array
import json
import math
import os
import shutil
import subprocess
import sys

try:
    import bpy
    from mathutils import Matrix, Vector
except ImportError:
    bpy = None

# The colors of docs/assets/mascot-*.svg.
RED, HAT, DARK, INK = "#dc1f3a", "#c81832", "#8d0d21", "#111010"
WHITE, TAN, CREAM, BROWN = "#fffdf9", "#d9974f", "#f3cf9d", "#6d3522"

# --- acting ------------------------------------------------------------------------
# A pose is a set of controls, all 0 at rest. Rotations are in degrees.
#   body_x/y/z, lean    move the body; lean tips it forward
#   head_yaw/nod/tilt   turn to its left, look down, tip to its left
#   head_low, head_out  lower the head, and stretch the neck forward, in units (it is 4.1 tall)
#   ear_l, ear_r        lift an ear out to the side; ear_f swings both forward
#   lid_l, lid_r        1 closes an eye; 0.45 is its usual tired look. brow raises both brows
#   gaze_x, gaze_y      where the pupils point, -1 to 1
#   glass               0 the glass is down at its side, 1 it is at the left eye
#   stow                1 puts the glass away, for acts that need both paws
#   paws                1 stretches the free front paws out on the ground
#   sheet               0 no file, 1 it holds one up with the matching line in red
#   turn                turns the whole body toward the left of the picture
#   up, out, tap        its right paw: 1 raised, 1 stretched out to its right, 1 down on what is beside it
#   mouth               1 opens it; wag swings the tail; squash flattens the body, volume kept
REST = {"lid_l": 0.12, "lid_r": 0.45}
DOWN = {"stow": 1, "lean": 10, "head_low": 0.66, "head_out": 0.8, "head_nod": -2, "paws": 0.6, "lid_l": 0.8, "lid_r": 0.8, "ear_f": -8}
SHOCK = {"lid_l": 0.0, "lid_r": 0.0, "brow": 1, "ear_l": 58, "ear_r": 62, "head_nod": -6, "lean": -5}
LYING = {"stow": 1, "paws": 1, "lean": 6, "head_low": 0.98, "head_out": 0.6, "head_nod": -4, "squash": 0.16, "lid_l": 0.3, "lid_r": 1, "ear_l": 4, "ear_r": 4}


def ease(u):
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def blink(t, at):
    """Shut fast, open slower."""
    d = t - at
    if d < 0 or d > 0.28:
        return 0.0
    return d / 0.07 if d < 0.07 else 1.0 if d < 0.1 else 1 - (d - 0.1) / 0.18


ACTS = {
    # name: (seconds, loops, what happens, [(time, pose), ...])
    "idle": (4.0, True, "breathes, blinks and looks around; loops", [
        (0.0, {}), (1.1, {"head_yaw": 9, "gaze_x": 0.7, "head_tilt": 2}), (1.9, {"head_yaw": 9, "gaze_x": 0.6, "head_tilt": 2}),
        (2.5, {"head_yaw": -8, "gaze_x": -0.7, "head_tilt": -3}), (3.3, {"head_yaw": -8, "gaze_x": -0.6, "head_tilt": -3}), (4.0, {})]),
    "search": (3.2, False, "raises the magnifying glass and sweeps it over what it looks at", [
        (0.0, {}), (0.35, {"head_nod": 7, "lean": 3, "squash": 0.04}),
        (0.75, {"glass": 1, "lean": 5, "head_nod": -2, "lid_l": 0.0, "lid_r": 0.6, "brow": 0.4}),
        (1.15, {"glass": 1, "lean": 7, "lid_l": 0.12, "lid_r": 0.5, "head_nod": 1}),
        (1.8, {"glass": 1, "lean": 9, "lid_l": 0.12, "lid_r": 0.5, "head_yaw": 13, "gaze_x": 0.8, "head_nod": 3}),
        (2.7, {"glass": 1, "lean": 9, "lid_l": 0.12, "lid_r": 0.5, "head_yaw": -12, "gaze_x": -0.8, "head_nod": 3}),
        (3.2, {"glass": 1, "lean": 7, "lid_l": 0.12, "lid_r": 0.5})]),
    "sniff": (3.0, False, "puts its nose to the ground, follows a scent to its left and looks up", [
        (0.0, {"stow": 1}), (0.5, dict(DOWN, head_yaw=-26, body_x=-0.2)), (0.95, dict(DOWN, head_yaw=-14, head_low=0.74)),
        (1.4, dict(DOWN, head_yaw=2)), (1.85, dict(DOWN, head_yaw=14, head_low=0.74)), (2.2, dict(DOWN, head_yaw=24, body_x=0.2)),
        (2.5, {"stow": 1, "lean": 8, "head_yaw": 20, "head_nod": -8, "lid_l": 0.0, "lid_r": 0.0, "brow": 1, "ear_l": 30, "ear_r": 30, "body_x": 0.15}),
        (3.0, {"stow": 1, "lean": 6, "head_yaw": 20, "head_nod": -3, "lid_l": 0.02, "lid_r": 0.1, "brow": 0.8, "ear_l": 8, "ear_r": 8, "body_x": 0.15})]),
    "found": (2.6, False, "jumps up, happy, and shows the file with the matching line in red", [
        (0.0, {}), (0.25, {"squash": 0.16, "head_nod": 14, "lid_l": 0.5, "lid_r": 0.5}),
        (0.55, {"body_z": 0.42, "squash": -0.1, "head_nod": -12, "ear_l": 62, "ear_r": 62, "smile": 1, "mouth": 1, "sheet": 0.7}),
        (0.85, {"squash": 0.12, "sheet": 1, "smile": 1, "mouth": 1, "ear_l": -4, "ear_r": -4, "head_nod": 5}),
        (1.15, {"sheet": 1, "smile": 1, "mouth": 1, "head_tilt": 5}),
        (1.85, {"sheet": 1, "smile": 1, "mouth": 1, "head_tilt": -5}), (2.6, {"sheet": 1, "smile": 1, "mouth": 0.8, "head_tilt": 4})]),
    "lost": (2.8, False, "lowers the glass, tips its head and lifts one ear: nothing there", [
        (0.0, {"glass": 1, "lean": 7, "lid_r": 0.5}), (0.5, {"glass": 1, "lean": 9, "head_yaw": 10, "lid_r": 0.5}),
        (0.95, {"head_nod": -3, "lid_l": 0.0, "lid_r": 0.0, "brow": 0.6}),
        (1.35, {"head_tilt": 14, "ear_r": 78, "lid_l": 0.0, "lid_r": 0.0, "brow": 1, "frown": 1, "gaze_y": 0.3}),
        (2.2, {"head_tilt": 14, "ear_r": 74, "lid_l": 0.0, "lid_r": 0.0, "brow": 1, "frown": 1, "gaze_x": 0.7, "gaze_y": 0.3}),
        (2.8, {"head_tilt": 12, "ear_r": 70, "lid_l": 0.05, "lid_r": 0.2, "brow": 0.8, "frown": 1})]),
    "guard": (4.0, True, "lies with its chin down and one eye open, the daemon; loops", [
        (0.0, dict(LYING)), (1.3, dict(LYING, gaze_x=0.8, ear_l=18)), (1.9, dict(LYING, gaze_x=0.8, ear_l=4)),
        (2.6, dict(LYING, gaze_x=-0.8)), (3.3, dict(LYING, gaze_x=-0.7)), (4.0, dict(LYING))]),
    # Acts that touch the film: each moves by hops, and its paw lands at a known time.
    "arrive": (2.9, False, "hops half into the picture, peeks at what it reads, hops closer and tips its head", [
        (0.0, {"turn": 34, "lean": 4}), (0.5, {"turn": 34, "lean": 4}),
        (0.8, {"turn": 26, "head_yaw": -10, "head_nod": -8, "gaze_x": -0.9, "gaze_y": 0.3, "lid_l": 0.0, "lid_r": 0.1, "brow": 1, "lean": 2}),
        (1.12, {"turn": 26, "head_yaw": -10, "head_nod": -8, "gaze_x": -0.9, "gaze_y": 0.3, "lid_l": 0.0, "lid_r": 0.1, "brow": 1, "lean": 2}),
        (1.3, {"turn": 30, "lean": 4, "lid_r": 0.3}), (1.72, {"turn": 30, "lean": 4, "lid_r": 0.3}),
        (2.0, {"turn": 10, "head_yaw": -16, "head_nod": -4, "gaze_x": -0.5, "lid_r": 0.25}),
        (2.3, {"turn": 8, "head_yaw": -20, "head_nod": -7, "head_tilt": -12, "ear_l": 46, "gaze_x": -0.8, "gaze_y": 0.4, "lid_l": 0.0, "lid_r": 0.1, "brow": 1}),
        (2.9, {"turn": 8, "head_yaw": -20, "head_nod": -7, "head_tilt": -12, "ear_l": 40, "gaze_x": -0.8, "gaze_y": 0.4, "lid_l": 0.0, "lid_r": 0.1, "brow": 1})]),
    "poke": (3.2, False, "hops up to a word, pushes it with a paw, jumps back and looks at you", [
        (0.0, {"turn": 8, "head_yaw": -20, "head_nod": -7, "head_tilt": -12, "ear_l": 40, "gaze_x": -0.8, "gaze_y": 0.4, "lid_l": 0.0, "lid_r": 0.1, "brow": 1}),
        (0.3, {"turn": 26, "lean": 6, "gaze_x": -0.6}), (0.78, {"turn": 26, "lean": 4, "gaze_x": -0.8, "up": 0.35}),
        (1.06, {"turn": 16, "lean": -3, "up": 1, "head_tilt": 6, "head_yaw": -14, "gaze_x": -1, "lid_l": 0.3, "lid_r": 0.5}),
        (1.24, {"turn": 30, "lean": 12, "out": 1, "head_yaw": -12, "gaze_x": -1, "squash": 0.05}),
        (1.38, {"turn": 30, "lean": 11, "out": 0.95, "head_yaw": -12, "gaze_x": -1}),
        (1.6, dict(SHOCK, turn=16, head_yaw=-14, gaze_x=-1, up=0.5)),
        (1.95, dict(SHOCK, turn=12, head_yaw=-18, gaze_x=-1, gaze_y=-0.8, head_nod=8, ear_l=26, ear_r=26, frown=1, lean=2)),
        (2.35, {"turn": 10, "head_yaw": -18, "head_nod": 10, "gaze_x": -1, "gaze_y": -0.8, "lid_l": 0.05, "lid_r": 0.15, "brow": 1, "frown": 1}),
        (2.6, {"turn": -14, "head_yaw": -4, "head_nod": 3, "head_tilt": 8, "gaze_y": 0.2, "lid_l": 0.0, "lid_r": 0.0, "brow": 1, "frown": 1, "ear_l": -5, "ear_r": -5}),
        (3.2, {"turn": -14, "head_yaw": -4, "head_nod": 4, "head_tilt": 9, "gaze_y": 0.2, "lid_l": 0.05, "lid_r": 0.1, "brow": 1, "frown": 1, "ear_l": -6, "ear_r": -6})]),
    "press": (6.0, False, "hops to a key, presses it with a paw, then reads the answer with its glass", [
        (0.0, {"turn": 34, "lean": 4}), (1.3, {"turn": 34, "lean": 4}), (1.5, {"turn": 6, "head_nod": 8, "head_yaw": -14, "gaze_x": -0.8, "gaze_y": -0.6, "up": 0.2}),
        (1.82, {"turn": 2, "up": 1, "lean": -6, "head_nod": -5, "head_tilt": 8, "lid_l": 0.0, "lid_r": 0.1, "brow": 1}),
        (2.0, {"turn": 10, "tap": 1, "lean": 12, "head_nod": 10, "squash": 0.12, "lid_l": 0.75, "lid_r": 0.8}),
        (2.16, {"turn": 10, "tap": 1, "lean": 10, "head_nod": 6, "squash": 0.04, "lid_l": 0.3, "lid_r": 0.4}),
        (2.45, dict(SHOCK, turn=18, head_yaw=-10, head_nod=-16, gaze_x=-0.8, gaze_y=0.8, ear_l=44, ear_r=44)),
        (2.75, {"turn": 16, "head_nod": -12, "head_yaw": -8, "gaze_x": -0.8, "gaze_y": 0.8, "lid_l": 0, "lid_r": 0.1, "brow": 1}),
        (3.15, {"turn": 14, "glass": 1, "lean": 5, "head_nod": -11, "lid_l": 0.0, "lid_r": 0.6, "brow": 0.4, "gaze_y": 0.5}),
        (3.7, {"turn": 24, "glass": 1, "lean": 10, "head_nod": -10, "head_tilt": 6, "lid_l": 0.1, "lid_r": 0.55, "gaze_x": -0.8, "gaze_y": 0.4}),
        (4.5, {"turn": 2, "glass": 1, "lean": 10, "head_nod": -12, "head_tilt": -6, "lid_l": 0.1, "lid_r": 0.55, "gaze_x": 0.7, "gaze_y": 0.5}),
        (5.2, {"turn": 20, "glass": 1, "lean": 9, "head_nod": -6, "lid_l": 0.05, "lid_r": 0.5, "gaze_x": -0.6}),
        (5.55, {"turn": 4, "glass": 1, "lean": 4, "head_nod": 7, "lid_l": 0.0, "lid_r": 0.6, "brow": 0.5}),
        (6.0, {"turn": 2, "glass": 1, "lean": 5, "head_nod": -2, "lid_l": 0.0, "lid_r": 0.6, "brow": 0.5})]),
    "reach": (3.0, False, "jumps with the file, lands hard and watches what lights up around it", [
        (0.0, {"turn": -6, "head_nod": 6}), (0.3, {"turn": -6, "head_nod": 14, "lid_l": 0.5, "lid_r": 0.5}),
        (0.62, {"head_nod": -14, "smile": 1, "mouth": 1, "sheet": 0.8}),
        (0.92, {"turn": 4, "sheet": 1, "head_nod": 6, "lid_l": 0.3, "lid_r": 0.4}),
        (1.15, {"turn": 16, "sheet": 1, "head_yaw": -14, "head_nod": 8, "gaze_x": -0.6, "gaze_y": -0.7, "lid_l": 0.0, "lid_r": 0.05, "brow": 1, "ear_l": 24, "ear_r": 24}),
        (1.75, {"turn": 30, "sheet": 1, "head_yaw": -24, "head_nod": 5, "gaze_x": -1, "gaze_y": -0.5, "lid_l": 0.0, "lid_r": 0.05, "brow": 1, "ear_l": 8, "ear_r": 8}),
        (2.1, {"turn": 0, "sheet": 1, "smile": 1, "mouth": 1, "head_tilt": 7, "head_nod": -5}),
        (2.55, {"turn": 0, "sheet": 1, "smile": 1, "mouth": 1, "head_tilt": -6}), (3.0, {"turn": 0, "sheet": 1, "smile": 1, "mouth": 0.9, "head_tilt": 5})]),
    "settle": (3.6, False, "hops in, yawns, lies down and keeps one eye open", [
        (0.0, {"stow": 1, "turn": 36, "lean": 4}), (1.0, {"stow": 1, "turn": 34, "lean": 4}), (1.3, {"stow": 1, "turn": 4, "lid_l": 0.5, "lid_r": 0.6}),
        (1.65, {"stow": 1, "turn": 2, "head_nod": -20, "lean": -4, "mouth": 1.5, "lid_l": 1, "lid_r": 1, "ear_l": 18, "ear_r": 18, "squash": -0.06}),
        (1.9, {"stow": 1, "turn": 2, "head_nod": -18, "lean": -4, "mouth": 1.5, "lid_l": 1, "lid_r": 1, "ear_l": 14, "ear_r": 14, "squash": -0.06}),
        (2.35, dict(LYING, lid_l=0.95, lid_r=1)), (2.8, dict(LYING, lid_l=0.95, lid_r=1, ear_l=2)),
        (2.96, dict(LYING, lid_l=0.0, lid_r=1, ear_l=26, brow=0.5)), (3.3, dict(LYING, lid_l=0.1, lid_r=1, ear_l=8, gaze_x=0.1)), (3.6, dict(LYING, lid_l=0.18, lid_r=1))]),
}

# When each act leaves the ground and lands, and how high it goes: (from, to, units).
HOPS = {"arrive": ((0.06, 0.48, 0.7), (1.26, 1.72, 0.75)), "poke": ((0.34, 0.68, 0.5), (1.42, 1.7, 0.4)),
        "press": ((0.5, 0.86, 0.75), (0.96, 1.3, 0.6)), "reach": ((0.34, 0.86, 1.15),), "settle": ((0.1, 0.48, 0.75), (0.58, 0.94, 0.7))}


def hopping(act, t):
    """Height, squash and loose ears of the hops of an act at a time."""
    z = squash = ears = 0.0
    for a, b, high in HOPS.get(act, ()):
        k = min(1.0, high / 0.7)
        if a - 0.16 < t < a + 0.02:
            squash += 0.13 * k * math.sin(math.pi * (t - a + 0.16) / 0.18)
        if a <= t < b:
            u = (t - a) / (b - a)
            z += 4 * high * u * (1 - u)
            squash -= 0.1 * k * math.sin(math.pi * min(1.0, u * 1.3))
            ears += 52 * k * ease((u - 0.3) / 0.6)
        elif b <= t < b + 0.6:
            d = t - b
            squash += 0.17 * k * math.exp(-8 * d) * math.cos(15 * d)
            ears += 52 * k * math.exp(-6 * d) * math.cos(11 * d)
    return z, squash, ears


def pose_at(act, t):
    """The controls of an act at a time, with the breathing, blinks and tail that never stop."""
    seconds, loops, _, keys = ACTS[act]
    t = t % seconds if loops else min(t, seconds)
    before = max((k for k in keys if k[0] <= t), key=lambda k: k[0])
    after = min((k for k in keys if k[0] >= t), key=lambda k: k[0])
    a, b = dict(REST, **before[1]), dict(REST, **after[1])
    u = (t - before[0]) / (after[0] - before[0]) if after[0] > before[0] else 1.0
    late = {"ear_l", "ear_r"}  # the ears hang loose, so they arrive last
    pose = {}
    for name in set(a) | set(b):
        v = max(0.0, (u - 0.18) / 0.82) if name in late else u
        pose[name] = a.get(name, 0.0) + (b.get(name, 0.0) - a.get(name, 0.0)) * ease(v)
    wave = math.sin(2 * math.pi * t / (seconds / round(seconds / 2.0)))  # whole breaths, so loops close
    pose["squash"] = pose.get("squash", 0.0) + 0.012 * wave
    happy = pose.get("smile", 0.0)
    beats = round(seconds * (3.0 if any("smile" in k[1] for k in keys) else 1.0))
    pose["wag"] = pose.get("wag", 0.0) + (7 + 20 * happy) * math.sin(2 * math.pi * t * beats / seconds)
    shut = max(blink(t, at) for at in (seconds * 0.22, seconds * 0.72))
    if not happy:
        pose["lid_l"], pose["lid_r"] = max(pose["lid_l"], shut), max(pose["lid_r"], shut)
    z, squash, ears = hopping(act, t)
    for name, more in (("body_z", z), ("squash", squash), ("ear_l", ears), ("ear_r", ears)):
        pose[name] = pose.get(name, 0.0) + more
    return pose


# --- model -------------------------------------------------------------------------
# Blender axes: it faces -Y, its left is +X, up is +Z. It sits 4 units tall on Z = 0.
def linear(color, alpha=1.0):
    out = []
    for i in (1, 3, 5):
        c = int(color[i:i + 2], 16) / 255.0
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return (*out, alpha)


class Model:
    def __init__(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.scene = bpy.context.scene
        self.materials, self.parts, self.bones = {}, {}, {}

    def material(self, name, color, rough=0.55, fuzz=0.0, coat=0.0, **inputs):
        """Molded toy: satin, a little light under the skin, felt where fuzz is set."""
        m = bpy.data.materials.new(name)
        if bpy.app.version < (5, 0, 0):  # later ones always have nodes
            m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        values = {"Base Color": linear(color), "Roughness": rough, "Sheen Weight": fuzz, "Sheen Roughness": 0.4,
                  "Coat Weight": coat, "Coat Roughness": 0.08, **inputs}
        for key, value in values.items():
            b.inputs[key].default_value = value
        if fuzz:  # a fine grain, so felt does not look like plastic
            nodes, links = m.node_tree.nodes, m.node_tree.links
            noise, bump, where = nodes.new("ShaderNodeTexNoise"), nodes.new("ShaderNodeBump"), nodes.new("ShaderNodeTexCoord")
            noise.inputs["Scale"].default_value, noise.inputs["Detail"].default_value = 55, 4
            bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.35, 0.02
            links.new(where.outputs["Object"], noise.inputs["Vector"])
            links.new(noise.outputs["Fac"], bump.inputs["Height"])
            links.new(bump.outputs["Normal"], b.inputs["Normal"])
        self.materials[name] = m
        return m

    def bone(self, name, at, parent=None):
        """A pivot: turning it turns everything that hangs from it."""
        e = bpy.data.objects.new(name, None)
        self.scene.collection.objects.link(e)
        if parent:
            e.parent = self.bones[parent]
            e.location = Vector(at) - self.world(parent)
        else:
            e.location = at
        e["rest"] = list(e.location)
        self.bones[name] = e
        return e

    def world(self, name):
        e, at = self.bones[name], Vector((0, 0, 0))
        while e:
            at += Vector(e["rest"])
            e = e.parent
        return at

    def add(self, name, verts, faces, bone, material, smooth=True, subdivide=0):
        """Vertices are given in world space at rest, then hung from a bone."""
        mesh, origin = bpy.data.meshes.new(name), self.world(bone)
        mesh.from_pydata([tuple(Vector(v) - origin) for v in verts], [], faces)
        mesh.update()
        mesh.materials.append(self.materials[material])
        if smooth:
            mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        o = bpy.data.objects.new(name, mesh)
        self.scene.collection.objects.link(o)
        o.parent = self.bones[bone]
        if subdivide:
            mod = o.modifiers.new("smooth", "SUBSURF")
            mod.levels = mod.render_levels = subdivide
        self.parts[name] = o
        return o

    def blob(self, name, at, size, bone, material, shape=None, rings=40, cuts=64, keep=None):
        """An ellipsoid. shape(x, y, z) moves the points of the unit sphere; keep(x, y, z) trims it."""
        verts, faces = [], []
        for i in range(rings + 1):
            a = math.pi * i / rings
            for j in range(cuts):
                b = 2 * math.pi * j / cuts
                p = (math.sin(a) * math.cos(b), math.sin(a) * math.sin(b), math.cos(a))
                q = shape(*p) if shape else p
                verts.append((at[0] + q[0] * size[0], at[1] + q[1] * size[1], at[2] + q[2] * size[2]))
        unit = lambda k: (math.sin(math.pi * (k // cuts) / rings) * math.cos(2 * math.pi * (k % cuts) / cuts),
                          math.sin(math.pi * (k // cuts) / rings) * math.sin(2 * math.pi * (k % cuts) / cuts),
                          math.cos(math.pi * (k // cuts) / rings))
        for i in range(rings):
            for j in range(cuts):
                f = (i * cuts + j, (i + 1) * cuts + j, (i + 1) * cuts + (j + 1) % cuts, i * cuts + (j + 1) % cuts)
                if keep is None or all(keep(*unit(k)) for k in f):
                    faces.append(f)
        o = self.add(name, verts, faces, bone, material)
        return o

    def tube(self, name, points, radii, bone, material, sides=20, flat=1.0, steps=10, side_hint=None):
        """A rounded tube through the points; flat < 1 presses it like a ribbon, broad along side_hint."""
        pts = [Vector(p) for p in points]
        radii = radii if isinstance(radii, (list, tuple)) else [radii] * len(pts)
        line = []
        for i in range(len(pts) - 1):
            p0, p1, p2, p3 = pts[max(0, i - 1)], pts[i], pts[i + 1], pts[min(len(pts) - 1, i + 2)]
            r0, r1, r2, r3 = radii[max(0, i - 1)], radii[i], radii[i + 1], radii[min(len(pts) - 1, i + 2)]
            curve = lambda a, b, c, d, u: 0.5 * (2 * b + (c - a) * u + (2 * a - 5 * b + 4 * c - d) * u * u + (3 * b - a - 3 * c + d) * u ** 3)
            for s in range(steps if i < len(pts) - 2 else steps + 1):
                line.append((curve(p0, p1, p2, p3, s / steps), curve(r0, r1, r2, r3, s / steps)))
        rows = []
        for i, (p, r) in enumerate(line):
            ahead = (line[min(i + 1, len(line) - 1)][0] - line[max(i - 1, 0)][0]).normalized()
            rows.append((p, r, ahead))
        first, last = rows[0], rows[-1]
        cap = [(math.cos(a), math.sin(a)) for a in (math.pi / 2 * k / 5 for k in range(5))]
        rows = [(first[0] - first[2] * first[1] * s, max(1e-4, first[1] * c), first[2]) for c, s in reversed(cap[1:])] + rows
        rows += [(last[0] + last[2] * last[1] * s, max(1e-4, last[1] * c), last[2]) for c, s in cap[1:]]
        side = Vector(side_hint) if side_hint else first[2].orthogonal()
        verts, faces = [], []
        for p, r, ahead in rows:
            side = (side - ahead * side.dot(ahead)).normalized()
            up = ahead.cross(side)
            for j in range(sides):
                a = 2 * math.pi * j / sides
                verts.append(p + side * math.cos(a) * r + up * math.sin(a) * r * flat)
        for i in range(len(rows) - 1):
            for j in range(sides):
                faces.append((i * sides + j, i * sides + (j + 1) % sides, (i + 1) * sides + (j + 1) % sides, (i + 1) * sides + j))
        faces += [tuple(range(sides))[::-1], tuple(range(len(verts) - sides, len(verts)))]
        return self.add(name, verts, faces, bone, material)

    def melt(self, name, voxel=0.045, rounds=14):
        """Fuse the overlapping blobs of a part into one soft skin."""
        o = self.parts[name]
        mod = o.modifiers.new("fuse", "REMESH")
        mod.mode, mod.voxel_size, mod.use_smooth_shade = "VOXEL", voxel, True
        mod = o.modifiers.new("soften", "SMOOTH")
        mod.factor, mod.iterations = 0.5, rounds
        self.bake(o)

    def bake(self, o):
        """Apply the modifiers, so nothing is computed again for each picture."""
        bpy.context.view_layer.update()
        kept = list(o.data.materials)
        mesh = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        o.modifiers.clear()
        o.data = mesh
        mesh.materials.clear()
        for m in kept:
            mesh.materials.append(m)
        mesh.polygons.foreach_set("material_index", [0] * len(mesh.polygons))
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))

    def join(self, name, others):
        """Add the blobs of other parts, on the same bone, to a part."""
        verts, faces = [], []
        for part in [name] + others:
            mesh, base = self.parts[part].data, len(verts)
            verts += [v.co[:] for v in mesh.vertices]
            faces += [tuple(base + i for i in p.vertices) for p in mesh.polygons]
        for part in others:
            bpy.data.objects.remove(self.parts.pop(part))
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        mesh.materials.append(self.parts[name].data.materials[0])
        self.parts[name].data = mesh

    def front(self, part, x, z, out=0.0):
        """The point of a part that the front camera sees at x, z, moved out toward it."""
        o, origin = self.parts[part], self.world(self.parts[part].parent.name)
        hit, at, _, _ = o.ray_cast(Vector((x, -9, z)) - origin, Vector((0, 1, 0)))
        if not hit:
            raise ValueError("%s has nothing at x=%.2f z=%.2f" % (part, x, z))
        return at + origin + Vector((0, -out, 0))


def hound():
    """Build the mascot. Every size follows docs/assets/mascot-base.svg, 90 px to the unit."""
    m = Model()
    m.material("tan", TAN, 0.62, fuzz=0.2)
    m.material("cream", CREAM, 0.62, fuzz=0.2)
    m.material("brown", BROWN, 0.65, fuzz=0.2)
    m.material("hat", HAT, 0.75, fuzz=0.25)
    m.material("dark", DARK, 0.7, fuzz=0.06)
    m.material("lacquer", DARK, 0.28, coat=0.8)
    m.material("ink", INK, 0.18, coat=1.0)
    m.material("line", "#3f1c12", 0.6)
    m.material("stroke", INK, 0.7)
    m.material("white", WHITE, 0.3, coat=0.5, **{"Emission Color": linear(WHITE), "Emission Strength": 0.22})
    m.material("spark", WHITE, 0.3, **{"Emission Color": linear(WHITE), "Emission Strength": 1.0})
    m.material("paper", WHITE, 0.7)
    m.material("red", RED, 0.55)

    m.bone("root", (0, 0, 0))
    m.bone("body", (0, 0.1, 0.15), "root")
    m.bone("head", (0, 0.05, 1.35), "body")
    m.bone("tail", (-0.2, 0.55, 0.3), "root")

    # Body: a pear that sits, with its feet out in front.
    pear = lambda x, y, z: (x * (1 - 0.22 * z), y * (1 - 0.2 * z), max(z, -0.8))
    m.blob("torso", (0, 0.12, 0.68), (0.88, 0.8, 0.86), "body", "brown", pear)
    m.blob("belly", (0, -0.2, 0.52), (0.52, 0.56, 0.6), "body", "tan", lambda x, y, z: (x, y, max(z, -0.86)))
    for side, s in (("l", 1), ("r", -1)):
        m.blob("foot_" + side, (0.62 * s, -0.62, 0.2), (0.36, 0.5, 0.3), "root", "tan", lambda x, y, z: (x, y, max(z, -0.62)))
        for k in (-0.1, 0.1):
            x = 0.62 * s + k
            m.tube("toe_%s%d" % (side, k > 0), [m.front("foot_" + side, x, z, 0.0) for z in (0.08, 0.2, 0.31)], 0.026, "root", "line", 10)
    m.tube("tail", [(-0.2, 0.55, 0.3), (-0.95, 0.72, 0.22), (-1.5, 0.66, 0.5), (-1.62, 0.6, 1.0)], [0.17, 0.16, 0.14, 0.11], "tail", "brown")

    # Head: wide at the jowls, narrow at the brow.
    jowl = lambda x, y, z: (x * (1.0 - 0.13 * z), y, z)
    m.blob("skull", (0, 0.05, 2.2), (0.97, 0.88, 1.12), "head", "tan", jowl)
    m.blob("cheek_l", (0.52, -0.2, 1.62), (0.5, 0.6, 0.5), "head", "tan")
    m.blob("cheek_r", (-0.52, -0.2, 1.62), (0.5, 0.6, 0.5), "head", "tan")
    m.join("skull", ["cheek_l", "cheek_r"])
    m.melt("skull")
    m.blob("muzzle", (0, -0.66, 1.95), (0.33, 0.42, 0.5), "head", "cream")
    m.blob("lip_l", (0.34, -0.8, 1.48), (0.44, 0.47, 0.38), "head", "cream")
    m.blob("lip_r", (-0.34, -0.8, 1.48), (0.44, 0.47, 0.38), "head", "cream")
    m.blob("snout", (0, -0.92, 1.7), (0.4, 0.42, 0.32), "head", "cream")
    m.join("muzzle", ["lip_l", "lip_r", "snout"])
    m.melt("muzzle", 0.04, 12)
    m.blob("nose", (0, -1.27, 1.88), (0.36, 0.22, 0.25), "head", "ink", lambda x, y, z: (x * (1 + 0.16 * z), y, z * (1 - 0.12 * abs(x))))
    m.blob("nose_light", (-0.12, -1.455, 1.985), (0.085, 0.03, 0.04), "head", "cream")
    m.tube("lip", [m.front("muzzle", 0, z, -0.005) for z in (1.62, 1.5, 1.38, 1.27)], 0.034, "head", "line", 12)
    m.tube("frown", [m.front("muzzle", x, z, 0.0) for x, z in ((-0.2, 1.27), (-0.08, 1.35), (0.08, 1.36), (0.22, 1.3))], 0.034, "head", "line", 12)
    m.blob("tongue", (0, -0.72, 1.2), (0.21, 0.24, 0.24), "head", "red")

    # Ears hang from the hat; the broad side is turned a little to the front.
    for side, s in (("l", 1), ("r", -1)):
        m.bone("ear_" + side, (0.74 * s, 0.05, 3.0), "head")
        m.tube("ear_" + side, [(0.74 * s, 0.08, 2.98), (1.05 * s, 0.05, 2.5), (1.18 * s, -0.02, 1.95), (1.18 * s, -0.09, 1.45), (1.12 * s, -0.14, 1.12)],
               [0.2, 0.33, 0.4, 0.39, 0.3], "ear_" + side, "brown", 28, 0.34, side_hint=(0.86 * s, -0.5, 0))

    # Eyes are balls, so a lid can turn around them.
    for side, s in (("l", 1), ("r", -1)):
        at = m.front("skull", 0.46 * s, 2.4, -0.1)
        m.bone("eye_" + side, at, "head")
        m.blob("ball_" + side, at, (0.155, 0.2, 0.2), "eye_" + side, "ink")
        m.blob("spark_" + side, at + Vector((0.05, -0.172, 0.085)), (0.048, 0.02, 0.048), "eye_" + side, "spark")
        m.bone("lid_" + side, at, "eye_" + side)
        m.blob("lid_" + side, at, (0.185, 0.224, 0.224), "lid_" + side, "tan", keep=lambda x, y, z: z > -0.01)
        rim = [at + Vector((0.187 * math.cos(a), -0.226 * math.sin(a), 0)) for a in (math.pi * k / 8 for k in range(9))]
        m.tube("rim_" + side, rim, 0.02, "lid_" + side, "line", 10, steps=4)
        m.tube("smile_" + side, [m.front("skull", (0.46 + x) * s, 2.36 + z, 0.0) for x, z in ((-0.17, 0), (-0.09, 0.12), (0, 0.16), (0.09, 0.12), (0.17, 0))],
               0.042, "head", "stroke", 12)
        m.bone("brow_" + side, (0.46 * s, 0, 2.67), "head")
        m.tube("brow_" + side, [m.front("skull", (0.46 + x) * s, 2.67 + z, 0.012) for x, z in ((-0.17, 0.0), (-0.05, 0.08), (0.08, 0.08), (0.18, 0.02))],
               0.038, "brow_" + side, "line", 12)

    # Deerstalker: checked crown, a peak in front and behind, the flaps tied on top.
    m.bone("hat", (0, 0.05, 2.95), "head")
    top, size = Vector((0, 0.08, 3.0)), (1.03, 1.0, 1.04)
    m.blob("crown", top, size, "hat", "hat", keep=lambda x, y, z: z > -0.02)
    on = lambda a, h: top + Vector((math.cos(a) * math.cos(h) * size[0], math.sin(a) * math.cos(h) * size[1], math.sin(h) * size[2]))
    for k in range(4):
        a = math.radians(22.5 + 45 * k)
        m.tube("seam%d" % k, [on(a, math.pi * j / 16) for j in range(17)], 0.026, "hat", "dark", 10, steps=3)
    m.tube("check", [on(2 * math.pi * j / 32, 0.52) for j in range(33)], 0.026, "hat", "dark", 10, steps=2)
    m.tube("band", [on(2 * math.pi * j / 32, 0.0) for j in range(33)], 0.07, "hat", "dark", 12, steps=2)
    for name, facing in (("peak", -1), ("back_peak", 1)):
        rows, cols = 8, 28
        verts, faces = [], []
        for i in range(rows + 1):
            for j in range(cols + 1):
                a = math.radians(-88 + 176 * j / cols)
                reach = 0.42 * max(0.0, math.cos(a)) ** 0.75 * i / rows
                p = on(math.pi / 2 * facing + a, 0.0)
                away = Vector((p.x - top.x, p.y - top.y, 0)).normalized()
                verts.append(p + away * (reach - 0.03) + Vector((0, 0, -0.34 * reach - 0.45 * reach * reach + 0.12 * math.sin(a) ** 2 * reach)))
        for i in range(rows):
            for j in range(cols):
                k = i * (cols + 1) + j
                faces.append((k, k + 1, k + cols + 2, k + cols + 1))
        o = m.add(name, verts, faces, "hat", "dark")
        mod = o.modifiers.new("thick", "SOLIDIFY")
        mod.thickness, mod.offset = 0.075, 0
        mod = o.modifiers.new("round", "SUBSURF")
        mod.levels = mod.render_levels = 2
        m.bake(o)
    knot = top + Vector((0, 0, size[2] + 0.02))
    m.blob("knot", knot, (0.1, 0.1, 0.09), "hat", "dark")
    for s in (1, -1):
        m.blob("bow%d" % s, knot + Vector((0.24 * s, 0, 0.1)), (0.26, 0.13, 0.17), "hat", "dark",
               lambda x, y, z, s=s: (x, y * (0.65 + 0.35 * x * s), z * (0.72 + 0.4 * x * s) + 0.35 * x * s))

    # Arms are drawn along their own +Z and stretched from shoulder to hand in pose().
    for side, s in (("l", 1), ("r", -1)):
        m.bone("arm_" + side, (0, 0, 0), "body")
        m.tube("arm_" + side, [(0, 0, 0.0), (0.05 * s, 0.06, 0.5), (0, 0, 1.0)], [0.25, 0.22, 0.18], "arm_" + side, "brown", 24, side_hint=(1, 0, 0))
        m.bone("hand_" + side, (0, 0, 0), "body")
        m.blob("hand_" + side, (0, 0, 0), (0.25, 0.25, 0.26), "hand_" + side, "tan")
        for k in (-0.07, 0.07):
            m.tube("finger_%s%d" % (side, k > 0), [m.front("hand_" + side, k, z, 0.0) for z in (-0.1, 0.0, 0.11)], 0.022, "hand_" + side, "line", 10)

    # Magnifying glass: the origin is the middle of the lens, the handle points down.
    m.bone("glass", (0, 0, 0), "body")
    m.tube("ring", [(0.58 * math.cos(a), 0, 0.58 * math.sin(a)) for a in (2 * math.pi * k / 48 for k in range(49))], 0.075, "glass", "lacquer", 16, steps=2)
    m.tube("handle", [(0, 0, -0.62), (0, 0, -1.1), (0, 0, -1.62)], [0.08, 0.1, 0.11], "glass", "lacquer")
    # The lens itself is empty, since clear glass turns to noise on a clear ground; this shine stands for it.
    m.tube("shine", [(0.4 * math.cos(a), 0, 0.4 * math.sin(a)) for a in (math.radians(105 + 9 * k) for k in range(8))], 0.032, "glass", "white", 10, steps=3)
    # What the lens shows when it is at the eye: that eye, much larger.
    m.bone("big_eye", (0, 0, 0), "glass")
    m.blob("big_white", (0, 0.02, 0), (0.555, 0.1, 0.555), "big_eye", "white")
    m.bone("big_pupil", (0, -0.07, 0), "big_eye")
    m.blob("big_pupil", (0, -0.07, -0.02), (0.24, 0.055, 0.3), "big_pupil", "ink")
    m.blob("big_spark", (0.085, -0.13, 0.1), (0.085, 0.02, 0.085), "big_pupil", "spark")
    m.bone("big_lid", (0, 0, 0), "big_eye")
    m.blob("big_lid", (0, -0.01, 0), (0.535, 0.16, 0.535), "big_lid", "tan", lambda x, y, z: (x, y, z), keep=lambda x, y, z: z > 0.3)
    edge = [(0.505 * math.sin(a), -0.012 - 0.153 * math.cos(a), 0.16) for a in (math.radians(-90 + 18 * k) for k in range(11))]
    m.tube("big_rim", edge, 0.034, "big_lid", "line", 12, steps=4)

    # The file it found: two lines of code and, between them, the match.
    m.bone("sheet", (0, 0, 0), "body")
    m.add("page", *rounded_box(1.72, 0.05, 1.16, 0.09), "sheet", "paper")
    m.add("match", *rounded_box(1.42, 0.03, 0.25, 0.03), "sheet", "red")
    for name, x, z, wide, color in (("code1", -0.22, 0.34, 0.86, "cream"), ("code2", -0.05, -0.32, 1.05, "cream"), ("code3", -0.02, 0.0, 1.1, "paper")):
        m.add(name, *rounded_box(wide, 0.03, 0.085, 0.04), "sheet", color)
        m.parts[name].location = (x, -0.04 if color == "paper" else -0.022, z)
    m.parts["match"].location = (0, -0.024, 0)
    return m


def rounded_box(w, d, h, r, cuts=6):
    """A card with round corners, facing -Y: (vertices, faces)."""
    ring = []
    for cx, cz, start in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)):
        for k in range(cuts + 1):
            a = math.radians(start + 90 * k / cuts)
            ring.append((cx + r * math.cos(a), cz + r * math.sin(a)))
    n = len(ring)
    verts = [(x, y, z) for y in (-d / 2, d / 2) for x, z in ring]
    faces = [tuple(range(n)), tuple(range(2 * n - 1, n - 1, -1))]
    faces += [(k, k + n, (k + 1) % n + n, (k + 1) % n) for k in range(n)]
    return verts, faces


# --- rig ---------------------------------------------------------------------------
def mix(a, b, u):
    return Vector(a) + (Vector(b) - Vector(a)) * u


def pose(m, p):
    """Put the model in a pose from pose_at()."""
    g = lambda name: p.get(name, 0.0)
    rad, bones, rest = math.radians, m.bones, lambda n: Vector(m.bones[n]["rest"])
    show = lambda part, on: setattr(m.parts[part], "hide_render", not on)

    bones["root"].rotation_euler = (0, 0, rad(-m.yaw - g("turn")))
    bones["root"].location = (g("body_x"), g("body_y"), max(0.0, g("body_z")))
    sink = min(0.0, g("body_z"))
    body, k = bones["body"], g("squash")
    body.location = rest("body") + Vector((0, 0, sink))
    body.rotation_euler = (rad(g("lean")), 0, 0)
    body.scale = (1 / math.sqrt(1 - k), 1 / math.sqrt(1 - k), 1 - k)
    head = bones["head"]
    head.location = rest("head") + Vector((0, -g("head_out"), -g("head_low")))
    head.rotation_euler = (rad(g("head_nod")), rad(g("head_tilt")), rad(g("head_yaw")))
    head.scale = [1 / s for s in body.scale]  # the body gives, the head does not
    bones["tail"].rotation_euler = (0, 0, rad(g("wag")))
    bones["ear_l"].rotation_euler = (rad(-g("ear_f")), rad(-g("ear_l")), 0)
    bones["ear_r"].rotation_euler = (rad(-g("ear_f")), rad(g("ear_r")), 0)

    smile, raised = g("smile"), ease(g("glass"))
    for side in "lr":
        bones["eye_" + side].scale = [max(0.001, 1 - ease(smile * 2))] * 3
        bones["eye_" + side].rotation_euler = (rad(-14 * g("gaze_y")), 0, rad(16 * g("gaze_x")))
        lid = bones["lid_" + side]
        lid.rotation_euler = (rad(-62 + 150 * g("lid_" + side)), 0, rad(-16 * g("gaze_x")))
        # The light in the eye slides down with the lid, and goes out when it shuts.
        lidded = g("lid_" + side)
        m.parts["spark_" + side].location = (0, 0.012 * lidded, -0.32 * min(lidded, 0.6))
        show("spark_" + side, lidded < 0.6)
        show("smile_" + side, smile > 0.4)
        bones["brow_" + side].location = rest("brow_" + side) + Vector((0, 0.16 * (1 - g("brow")), 0.03 * g("brow")))
        show("brow_" + side, g("brow") > 0.05 and smile < 0.4)
    show("frown", g("frown") > 0.5)
    m.parts["tongue"].location = (0, 0.02 - 0.12 * g("mouth"), 0.2 - 0.26 * g("mouth"))

    # The glass and the file set where the hands go; the arms follow.
    sheet = ease(g("sheet"))
    eye = Vector((0.6, -1.36, 2.5)) - rest("body")
    # At the eye it belongs to the head, so carry the head's turn over to it.
    pivot, turn = head.location.copy(), head.rotation_euler.to_matrix()
    high = pivot + turn @ (eye - rest("head"))
    low = Vector((1.62, -0.9, 1.92)) - rest("body")
    lens = mix(low, high, raised) + Vector((0.18, -0.25, 0)) * math.sin(math.pi * raised)
    glass = bones["glass"]
    tip = 26 - 51 * raised
    glass.location = lens
    glass.rotation_euler = (Matrix.Rotation(rad(tip), 3, "Y") if raised < 0.001 else
                            (turn.to_quaternion().slerp(Matrix.Identity(3).to_quaternion(), 1 - raised).to_matrix()
                             @ Matrix.Rotation(rad(tip), 3, "Y"))).to_euler()
    away = max(0.001, 1 - min(1.0, sheet * 2.5) - g("stow"))
    glass.scale = (away,) * 3
    for part in ("ring", "handle", "shine"):
        show(part, away > 0.01 and (part != "shine" or raised < 0.6))
    grown = ease((g("glass") - 0.62) / 0.38)
    bones["big_eye"].scale = (max(0.001, grown),) * 3
    bones["big_eye"].rotation_euler = (0, rad(-tip), 0)
    for part in ("big_white", "big_pupil", "big_spark", "big_lid", "big_rim"):
        show(part, grown > 0.02 and away > 0.01)
    bones["big_pupil"].location = rest("big_pupil") + Vector((0.13 * g("gaze_x"), 0, 0.1 * g("gaze_y")))
    shut = g("lid_l")
    bones["big_lid"].location = (0, 0, 0.13 - 0.3 * shut) if shut < 0.5 else (0, 0, -0.02 - 0.2 * (shut - 0.5))

    page = Vector((0, -1.28, 0.6)) - rest("body")
    bones["sheet"].location = mix(Vector((0, -0.5, 0.2)) - rest("body"), page, sheet)
    bones["sheet"].rotation_euler = (rad(-12), rad(-4), 0)
    bones["sheet"].scale = (max(0.001, sheet),) * 3
    for part in ("page", "match", "code1", "code2", "code3"):
        show(part, sheet > 0.02)

    grip = lens + glass.rotation_euler.to_matrix() @ Vector((0, -0.02, -1.5))
    knee = {side: mix((0.86 * s, -0.72, 0.58), (0.98 * s, -1.35, 0.42), g("paws")) - rest("body") for side, s in (("l", 1), ("r", -1))}
    grip = mix(grip, knee["l"], min(1.0, g("stow")))
    for name, spot in (("up", (-1.15, -1.25, 2.0)), ("out", (-2.05, -1.0, 1.25)), ("tap", (-1.35, -1.5, 1.15))):
        knee["r"] = knee["r"] + (Vector(spot) - rest("body") - knee["r"]) * g(name)
    hands = {"l": mix(grip, page + Vector((0.86, -0.06, 0.0)), sheet), "r": mix(knee["r"], page + Vector((-0.86, -0.06, 0.06)), sheet)}
    for side, s in (("l", 1), ("r", -1)):
        shoulder = Vector((0.6 * s, -0.1, 1.02)) - rest("body")
        reach = hands[side] - shoulder
        arm = bones["arm_" + side]
        arm.location = shoulder
        arm.rotation_mode = "QUATERNION"
        arm.rotation_quaternion = reach.to_track_quat("Z", "Y")
        arm.scale = (1, 1, reach.length)
        bones["hand_" + side].location = hands[side]
        bones["hand_" + side].rotation_euler = (0, rad(tip * (1 - sheet) + 80 * sheet) if side == "l" else rad(-80 * sheet), 0)


# --- camera, light, render ---------------------------------------------------------
SPAN, FLOOR = 5.36, 0.42   # units the picture shows from top to bottom, and below the ground
ROOM = 1.235               # how much taller the picture of an act that hops is, so the hat stays in it


def stage(m, size, yaw, light, samples, span=SPAN):
    scene = m.scene
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "Standard"  # keeps the brand red; Filmic and AgX wash it out
    scene.render.engine = "CYCLES"
    c = scene.cycles
    c.samples, c.use_denoising, c.use_adaptive_sampling = samples, True, True
    c.max_bounces, c.transparent_max_bounces, c.film_transparent_glass = 6, 8, True
    scene.render.use_persistent_data = True
    use_gpu(c)

    m.yaw = yaw
    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    far = 15.0
    cam.data.sensor_fit = "VERTICAL"
    cam.data.sensor_height, cam.data.lens = 24, 24 * far / span
    cam.location = (0, -far, 2.5)
    aim = Vector((0, 0, span / 2 - FLOOR))
    cam.rotation_euler = (aim - cam.location).to_track_quat("-Z", "Y").to_euler()

    world = bpy.data.worlds.new("world")
    scene.world = world
    if bpy.app.version < (5, 0, 0):
        world.use_nodes = True
    fill = world.node_tree.nodes["Background"]
    red = light == "red"
    fill.inputs[0].default_value = linear("#5a2a2c" if red else "#ffffff")
    fill.inputs[1].default_value = 0.35 if red else 0.55
    lamps = [  # where, color, watts, size
        ((-3.6, -6.0, 6.2), "#fff1e2", 430 if red else 420, 3.0),
        ((4.8, 3.6, 4.4), "#ff2a1e" if red else "#ffffff", 1500 if red else 380, 2.2),
        ((-4.6, 3.8, 3.0), "#ff2a1e" if red else "#ffffff", 700 if red else 260, 2.2),
        ((4.5, -6.5, 1.6), "#ffb9a4" if red else "#ffffff", 90 if red else 160, 4.0)]
    for at, color, power, wide in lamps:
        lamp = bpy.data.lights.new("lamp", "AREA")
        lamp.color, lamp.energy, lamp.size = linear(color)[:3], power, wide
        o = bpy.data.objects.new("lamp", lamp)
        scene.collection.objects.link(o)
        o.location = at
        o.rotation_euler = (Vector((0, 0, 2.0)) - o.location).to_track_quat("-Z", "Y").to_euler()


def use_gpu(cycles):
    """Metal, OptiX, CUDA, HIP or oneAPI when there is one, else the processor."""
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
    except KeyError:
        return
    for kind in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
        except (TypeError, ValueError):
            continue
        found = [d for d in prefs.devices if d.type == kind]
        if found:
            for d in prefs.devices:
                d.use = d.type == kind
            cycles.device = "GPU"
            return


def shoot(m, path):
    m.scene.render.filepath = os.path.abspath(path)
    bpy.ops.render.render(write_still=True)


def sheet(m, out, size):
    """Turnaround on top, one telling moment of each act below."""
    views = [("idle", 0.0, yaw) for yaw in (0, 40, 90, 180)]
    views += [("search", 1.15, 0), ("sniff", 1.6, 35), ("found", 1.4, 0), ("lost", 1.8, 0)]
    views += [("guard", 0.2, 0), ("found", 0.55, 0), ("sniff", 2.5, 0), ("search", 1.8, -30)]
    views += [("arrive", 1.0, 14), ("poke", 1.28, 14), ("press", 2.0, 14), ("settle", 1.8, 14)]
    w, h, columns = size[0], size[1], 4
    rows = -(-len(views) // columns)
    ground = [0.055, 0.047, 0.047]
    big = array.array("f", (ground + [1.0]) * (w * columns * h * rows))
    folder = os.path.dirname(os.path.abspath(out))
    for k, (act, t, yaw) in enumerate(views):
        m.yaw = yaw
        pose(m, pose_at(act, t))
        tile = os.path.join(folder, ".mascot-tile.png")
        shoot(m, tile)
        image = bpy.data.images.load(tile)
        image.colorspace_settings.name = "Non-Color"
        px = array.array("f", [0.0]) * (w * h * 4)
        image.pixels.foreach_get(px)
        bpy.data.images.remove(image)
        os.remove(tile)
        left, low = (k % columns) * w, (rows - 1 - k // columns) * h
        for y in range(h):
            for x in range(w):
                i, j = (y * w + x) * 4, ((low + y) * w * columns + left + x) * 4
                a = px[i + 3]
                if a:
                    for c in range(3):
                        big[j + c] = px[i + c] * a + big[j + c] * (1 - a)
    image = bpy.data.images.new("sheet", w * columns, h * rows)
    image.colorspace_settings.name = "Non-Color"
    image.pixels.foreach_set(big)
    image.filepath_raw = os.path.abspath(out)
    image.file_format = "JPEG" if out.lower().endswith((".jpg", ".jpeg")) else "PNG"
    image.save()


def options(args):
    """Split --name value pairs from the rest."""
    given = {"size": "1280x1080", "fps": "30", "samples": "48", "yaw": "0", "light": "red", "frames": ""}
    rest = []
    while args:
        a = args.pop(0)
        if a.startswith("--"):
            if a[2:] not in given or not args:
                sys.exit("unknown or incomplete option %s\n%s" % (a, __doc__))
            given[a[2:]] = args.pop(0)
        else:
            rest.append(a)
    given["size"] = [int(v) for v in given["size"].split("x")]
    if len(given["size"]) != 2 or given["light"] not in ("red", "soft"):
        sys.exit(__doc__)
    return rest, given


def main(args):
    rest, o = options(list(args))
    what = rest[0] if rest else ""
    need = {"acts": 1, "still": 4, "sheet": 2, "render": 3, "blend": 3}
    if need.get(what) != len(rest) or (what in ("still", "render", "blend") and rest[1] not in ACTS):
        sys.exit(__doc__ + "\nActs: " + ", ".join(ACTS))
    if what == "acts":
        for name, (seconds, _, about, _) in ACTS.items():
            print("%-8s %.1f s  %s" % (name, seconds, about))
        return
    m, span = hound(), SPAN
    if what != "sheet" and rest[1] in HOPS:
        tall = round(o["size"][1] * ROOM / 2) * 2
        span, o["size"] = SPAN * tall / o["size"][1], [o["size"][0], tall]
    stage(m, o["size"], float(o["yaw"]), o["light"], int(o["samples"]), span)
    fps = int(o["fps"])
    if what == "still":
        pose(m, pose_at(rest[1], float(rest[2])))
        shoot(m, rest[3])
        print(rest[3])
    elif what == "sheet":
        sheet(m, rest[1], o["size"])
        print(rest[1])
    elif what == "blend":
        pose(m, pose_at(rest[1], 0))
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(rest[2]))
    else:
        seconds = ACTS[rest[1]][0]
        count = round(seconds * fps)
        first, last = [int(v) for v in o["frames"].split("-")] if o["frames"] else (1, count)
        os.makedirs(rest[2], exist_ok=True)
        for f in range(first, min(last, count) + 1):
            pose(m, pose_at(rest[1], (f - 1) / fps))
            shoot(m, os.path.join(rest[2], "f_%04d.png" % f))
        with open(os.path.join(rest[2], "take.json"), "w") as out:
            json.dump({"act": rest[1], "fps": fps, "count": count, "size": o["size"], "loops": ACTS[rest[1]][1],
                       "ground": 1 - FLOOR / span, "span": span / SPAN, "hops": HOPS.get(rest[1], ())}, out)
        print("%s: %d pictures at %d fps" % (rest[2], count, fps))


def blender():
    for path in (shutil.which("blender"), "/Applications/Blender.app/Contents/MacOS/Blender",
                 os.path.expanduser("~/Applications/Blender.app/Contents/MacOS/Blender")):
        if path and os.path.exists(path):
            return path
    sys.exit("Blender is not installed; run scripts/check_deps.sh")


if __name__ == "__main__":
    if "--" in sys.argv:
        main(sys.argv[sys.argv.index("--") + 1:])
    elif bpy or sys.argv[1:2] in ([], ["acts"], ["--help"]):
        main(sys.argv[1:])
    else:
        done = subprocess.run([blender(), "-b", "--factory-startup", "--python-exit-code", "1", "-P", os.path.abspath(__file__), "--"] + sys.argv[1:],
                              capture_output=True, text=True)
        said = [line for line in done.stdout.splitlines() if not line.startswith(("Fra:", "Saved:", "Blender ", "Time:", " Time:")) and line.strip()]
        print("\n".join(said if not done.returncode else [done.stdout, done.stderr]))
        sys.exit(done.returncode)
