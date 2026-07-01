# main3d.py — Hearthkin in true 3D (Ursina/Panda3D).
# The simulation is untouched: world.py + character.py drive everything,
# exactly as in the 2D game. This file only renders that world as voxels
# and maps 3D mouse/camera input back into the same game logic.
#
# Run:   py main3d.py           (the 2D game remains:  py main.py)
# Test:  py main3d.py --selftest    (headless, no window)
#        py main3d.py --shot        (2s window, saves shot3d.png, quits)
#
# Controls:
#   WASD / arrows  move YOUR character (camera-relative); camera follows you
#   Q / E          rotate camera      mouse wheel   zoom
#   Space          pause              + / -         speed
#   L-click        select villager / send your character walking there
#   R-click        ask the selected villager to eat/drink/work/chat there
#   Esc            quit

import sys
from math import sin, cos, radians

SELFTEST = "--selftest" in sys.argv
SHOT = "--shot" in sys.argv

from ursina import *                                   # noqa: F401,F403
if SELFTEST:
    from panda3d.core import loadPrcFileData
    loadPrcFileData("", "window-type none")            # headless

import settings as S
from world import World
from main import make_villagers, request_target        # reuse the 2D game's logic

TILE = S.TILE          # world pixels per tile (sim runs in pixels; we render in tiles)
WATER_Y = -0.25        # water surface sits below the grass


def col(c, mul=1.0, a=1.0):
    """0-255 rgb tuple -> ursina Color, with a brightness multiplier."""
    return Color(min(1.0, c[0] * mul / 255),
                 min(1.0, c[1] * mul / 255),
                 min(1.0, c[2] * mul / 255), a)


# ---------------------------------------------------------------- mesh batch
class Batch:
    """Collects colored quads/boxes into one Mesh (one draw call)."""

    def __init__(self):
        self.v, self.t, self.c = [], [], []

    def quad(self, a, b, c_, d, color_):
        i = len(self.v)
        self.v += [a, b, c_, d]
        self.t += [i, i + 1, i + 2, i, i + 2, i + 3]
        self.c += [color_] * 4

    def box(self, x0, x1, y0, y1, z0, z1, base):
        """An axis-aligned box with baked face shading (bright top, dim sides)."""
        top, s1, s2, bot = 1.0, 0.82, 0.68, 0.5
        self.quad((x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0), col(base, top))
        self.quad((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), col(base, bot))
        self.quad((x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0), col(base, s1))
        self.quad((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1), col(base, s1))
        self.quad((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0), col(base, s2))
        self.quad((x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1), col(base, s2))

    def entity(self):
        return Entity(model=Mesh(vertices=self.v, triangles=self.t,
                                 colors=self.c, mode='triangle'),
                      double_sided=True)


def tree_into(b, tx, ty, h, alive):
    """A tree: trunk up to h-1, leafy crown on top — height finally visible."""
    cx, cz = tx + 0.5, ty + 0.5
    if not alive:
        b.box(cx - 0.15, cx + 0.15, 0, 0.25, cz - 0.15, cz + 0.15, S.C_TRUNK)
        return
    b.box(cx - 0.2, cx + 0.2, 0, h - 1, cz - 0.2, cz + 0.2, S.C_TRUNK)
    b.box(cx - 0.55, cx + 0.55, h - 1, h + 0.1, cz - 0.55, cz + 0.55, S.C_LEAF)
    b.box(cx - 0.3, cx + 0.3, h + 0.1, h + 0.4, cz - 0.3, cz + 0.3, S.C_LEAF2)


