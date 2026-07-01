# world.py — the map: ground tiles + interactable objects.
# v0.1 keeps the world simple (no collision) so the focus stays on the
# people. Objects are what villagers walk to: food, home, fun spots.

import random
import math
import heapq
from collections import deque
import pygame
import settings as S


class Obj:
    """An interactable thing on the map (food bush, hut, shrine)."""
    def __init__(self, kind, tx, ty):
        self.kind = kind          # "food" | "home" | "fun"
        self.tx, self.ty = tx, ty
        self.center = (tx * S.TILE + S.TILE / 2, ty * S.TILE + S.TILE / 2)
        self.owner = None         # for homes: which villager lives here
        self.amount = 0           # remaining gathers (trees/rocks)
        self.state = None         # plot state: untilled/tilled/seeded/ripe
        self.growth = 0.0         # crop growth timer
        self.regrow = 0.0         # node regrow timer
        self.height = 0           # height in z-levels (trees)


class World:
    def __init__(self, seed=7):
        self.rng = random.Random(seed)
        # tile grid: 0 grass, 1 grass-variant, 2 water, 3 tree
        self.tiles = [[0 for _ in range(S.GRID_W)] for _ in range(S.GRID_H)]
        self.objects = []
        self.stock = {k: 0 for k in S.STOCK_KINDS}  # settlement stockpile
        self.stock["wood"] = 30  # starting materials (replaced by point-buy at 1.0)
        self.stock["stone"] = 20
        self.berries = []        # perishable: list of {count, age} batches
        self.sel_recipe = 0      # which workbench recipe is selected
        self.tools = []          # durable tools: {kind, mat, uses}
        for k in ("axe", "hoe"): # starter kit (replaced by point-buy at 1.0)
            self.tools.append({"kind": k, "mat": "wood", "uses": S.TOOL_USES["wood"]})
        # built structures: build[y][x] = {"kind","mat"} or None (walls block)
        self.build = [[None for _ in range(S.GRID_W)] for _ in range(S.GRID_H)]
        self.indoor = [[False for _ in range(S.GRID_W)] for _ in range(S.GRID_H)]
        self.room_id = [[-1 for _ in range(S.GRID_W)] for _ in range(S.GRID_H)]
        self.rooms = []          # list of room tile-lists; index = room id
        self.room_heated = []    # parallel to rooms: warmed by a lit fireplace?
        self.indoor_tiles = []   # cached indoor tile centers (for shelter-seeking)
        self.season = "Spring"   # set each frame by the main loop
        self.daylight = 1.0
        self._fire_fuel = S.FIRE_BURN
        self.orders = []         # pending build/craft jobs villagers fulfill
        self.notice = ""         # transient on-screen message
        self.notice_t = 0.0
        self.paths_dirty = False # a wall changed; villagers should re-path
        # underground: solid material ("earth"/"stone") until carved to None (open)
        self.under = {z: [["earth" if z >= -2 else "stone" for _ in range(S.GRID_W)]
                          for _ in range(S.GRID_H)]
                      for z in range(-1, S.ZMIN - 1, -1)}
        # stairs/ramps per level (z 0..ZMIN): grid cell None or a kind string
        self.zstruct = {z: [[None for _ in range(S.GRID_W)] for _ in range(S.GRID_H)]
                        for z in range(0, S.ZMIN - 1, -1)}
        self._build()
        self.recompute_rooms()

    # -- generation ----------------------------------------------------
    def _build(self):
        # speckle two shades of grass for texture
        for y in range(S.GRID_H):
            for x in range(S.GRID_W):
                self.tiles[y][x] = 1 if self.rng.random() < 0.18 else 0

        # a pond in the lower-right-ish area
        for y in range(16, 21):
            for x in range(26, 32):
                if 0 <= y < S.GRID_H and 0 <= x < S.GRID_W:
                    self.tiles[y][x] = 2

        # bare earth and a rocky outcrop — future shovel/pick targets (v0.6)
        for y in range(2, 4):
            for x in range(18, 22):
                self.tiles[y][x] = 4              # dirt patch
        for y in range(2, 6):
            for x in range(31, 35):
                self.tiles[y][x] = 5              # stone outcrop
        for (x, y) in [(32, 3), (33, 4), (31, 2), (34, 5)]:
            self.tiles[y][x] = 6                  # ore veins in the stone

        # fun spot: a shrine beside the pond
        self.objects.append(Obj("fun", 24, 18))

        # water: drinking spots at the pond's edge
        self.objects.append(Obj("water", 25, 18))
        self.objects.append(Obj("water", 32, 18))

        # food: berry bushes scattered around (harvested for berries)
        for (tx, ty) in [(6, 5), (15, 20), (29, 6), (10, 13), (20, 9)]:
            bush = Obj("food", tx, ty)
            bush.amount = S.BUSH_AMOUNT
            self.objects.append(bush)

        # homes: three huts in different corners
        self.homes = [Obj("home", 4, 3), Obj("home", 30, 21), Obj("home", 4, 21)]
        self.objects.extend(self.homes)

        # gatherable + workable objects (v0.3) — trees span several z-levels
        tree_pos = [(12, 4), (8, 9), (20, 4), (14, 15), (4, 9), (18, 13),
                    (22, 7), (10, 3), (30, 4), (16, 17), (26, 5), (6, 13)]
        self.trees = [Obj("tree", *p) for p in tree_pos]
        self.rocks = [Obj("rock", *p) for p in [(28, 10), (31, 13), (26, 8)]]
        for o in self.trees + self.rocks:
            o.amount = S.NODE_AMOUNT
        for t in self.trees:
            t.height = self.rng.choice([3, 4, 5])   # 3..5 levels tall
        self.plots = []
        for py in (7, 8):
            for px in (6, 7, 8):
                plot = Obj("plot", px, py)
                plot.state = "untilled"
                self.plots.append(plot)
        self.bench = Obj("bench", 16, 11)
        self.smelter = Obj("smelter", 18, 11)
        workables = self.trees + self.rocks + self.plots + [self.bench, self.smelter]
        self.objects.extend(workables)
        for o in workables:                       # clear ground under them
            self.tiles[o.ty][o.tx] = 0

        # decorative trees, avoiding water and objects
        blocked = {(o.tx, o.ty) for o in self.objects}
        for _ in range(200):
            x = self.rng.randrange(S.GRID_W)
            y = self.rng.randrange(S.GRID_H)
            if self.tiles[y][x] not in (0, 1) or (x, y) in blocked:
                continue                          # only place decor on plain grass
            self.tiles[y][x] = 3

    # -- queries -------------------------------------------------------
    def nearest(self, pos, kind):
        best, bd = None, 1e9
        for o in self.objects:
            if o.kind != kind:
                continue
            d = math.hypot(o.center[0] - pos[0], o.center[1] - pos[1])
            if d < bd:
                best, bd = o, d
        return best

    # -- movement / pathfinding ----------------------------------------
    def tile_of(self, pt):
        tx = max(0, min(S.GRID_W - 1, int(pt[0] // S.TILE)))
        ty = max(0, min(S.GRID_H - 1, int(pt[1] // S.TILE)))
        return (tx, ty)

    def walkable(self, tx, ty):
        if not (0 <= tx < S.GRID_W and 0 <= ty < S.GRID_H):
            return False
        if self.tiles[ty][tx] == 2:                    # water blocks
            return False
        b = self.build[ty][tx]
        return not (b and b["kind"] == "wall")         # walls block; doors/floors don't

    def _neighbors(self, tx, ty):
        for nx, ny in ((tx + 1, ty), (tx - 1, ty), (tx, ty + 1), (tx, ty - 1)):
            if self.walkable(nx, ny):
                yield nx, ny

    def find_path(self, start, goal):
        """A* over the tile grid. Returns a list of waypoint points (ending on
        the exact goal point), or [] if there's no route."""
        sx, sy = self.tile_of(start)
        gx, gy = self.tile_of(goal)
        if not self.walkable(gx, gy):                  # retarget to nearest open neighbor
            best, bd = None, 1e9
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    nx, ny = gx + dx, gy + dy
                    if self.walkable(nx, ny):
                        d = (nx - sx) ** 2 + (ny - sy) ** 2
                        if d < bd:
                            bd, best = d, (nx, ny)
            if best is None:
                return []
            gx, gy = best
        if (sx, sy) == (gx, gy):
            return [goal]
        openh = [(0, (sx, sy))]
        came, gscore = {}, {(sx, sy): 0}
        while openh:
            _, cur = heapq.heappop(openh)
            if cur == (gx, gy):
                break
            for nx, ny in self._neighbors(*cur):
                ng = gscore[cur] + 1
                if (nx, ny) not in gscore or ng < gscore[(nx, ny)]:
                    gscore[(nx, ny)] = ng
                    f = ng + abs(nx - gx) + abs(ny - gy)
                    heapq.heappush(openh, (f, (nx, ny)))
                    came[(nx, ny)] = cur
        if (gx, gy) not in came:
            return []                                  # unreachable
        path, cur = [], (gx, gy)
        while cur != (sx, sy):
            path.append(cur)
            cur = came[cur]
        path.reverse()
        pts = [(tx * S.TILE + S.TILE / 2, ty * S.TILE + S.TILE / 2) for tx, ty in path]
        if pts:
            pts[-1] = goal                             # finish on the exact point
        return pts

    # -- 3D movement (v0.9b-ii) ----------------------------------------
    def walk3(self, z, x, y):
        """Is tile (x,y) on level z standable? Stairs/ramps are always passable."""
        if not (0 <= x < S.GRID_W and 0 <= y < S.GRID_H):
            return False
        s = self.zstruct.get(z)
        if s and s[y][x]:
            return True
        if z == 0:
            return self.walkable(x, y)
        if z in self.under:
            return self.under[z][y][x] is None
        return False

    def _zedge(self, z, x, y, dz):
        """Can a character move between (x,y,z) and (x,y,z+dz) via a stair/ramp?"""
        z2 = z + dz
        if not (self.walk3(z, x, y) and self.walk3(z2, x, y)):
            return False
        a = self.zstruct.get(z)
        b = self.zstruct.get(z2)
        sa = a[y][x] if a else None
        sb = b[y][x] if b else None
        if dz < 0:                          # going down
            return bool((sa and "down" in sa) or (sb and "up" in sb))
        return bool((sa and "up" in sa) or (sb and "down" in sb))

    def find_path3(self, start, goal):
        """A* across (x,y,z). start/goal are (px, py, z). Returns waypoints
        (px, py, z); z changes happen at stair/ramp tiles."""
        sx, sy, sz = start
        gx, gy, gz = goal
        stx, sty = self.tile_of((sx, sy))
        gtx, gty = self.tile_of((gx, gy))
        s = (stx, sty, sz)
        if not self.walk3(gz, gtx, gty):    # retarget to an open neighbour
            best, bd = None, 1e9
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    nx, ny = gtx + dx, gty + dy
                    if self.walk3(gz, nx, ny):
                        d = (nx - stx) ** 2 + (ny - sty) ** 2
                        if d < bd:
                            bd, best = d, (nx, ny)
            if best is None:
                return []
            gtx, gty = best
        gt = (gtx, gty, gz)
        if s == gt:
            return [(gx, gy, gz)]
        openh = [(0, s)]
        came, gsc = {}, {s: 0}
        while openh:
            _, cur = heapq.heappop(openh)
            if cur == gt:
                break
            cx, cy, cz = cur
            nbrs = [(nx, ny, cz) for nx, ny in
                    ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1))
                    if self.walk3(cz, nx, ny)]
            for dz in (-1, 1):
                if self._zedge(cz, cx, cy, dz):
                    nbrs.append((cx, cy, cz + dz))
            for nb in nbrs:
                ng = gsc[cur] + 1
                if nb not in gsc or ng < gsc[nb]:
                    gsc[nb] = ng
                    f = ng + abs(nb[0] - gt[0]) + abs(nb[1] - gt[1]) + abs(nb[2] - gt[2])
                    heapq.heappush(openh, (f, nb))
                    came[nb] = cur
        if gt not in came:
            return []
        path, cur = [], gt
        while cur != s:
            path.append(cur)
            cur = came[cur]
        path.reverse()
        pts = [(tx * S.TILE + S.TILE / 2, ty * S.TILE + S.TILE / 2, tz)
               for tx, ty, tz in path]
        if pts:                              # finish exactly on the goal tile
            if (gtx, gty) == (self.tile_of((gx, gy))):
                pts[-1] = (gx, gy, gz)
            else:
                pts[-1] = (gtx * S.TILE + S.TILE / 2, gty * S.TILE + S.TILE / 2, gz)
        return pts

    def recompute_rooms(self):
        """Flood-fill 'outside' from the map edges; tiles the walls seal off
        from the edge are marked indoors. Call whenever walls change."""
        def is_wall(x, y):
            b = self.build[y][x]
            return bool(b) and b["kind"] in ("wall", "door")   # a door seals a room
        seen = [[False] * S.GRID_W for _ in range(S.GRID_H)]
        q = deque()
        for x in range(S.GRID_W):
            for y in (0, S.GRID_H - 1):
                if not is_wall(x, y) and not seen[y][x]:
                    seen[y][x] = True
                    q.append((x, y))
        for y in range(S.GRID_H):
            for x in (0, S.GRID_W - 1):
                if not is_wall(x, y) and not seen[y][x]:
                    seen[y][x] = True
                    q.append((x, y))
        while q:
            x, y = q.popleft()
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if (0 <= nx < S.GRID_W and 0 <= ny < S.GRID_H
                        and not seen[ny][nx] and not is_wall(nx, ny)):
                    seen[ny][nx] = True
                    q.append((nx, ny))
        self.indoor = [[(not seen[y][x] and not is_wall(x, y))
                        for x in range(S.GRID_W)] for y in range(S.GRID_H)]
        # label connected indoor areas into rooms (for fireplace warmth)
        self.room_id = [[-1] * S.GRID_W for _ in range(S.GRID_H)]
        self.rooms = []
        self.indoor_tiles = []
        for sy0 in range(S.GRID_H):
            for sx0 in range(S.GRID_W):
                if not self.indoor[sy0][sx0] or self.room_id[sy0][sx0] != -1:
                    continue
                rid = len(self.rooms)
                tiles = []
                q2 = deque([(sx0, sy0)])
                self.room_id[sy0][sx0] = rid
                while q2:
                    x, y = q2.popleft()
                    tiles.append((x, y))
                    self.indoor_tiles.append((x * S.TILE + S.TILE / 2, y * S.TILE + S.TILE / 2))
                    for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                        if (0 <= nx < S.GRID_W and 0 <= ny < S.GRID_H
                                and self.indoor[ny][nx] and self.room_id[ny][nx] == -1):
                            self.room_id[ny][nx] = rid
                            q2.append((nx, ny))
                self.rooms.append(tiles)
        self.room_heated = [False] * len(self.rooms)

    # -- climate helpers ----------------------------------------------
    def near_water(self, x, y):
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                nx, ny = x + dx, y + dy
                if 0 <= nx < S.GRID_W and 0 <= ny < S.GRID_H and self.tiles[ny][nx] == 2:
                    return True
        return False

    def room_warm(self, x, y):
        rid = self.room_id[y][x]
        return rid >= 0 and self.room_heated[rid]

    def nearest_indoor(self, pos):
        best, bd = None, 1e18
        for cx, cy in self.indoor_tiles:
            d = (cx - pos[0]) ** 2 + (cy - pos[1]) ** 2
            if d < bd:
                bd, best = d, (cx, cy)
        return best

    # -- orders & labor (build/craft) ----------------------------------
    def afford(self, cost):
        return all(self.stock.get(k, 0) >= v for k, v in cost.items())

    def reserve(self, cost):
        for k, v in cost.items():
            self.stock[k] -= v

    def refund(self, cost):
        for k, v in cost.items():
            self.stock[k] += v

    def set_notice(self, text):
        self.notice, self.notice_t = text, 3.0

    def object_at(self, wx, wy, maxd=30):
        best, bd = None, maxd * maxd
        for o in self.objects:
            d = (o.center[0] - wx) ** 2 + (o.center[1] - wy) ** 2
            if d < bd:
                bd, best = d, o
        return best

    def nearest_bed(self, pos):
        best, bd = None, 1e18
        for y in range(S.GRID_H):
            for x in range(S.GRID_W):
                b = self.build[y][x]
                if b and b["kind"] == "bed":
                    cx, cy = x * S.TILE + S.TILE / 2, y * S.TILE + S.TILE / 2
                    d = (cx - pos[0]) ** 2 + (cy - pos[1]) ** 2
                    if d < bd:
                        bd, best = d, (cx, cy)
        return best

    def order_at(self, x, y):
        for o in self.orders:
            if o["job"] == "build" and o["x"] == x and o["y"] == y:
                return o
        return None

    def build_stand(self, x, y):
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if self.walkable(nx, ny):
                return (nx * S.TILE + S.TILE / 2, ny * S.TILE + S.TILE / 2)
        if self.walkable(x, y):
            return (x * S.TILE + S.TILE / 2, y * S.TILE + S.TILE / 2)
        return None

    def claim_order(self, pos):
        best, bd = None, 1e18
        for o in self.orders:
            if o.get("taken"):
                continue
            c = o["center"]
            d = (c[0] - pos[0]) ** 2 + (c[1] - pos[1]) ** 2
            if d < bd:
                bd, best = d, o
        if best:
            best["taken"] = True
        return best

    def complete_build(self, o):
        if o not in self.orders:
            return
        self.build[o["y"]][o["x"]] = {"kind": o["kind"], "mat": o["mat"]}
        if o["kind"] in ("wall", "door"):
            self.recompute_rooms()
            self.paths_dirty = True
        self.orders.remove(o)

    # -- simulation ----------------------------------------------------
    def update(self, gdt):
        rate = S.CROP_SEASON_RATE.get(self.season, 1.0)
        for o in self.objects:
            if o.kind in ("tree", "rock", "food") and o.amount <= 0 and o.regrow > 0:
                o.regrow -= gdt
                if o.regrow <= 0:
                    o.amount = S.BUSH_AMOUNT if o.kind == "food" else S.NODE_AMOUNT
            elif o.kind == "plot" and o.state == "seeded":
                o.growth += gdt * rate            # crops don't grow in winter
                if o.growth >= S.CROP_GROW:
                    o.state = "ripe"
        # berries age and rot away
        for b in self.berries:
            b["age"] += gdt
        self.berries = [b for b in self.berries if b["age"] < S.BERRY_SPOIL]
        # fireplaces warm their room in winter, burning wood
        active = 0
        for i, tiles in enumerate(self.rooms):
            warm = False
            if self.season == "Winter":
                has_fire = any(self.build[y][x] and self.build[y][x]["kind"] == "fireplace"
                               for (x, y) in tiles)
                if has_fire and self.stock["wood"] > 0:
                    warm = True
                    active += 1
            self.room_heated[i] = warm
        if active:
            self._fire_fuel -= gdt * active
            if self._fire_fuel <= 0:
                self.stock["wood"] = max(0, self.stock["wood"] - 1)
                self._fire_fuel = S.FIRE_BURN

    # -- work outcomes (called by a villager finishing a task) ---------
    def gather(self, obj, kind):
        if obj is None or obj.amount <= 0:
            return ("nothing left", S.C_DIM)
        obj.amount -= 1
        if obj.amount <= 0:
            obj.regrow = S.NODE_REGROW
        amt = S.YIELD_WOOD if kind == "wood" else S.YIELD_STONE
        self.stock[kind] += amt
        return (f"+{amt} {kind}", S.C_GOLD)

    def tend_plot(self, obj):
        if obj.state == "untilled":
            obj.state = "tilled"
            return ("tilled", S.C_GOOD)
        if obj.state == "tilled":
            obj.state = "seeded"
            obj.growth = 0.0
            return ("planted", S.C_GOOD)
        if obj.state == "seeded":
            return ("still growing", S.C_DIM)
        if obj.state == "ripe":
            obj.state = "tilled"
            obj.growth = 0.0
            self.stock["grain"] += S.YIELD_GRAIN
            return (f"+{S.YIELD_GRAIN} grain", S.C_GOLD)
        return (None, None)

    def craft(self):
        name, ins, outs = S.RECIPES[self.sel_recipe]
        if not all(self.stock[k] >= v for k, v in ins.items()):
            return (f"need {name} mats", S.C_BAD)
        for k, v in ins.items():
            self.stock[k] -= v
        return self.craft_paid(self.sel_recipe)

    def craft_paid(self, recipe_idx):
        """Produce a recipe's outputs — materials were already paid
        (reserved when the order was placed)."""
        _name, _ins, outs = S.RECIPES[recipe_idx]
        if "tool" in outs:
            kind, mat = outs["tool"]
            self.tools.append({"kind": kind, "mat": mat, "uses": S.TOOL_USES[mat]})
            return (f"+{mat} {kind}", S.C_GOLD)
        for k, v in outs.items():
            self.stock[k] += v
        return (", ".join(f"+{v} {k}" for k, v in outs.items()), S.C_GOLD)

    def smelt(self):
        if self.stock["ore"] >= 1 and self.stock["wood"] >= 1:
            self.stock["ore"] -= 1
            self.stock["wood"] -= 1            # wood as fuel
            return self.smelt_paid()
        return ("need ore + wood", S.C_BAD)

    def smelt_paid(self):
        """Ore + fuel were reserved with the order; just pour the ingot."""
        self.stock["ingot"] += 1
        return ("+1 ingot", S.C_GOLD)

    def use_tool(self, kind):
        """Spend one use of a tool of this kind — most-worn first, so a
        fresh metal tool isn't wasted while a battered one sits idle.
        Returns 'used', 'broke', or None."""
        cands = [t for t in self.tools if t["kind"] == kind and t["uses"] > 0]
        if not cands:
            return None
        tl = min(cands, key=lambda t: t["uses"])
        tl["uses"] -= 1
        if tl["uses"] <= 0:
            self.tools.remove(tl)
            return "broke"
        return "used"

    def mine_tile(self, tx, ty):
        t = self.tiles[ty][tx]
        if t == 6:                            # ore -> stone
            self.tiles[ty][tx] = 5
            self.stock["ore"] += S.YIELD_ORE
            return (f"+{S.YIELD_ORE} ore", S.C_GOLD)
        if t == 5:                            # stone -> dirt
            self.tiles[ty][tx] = 4
            self.stock["stone"] += S.YIELD_STONE
            return (f"+{S.YIELD_STONE} stone", S.C_GOLD)
        return ("nothing to mine", S.C_DIM)

    def dig_tile(self, tx, ty):
        if self.tiles[ty][tx] == 4:           # dirt -> grass
            self.tiles[ty][tx] = 0
            return ("dug", S.C_GOOD)
        return ("nothing to dig", S.C_DIM)

    # -- underground (v0.9b) -------------------------------------------
    def _above_open(self, z, x, y):
        """Is the cell directly above (x,y,z) open, so this one is reachable?"""
        za = z + 1
        if za == 0:                           # surface: needs a down-stairwell
            s = self.zstruct[0][y][x]
            return bool(s) and "down" in s
        if za in self.under:
            return self.under[za][y][x] is None
        return False

    def can_dig(self, z, x, y):
        if z not in self.under or self.under[z][y][x] is None:
            return False
        if self._above_open(z, x, y):             # straight down from a shaft
            return True
        g = self.under[z]                          # or tunnel out from an open neighbour
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < S.GRID_W and 0 <= ny < S.GRID_H and g[ny][nx] is None:
                return True
        return False

    def dig(self, z, x, y):
        if not self.can_dig(z, x, y):
            return ("no access above", S.C_DIM)
        mat = self.under[z][y][x]
        self.under[z][y][x] = None
        if mat == "stone":
            self.stock["stone"] += S.YIELD_STONE
            return (f"+{S.YIELD_STONE} stone", S.C_GOLD)
        return ("dug out", S.C_GOOD)

    def place_struct(self, z, x, y, kind):
        """Place a stair/ramp on level z. A 'down' piece also carves the shaft
        into the level below so you can descend/dig further."""
        self.zstruct[z][y][x] = kind
        if "down" in kind and (z - 1) in self.under:
            self.under[z - 1][y][x] = None

    # -- berry store (perishable foraged food) -------------------------
    def add_berries(self, n):
        self.berries.append({"count": n, "age": 0.0})

    def berry_count(self):
        return sum(b["count"] for b in self.berries)

    def take_berry(self):
        for b in self.berries:
            if b["count"] > 0:
                b["count"] -= 1
                break
        self.berries = [b for b in self.berries if b["count"] > 0]

    # -- drawing -------------------------------------------------------
    def draw(self, surf, cam):
        x0 = max(0, cam[0] // S.TILE)
        y0 = max(0, cam[1] // S.TILE)
        x1 = min(S.GRID_W, (cam[0] + S.PLAY_W) // S.TILE + 1)
        y1 = min(S.GRID_H, (cam[1] + S.PLAY_H) // S.TILE + 1)
        for y in range(y0, y1):
            for x in range(x0, x1):
                t = self.tiles[y][x]
                rx, ry = x * S.TILE - cam[0], y * S.TILE + S.TOPBAR - cam[1]
                if t == 2:
                    col = S.C_WATER
                elif t == 1:
                    col = S.C_GRASS2
                elif t == 4:
                    col = S.C_DIRT
                elif t == 5:
                    col = S.C_STONEG
                elif t == 6:
                    col = S.C_ORE
                else:
                    col = S.C_GRASS
                pygame.draw.rect(surf, col, (rx, ry, S.TILE, S.TILE))
                if t == 3:  # tree: trunk + canopy
                    pygame.draw.rect(surf, S.C_TRUNK,
                                     (rx + S.TILE // 2 - 2, ry + S.TILE - 9, 4, 9))
                    pygame.draw.circle(surf, S.C_TREE,
                                       (rx + S.TILE // 2, ry + S.TILE // 2 - 2),
                                       S.TILE // 2 - 1)
                elif t == 6:  # ore flecks
                    pygame.draw.circle(surf, (214, 184, 126),
                                       (rx + S.TILE // 2, ry + S.TILE // 2), 3)

        for o in self.objects:
            if o.kind == "tree":
                continue          # trees are drawn per z-level in draw_trees()
            cx, cy = o.center[0] - cam[0], o.center[1] + S.TOPBAR - cam[1]
            if not (-S.TILE < cx < S.PLAY_W + S.TILE and S.TOPBAR - S.TILE < cy < S.HEIGHT + S.TILE):
                continue
            if o.kind == "food":
                if o.amount > 0:
                    pygame.draw.circle(surf, S.C_BUSH, (int(cx), int(cy)), 9)
                    pygame.draw.circle(surf, (200, 90, 130), (int(cx), int(cy)), 4)
                else:
                    pygame.draw.circle(surf, (70, 92, 72), (int(cx), int(cy)), 6)
            elif o.kind == "home":
                pygame.draw.rect(surf, S.C_HUT, (cx - 12, cy - 8, 24, 16))
                pygame.draw.polygon(surf, S.C_HUT_ROOF,
                                    [(cx - 14, cy - 8), (cx + 14, cy - 8), (cx, cy - 20)])
            elif o.kind == "fun":
                pygame.draw.polygon(surf, S.C_SHRINE,
                                    [(cx, cy - 14), (cx - 11, cy + 8), (cx + 11, cy + 8)])
                pygame.draw.circle(surf, (255, 255, 235), (int(cx), int(cy - 2)), 3)
            elif o.kind == "rock":
                if o.amount > 0:
                    pygame.draw.circle(surf, S.C_ROCK, (int(cx), int(cy)), 10)
                    pygame.draw.circle(surf, (92, 94, 102), (int(cx), int(cy)), 10, 1)
                else:
                    pygame.draw.circle(surf, (100, 102, 110), (int(cx), int(cy)), 5)
            elif o.kind == "plot":
                r = pygame.Rect(o.tx * S.TILE + 3, o.ty * S.TILE + S.TOPBAR + 3,
                                S.TILE - 6, S.TILE - 6)
                pygame.draw.rect(surf, S.C_PLOT if o.state == "untilled" else S.C_PLOT_T, r)
                if o.state == "seeded":
                    pygame.draw.circle(surf, S.C_SPROUT, r.center, 3)
                elif o.state == "ripe":
                    pygame.draw.rect(surf, S.C_CROP,
                                     (r.centerx - 6, r.y + 2, 12, r.height - 4))
            elif o.kind == "bench":
                pygame.draw.rect(surf, S.C_BENCH, (cx - 12, cy - 6, 24, 12))
                pygame.draw.rect(surf, (90, 72, 44), (cx - 12, cy - 6, 24, 12), 1)
            elif o.kind == "smelter":
                pygame.draw.rect(surf, (96, 96, 104), (cx - 11, cy - 10, 22, 20))
                pygame.draw.rect(surf, (60, 62, 70), (cx - 11, cy - 10, 22, 20), 2)
                pygame.draw.rect(surf, (232, 120, 40), (cx - 4, cy + 1, 8, 7))   # ember
            elif o.kind == "water":
                pygame.draw.circle(surf, (70, 120, 170), (int(cx), int(cy)), 8)
                pygame.draw.circle(surf, (150, 200, 230), (int(cx), int(cy)), 4)

    def draw_build(self, surf, cam):
        """Draw placed walls, doors, and floors."""
        x0 = max(0, cam[0] // S.TILE)
        y0 = max(0, cam[1] // S.TILE)
        x1 = min(S.GRID_W, (cam[0] + S.PLAY_W) // S.TILE + 1)
        y1 = min(S.GRID_H, (cam[1] + S.PLAY_H) // S.TILE + 1)
        for by in range(y0, y1):
            for bx in range(x0, x1):
                b = self.build[by][bx]
                if not b:
                    continue
                rx, ry = bx * S.TILE - cam[0], by * S.TILE + S.TOPBAR - cam[1]
                if b["kind"] == "floor":
                    col = (110, 92, 64) if b["mat"] == "wood" else (120, 120, 128)
                    pygame.draw.rect(surf, col, (rx + 1, ry + 1, S.TILE - 2, S.TILE - 2))
                elif b["kind"] == "wall":
                    col = (140, 100, 56) if b["mat"] == "wood" else (122, 124, 132)
                    edge = (60, 44, 28) if b["mat"] == "wood" else (72, 74, 82)
                    pygame.draw.rect(surf, col, (rx, ry, S.TILE, S.TILE))
                    pygame.draw.rect(surf, edge, (rx, ry, S.TILE, S.TILE), 2)
                elif b["kind"] == "door":
                    pygame.draw.rect(surf, (96, 72, 44), (rx + 4, ry, S.TILE - 8, S.TILE))
                    pygame.draw.rect(surf, (150, 116, 70), (rx + 4, ry, S.TILE - 8, S.TILE), 2)
                elif b["kind"] == "fireplace":
                    pygame.draw.rect(surf, (84, 78, 80), (rx + 3, ry + 6, S.TILE - 6, S.TILE - 8))
                    lit = self.room_warm(bx, by)
                    flame = (240, 140, 40) if lit else (90, 60, 40)
                    pygame.draw.polygon(surf, flame, [(rx + S.TILE // 2, ry + 6),
                                        (rx + 8, ry + S.TILE - 4), (rx + S.TILE - 8, ry + S.TILE - 4)])
                elif b["kind"] == "bed":
                    pygame.draw.rect(surf, (150, 120, 170), (rx + 3, ry + 5, S.TILE - 6, S.TILE - 10))
                    pygame.draw.rect(surf, (224, 224, 232), (rx + 3, ry + 5, S.TILE - 6, 6))

    def draw_orders(self, surf, cam):
        """Pending build orders as translucent blueprints."""
        for o in self.orders:
            if o["job"] != "build":
                continue
            rx = o["x"] * S.TILE - cam[0]
            ry = o["y"] * S.TILE + S.TOPBAR - cam[1]
            if not (-S.TILE < rx < S.PLAY_W and S.TOPBAR - S.TILE < ry < S.HEIGHT):
                continue
            g = pygame.Surface((S.TILE, S.TILE), pygame.SRCALPHA)
            g.fill((120, 200, 255, 70))
            surf.blit(g, (rx, ry))
            pygame.draw.rect(surf, (120, 200, 255), (rx, ry, S.TILE, S.TILE), 1)

    def draw_underground(self, surf, cam, z):
        """Draw an excavated level: solid earth/stone vs carved-open floor."""
        x0 = max(0, cam[0] // S.TILE)
        y0 = max(0, cam[1] // S.TILE)
        x1 = min(S.GRID_W, (cam[0] + S.PLAY_W) // S.TILE + 1)
        y1 = min(S.GRID_H, (cam[1] + S.PLAY_H) // S.TILE + 1)
        grid = self.under[z]
        for y in range(y0, y1):
            for x in range(x0, x1):
                rx, ry = x * S.TILE - cam[0], y * S.TILE + S.TOPBAR - cam[1]
                mat = grid[y][x]
                if mat is None:
                    pygame.draw.rect(surf, S.C_CARVED, (rx, ry, S.TILE, S.TILE))
                    pygame.draw.rect(surf, (30, 28, 32), (rx, ry, S.TILE, S.TILE), 1)
                else:
                    col = S.C_EARTH if mat == "earth" else S.C_ROCK
                    pygame.draw.rect(surf, col, (rx, ry, S.TILE, S.TILE))
                    pygame.draw.rect(surf, (col[0] - 22, col[1] - 22, col[2] - 22),
                                     (rx, ry, S.TILE, S.TILE), 1)

    def draw_struct(self, surf, cam, z):
        """Draw stairs/ramps on level z (up = ^ triangle, down = v triangle)."""
        grid = self.zstruct.get(z)
        if grid is None:
            return
        x0 = max(0, cam[0] // S.TILE)
        y0 = max(0, cam[1] // S.TILE)
        x1 = min(S.GRID_W, (cam[0] + S.PLAY_W) // S.TILE + 1)
        y1 = min(S.GRID_H, (cam[1] + S.PLAY_H) // S.TILE + 1)
        for y in range(y0, y1):
            for x in range(x0, x1):
                s = grid[y][x]
                if not s:
                    continue
                rx, ry = x * S.TILE - cam[0], y * S.TILE + S.TOPBAR - cam[1]
                cx, cy = rx + S.TILE // 2, ry + S.TILE // 2
                pygame.draw.rect(surf, (150, 140, 100), (rx + 2, ry + 2, S.TILE - 4, S.TILE - 4), 1)
                if "down" in s:
                    pygame.draw.polygon(surf, S.C_STAIR,
                                        [(cx - 6, cy - 5), (cx + 6, cy - 5), (cx, cy + 6)])
                if "up" in s:
                    pygame.draw.polygon(surf, S.C_STAIR,
                                        [(cx - 6, cy + 5), (cx + 6, cy + 5), (cx, cy - 6)])
                if "ramp" in s:                # a slash to distinguish ramps from stairs
                    pygame.draw.line(surf, (120, 110, 80), (rx + 3, ry + S.TILE - 3),
                                     (rx + S.TILE - 3, ry + 3), 2)

    def draw_trees(self, surf, view_z, cam):
        """Draw each tree's slice for the level being viewed (trunk -> crown)."""
        for t in self.trees:
            cx, cy = int(t.center[0] - cam[0]), int(t.center[1] + S.TOPBAR - cam[1])
            if not (-S.TILE < cx < S.PLAY_W + S.TILE and S.TOPBAR - S.TILE < cy < S.HEIGHT + S.TILE):
                continue
            self._tree_segment(surf, cx, cy, view_z, t.height, t.amount > 0)

    def _tree_segment(self, surf, cx, cy, z, h, alive):
        if not alive:                                  # chopped — only a stump
            if z == 0:
                pygame.draw.rect(surf, S.C_TRUNK, (cx - 4, cy + 2, 8, 6))
            return
        if z >= h:
            return                                     # above the treetop: open sky
        top = h - 1
        if z == top:                                   # leafy crown
            pygame.draw.circle(surf, S.C_LEAF, (cx, cy), 13)
            pygame.draw.circle(surf, S.C_LEAF2, (cx - 4, cy - 3), 6)
        elif z == top - 1:                             # branches + leaves
            pygame.draw.rect(surf, S.C_TRUNK, (cx - 2, cy - 4, 4, 14))
            for dx in (-11, 11):
                pygame.draw.line(surf, S.C_TRUNK, (cx, cy + 2), (cx + dx, cy - 6), 2)
                pygame.draw.circle(surf, S.C_LEAF, (cx + dx, cy - 6), 5)
        else:                                          # trunk
            pygame.draw.rect(surf, S.C_TRUNK, (cx - 3, cy - 6, 6, 18))