# ------------------------------------------------------------- static world
def build_terrain(world):
    """Ground, water, and decorative trees — built once."""
    b = Batch()
    for y in range(S.GRID_H):
        for x in range(S.GRID_W):
            t = world.tiles[y][x]
            if t == 2:                                     # water, sunk below shore
                b.quad((x, WATER_Y, y), (x, WATER_Y, y + 1),
                       (x + 1, WATER_Y, y + 1), (x + 1, WATER_Y, y), col(S.C_WATER))
                for nx, ny, a, d in ((x - 1, y, (x, 0, y), (x, 0, y + 1)),
                                     (x + 1, y, (x + 1, 0, y + 1), (x + 1, 0, y)),
                                     (x, y - 1, (x + 1, 0, y), (x, 0, y)),
                                     (x, y + 1, (x, 0, y + 1), (x + 1, 0, y + 1))):
                    if (0 <= nx < S.GRID_W and 0 <= ny < S.GRID_H
                            and world.tiles[ny][nx] != 2):  # shore wall down to water
                        b.quad(a, d, (d[0], WATER_Y, d[2]), (a[0], WATER_Y, a[2]),
                               col(S.C_DIRT, 0.8))
                continue
            base = {1: S.C_GRASS2, 4: S.C_DIRT, 5: S.C_STONEG, 6: S.C_ORE}.get(t, S.C_GRASS)
            b.quad((x, 0, y), (x, 0, y + 1), (x + 1, 0, y + 1), (x + 1, 0, y), col(base))
            if t == 3:                                     # decorative tree
                tree_into(b, x, y, 2, True)
            elif t == 6:                                   # ore fleck
                b.box(x + 0.35, x + 0.65, 0, 0.15, y + 0.35, y + 0.65, (214, 184, 126))
    # fixed objects: homes, shrine, bench, smelter, water spots
    for o in world.objects:
        cx, cz = o.tx + 0.5, o.ty + 0.5
        if o.kind == "home":
            b.box(cx - 0.45, cx + 0.45, 0, 0.7, cz - 0.45, cz + 0.45, S.C_HUT)
            b.box(cx - 0.55, cx + 0.55, 0.7, 1.1, cz - 0.55, cz + 0.55, S.C_HUT_ROOF)
        elif o.kind == "fun":
            b.box(cx - 0.3, cx + 0.3, 0, 1.0, cz - 0.3, cz + 0.3, S.C_SHRINE)
            b.box(cx - 0.12, cx + 0.12, 1.0, 1.25, cz - 0.12, cz + 0.12, (255, 255, 235))
        elif o.kind == "bench":
            b.box(cx - 0.45, cx + 0.45, 0, 0.35, cz - 0.3, cz + 0.3, S.C_BENCH)
        elif o.kind == "smelter":
            b.box(cx - 0.35, cx + 0.35, 0, 0.8, cz - 0.35, cz + 0.35, (96, 96, 104))
            b.box(cx - 0.15, cx + 0.15, 0.25, 0.45, cz - 0.36, cz + 0.36, (232, 120, 40))
        elif o.kind == "water":
            b.box(cx - 0.2, cx + 0.2, WATER_Y, WATER_Y + 0.08, cz - 0.2, cz + 0.2,
                  (150, 200, 230))
    return b.entity()


def build_dynamic(world):
    """Everything that changes as the sim runs: resource trees (and stumps),
    berry bushes, farm plots, rocks, buildings, blueprints, stairs."""
    b = Batch()
    for t in world.trees:
        tree_into(b, t.tx, t.ty, t.height, t.amount > 0)
    for o in world.objects:
        cx, cz = o.tx + 0.5, o.ty + 0.5
        if o.kind == "food":
            if o.amount > 0:
                b.box(cx - 0.3, cx + 0.3, 0, 0.4, cz - 0.3, cz + 0.3, S.C_BUSH)
                b.box(cx - 0.12, cx + 0.12, 0.4, 0.52, cz - 0.12, cz + 0.12, (200, 90, 130))
            else:
                b.box(cx - 0.2, cx + 0.2, 0, 0.2, cz - 0.2, cz + 0.2, (70, 92, 72))
        elif o.kind == "rock":
            if o.amount > 0:
                b.box(cx - 0.35, cx + 0.35, 0, 0.45, cz - 0.35, cz + 0.35, S.C_ROCK)
            else:
                b.box(cx - 0.2, cx + 0.2, 0, 0.15, cz - 0.2, cz + 0.2, (100, 102, 110))
        elif o.kind == "plot":
            soil = S.C_PLOT if o.state == "untilled" else S.C_PLOT_T
            b.box(cx - 0.45, cx + 0.45, 0, 0.08, cz - 0.45, cz + 0.45, soil)
            if o.state == "seeded":
                b.box(cx - 0.08, cx + 0.08, 0.08, 0.3, cz - 0.08, cz + 0.08, S.C_SPROUT)
            elif o.state == "ripe":
                b.box(cx - 0.25, cx + 0.25, 0.08, 0.55, cz - 0.25, cz + 0.25, S.C_CROP)
    for y in range(S.GRID_H):
        for x in range(S.GRID_W):
            bl = world.build[y][x]
            if bl:
                k = bl["kind"]
                if k == "wall":
                    c = (140, 100, 56) if bl["mat"] == "wood" else (122, 124, 132)
                    b.box(x, x + 1, 0, 1.0, y, y + 1, c)
                elif k == "door":
                    b.box(x + 0.15, x + 0.85, 0, 1.0, y + 0.35, y + 0.65, (96, 72, 44))
                elif k == "floor":
                    b.box(x, x + 1, 0, 0.05, y, y + 1, (110, 92, 64))
                elif k == "fireplace":
                    b.box(x + 0.2, x + 0.8, 0, 0.5, y + 0.2, y + 0.8, (84, 78, 80))
                    lit = world.room_warm(x, y)
                    b.box(x + 0.35, x + 0.65, 0.5, 0.75, y + 0.35, y + 0.65,
                          (240, 140, 40) if lit else (90, 60, 40))
                elif k == "bed":
                    b.box(x + 0.15, x + 0.85, 0, 0.25, y + 0.1, y + 0.9, (150, 120, 170))
                    b.box(x + 0.15, x + 0.85, 0.25, 0.32, y + 0.1, y + 0.38, (224, 224, 232))
            s = world.zstruct[0][y][x]
            if s:                                          # surface stairwell marker
                b.box(x + 0.2, x + 0.8, 0, 0.1, y + 0.2, y + 0.8, (150, 140, 100))
    for o in world.orders:                                 # blueprints: ghostly blue
        if o["job"] == "build":
            b.box(o["x"] + 0.1, o["x"] + 0.9, 0, 0.6, o["y"] + 0.1, o["y"] + 0.9,
                  (120, 200, 255))
    return b.entity()


# ------------------------------------------------------------------- puppets
class Puppet:
    """The 3D body of one simulated character."""

    def __init__(self, c):
        self.c = c
        self.body = Entity(model='sphere', color=col(c.color), scale=0.55)
        self.head = Entity(parent=self.body, model='sphere', y=0.75, scale=0.6,
                           color=col(c.color, 1.15))
        self.marker = Entity(parent=self.body, model='cube', y=1.6, scale=0.22,
                             color=color.yellow, enabled=False)   # selection tag
        # (floating name labels deferred — click a villager to see their
        #  name in the HUD; bodies keep their 2D palette colors)

    def sync(self, selected):
        c = self.c
        self.body.position = (c.x / TILE, c.z + 0.42, c.y / TILE)
        self.body.enabled = c.z >= 0          # underground rendering comes later
        self.marker.enabled = selected


# ------------------------------------------------------------------ the app
app = Ursina(title="Hearthkin 3D", borderless=False)
window.color = Color(0.35, 0.5, 0.7, 1)       # sky

world = World()
villagers = make_villagers(world)
player = villagers[0]
selected = player

terrain = build_terrain(world)
dynamic = build_dynamic(world)
puppets = [Puppet(v) for v in villagers]

# an invisible plane catches ground clicks anywhere on the map
ground = Entity(model='quad', rotation_x=90, collider='box', visible=False,
                position=(S.GRID_W / 2, 0, S.GRID_H / 2),
                scale=(S.GRID_W, S.GRID_H))

night = Entity(parent=camera.ui, model='quad', scale=(3, 2), z=1,
               color=Color(0.04, 0.05, 0.16, 0))          # day/night tint
hud = Text(text="", position=window.top_left + Vec2(0.01, -0.01),
           origin=(-0.5, 0.5), scale=0.8, background=True)

game_seconds = S.DAY_SECONDS * 0.30
speed_idx = 0
paused = False
rebuild_t = 0.0
shot_t = 0.0

# camera rig: orbits the player — the focus tracks them every frame
focus = Vec3(player.x / TILE, 0, player.y / TILE)
cam_yaw, cam_pitch, cam_dist = 45.0, 32.0, 20.0


def walk_player(gdt):
    """Direct WASD movement, camera-relative, sliding along blocked tiles."""
    fwd_in = (held_keys['w'] + held_keys['up arrow']
              - held_keys['s'] - held_keys['down arrow'])
    str_in = (held_keys['d'] + held_keys['right arrow']
              - held_keys['a'] - held_keys['left arrow'])
    if not (fwd_in or str_in) or gdt <= 0:
        return
    f = camera.forward; f = Vec3(f.x, 0, f.z).normalized()
    r = camera.right;   r = Vec3(r.x, 0, r.z).normalized()
    d = (f * fwd_in + r * str_in).normalized() * S.SPEED * gdt
    player.action = None                    # you steer now; drop any click-order
    player.path = []
    player.label = "walking"
    nx = player.x + d.x                     # per-axis, so walls let you slide
    if world.walk3(player.z, int(nx // TILE), int(player.y // TILE)):
        player.x = nx
    ny = player.y + d.z
    if world.walk3(player.z, int(player.x // TILE), int(ny // TILE)):
        player.y = ny


def apply_camera():
    yr, pr = radians(cam_yaw), radians(cam_pitch)
    off = Vec3(sin(yr) * cos(pr), sin(pr), cos(yr) * cos(pr)) * cam_dist
    camera.position = focus + off
    camera.look_at(focus)


def click_point():
    """Where in the sim (world pixels) the mouse points, or None."""
    if mouse.hovered_entity is None or mouse.world_point is None:
        return None
    p = mouse.world_point
    return (p.x * TILE, p.z * TILE)


def input(key):                                            # noqa: A001 (ursina hook)
    global selected, paused, speed_idx, cam_dist
    if key == 'escape':
        application.quit()
    elif key == 'space':
        paused = not paused
    elif key in ('+', '='):
        speed_idx = min(len(S.SPEEDS) - 1, speed_idx + 1)
    elif key == '-':
        speed_idx = max(0, speed_idx - 1)
    elif key == 'scroll up':
        cam_dist = max(6, cam_dist - 2)
    elif key == 'scroll down':
        cam_dist = min(60, cam_dist + 2)
    elif key == 'left mouse down':
        pt = click_point()
        if pt is None:
            return
        wx, wy = pt
        hit = next((v for v in villagers if v.hit(wx, wy)), None)
        if hit is not None:
            selected = hit                                 # inspect a villager
        else:
            player.goto(wx, wy)                            # walk your character
    elif key == 'right mouse down':
        pt = click_point()
        if pt is None or selected is None:
            return
        wx, wy = pt
        req = request_target(world, villagers, selected, wx, wy)
        if req:
            if selected.controlled:
                selected.action = req[1]
            else:
                ok, reply = selected.consider_request(*req)
                world.set_notice(f"{selected.name}: {reply}")


def hud_text(cal):
    lines = [f"Year {cal['year']}  {cal['season']}  Wk{cal['week']} "
             f"Day{cal['dow']}  {cal['hh']:02d}:{cal['mm']:02d}"
             f"   {'PAUSED' if paused else 'x' + str(S.SPEEDS[speed_idx])}"]
    if selected:
        c = selected
        needs = "  ".join(f"{S.NEED_LABEL[n][:2]}:{int(c.needs[n])}" for n in S.NEEDS)
        lines.append(f"{c.name} ({c.race}, {int(c.age)})  mood {int(c.mood)}"
                     f"  hp {int(c.health)}  — {c.label}")
        lines.append(needs)
        if c.thoughts:
            th = max(c.thoughts, key=lambda t: abs(t["mood"]))
            lines.append(f"  {th['mood']:+d} {th['text']}")
    if world.notice_t > 0:
        lines.append(">> " + world.notice)
    lines.append("WASD move · QE rotate · wheel zoom · L-click move/select · R-click request")
    return "\n".join(lines)


def update():                                              # noqa: A001 (ursina hook)
    global game_seconds, focus, cam_yaw, rebuild_t, dynamic, shot_t
    gdt = 0.0 if paused else time.dt * S.SPEEDS[speed_idx]

    game_seconds += gdt
    cal = S.calendar(game_seconds)
    world.season = cal["season"]
    world.daylight = cal["intensity"]
    world.update(gdt)
    for v in villagers:
        v.update(gdt, world, villagers)
    if world.paths_dirty:
        for v in villagers:
            v.path = []
        world.paths_dirty = False
    if world.notice_t > 0:
        world.notice_t -= time.dt

    for p in puppets:
        p.sync(p.c is selected)

    rebuild_t += time.dt                       # keep bushes/plots/trees current
    if rebuild_t >= 4.0:
        rebuild_t = 0.0
        destroy(dynamic)
        dynamic = build_dynamic(world)

    # you steer your character; the camera glides after them
    walk_player(gdt)
    target = Vec3(player.x / TILE, max(0, player.z), player.y / TILE)
    focus = lerp(focus, target, min(1, 6 * time.dt))
    cam_yaw += (held_keys['e'] - held_keys['q']) * 70 * time.dt
    apply_camera()

    night.color = Color(0.04, 0.05, 0.16, (1.0 - cal["intensity"]) * 0.55)
    hud.text = hud_text(cal)

    if SHOT:
        shot_t += time.dt
        if shot_t > 2.0:
            from panda3d.core import Filename
            base.win.saveScreenshot(Filename.fromOsSpecific(
                r"C:\Users\Shado\Desktop\Claude Projects\Hearthkin\shot3d.png"))
            print("SHOT SAVED")
            application.quit()


apply_camera()

if SELFTEST:
    for _ in range(300):
        base.taskMgr.step()
    print("SELFTEST3D OK — simulated 300 frames")
    for v in villagers:
        print(f"  {v.name}: mood {int(v.mood)} hp {int(v.health)} z {v.z}")
    sys.exit(0)

app.run()
