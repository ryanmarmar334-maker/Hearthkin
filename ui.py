# ui.py — the top status bar and the right-hand inspection panel.

import pygame
import settings as S


def _bar_color(v):
    if v < 30:  return S.C_BAD
    if v < 60:  return S.C_WARN
    return S.C_GOOD


def draw_topbar(surf, font, cal, speed, view_z, paused):
    pygame.draw.rect(surf, S.C_TOPBAR, (0, 0, S.WIDTH, S.TOPBAR))
    phase = "Day" if cal["is_day"] else "Night"
    clock = (f"Year {cal['year']}  {cal['season']}  "
             f"Wk{cal['week']} Day{cal['dow']}  {cal['hh']:02d}:{cal['mm']:02d} {phase}")
    surf.blit(font.render(clock, True, S.C_GOLD), (10, 4))
    spd = "PAUSED" if paused else f"x{speed}"
    surf.blit(font.render(spd, True, S.C_SELECT if paused else S.C_TEXT), (430, 4))
    if view_z == 0:
        zlabel = "ground"
    elif view_z > 0:
        zlabel = f"{view_z * S.FEET_PER_Z}ft up"
    else:
        zlabel = f"{-view_z * S.FEET_PER_Z}ft down"
    surf.blit(font.render(f"Z{view_z} {zlabel}", True, S.C_SELECT), (490, 4))
    hint = "L-click move/select · R-click act · arrows pan · wheel z · B build · Space pause · Esc quit"
    h = font.render(hint, True, S.C_DIM)
    surf.blit(h, (S.WIDTH - h.get_width() - 10, 4))


def _need_bar(surf, font, x, y, w, label, value):
    surf.blit(font.render(label, True, S.C_DIM), (x, y))
    by = y + 16
    pygame.draw.rect(surf, S.C_BAR_BG, (x, by, w, 12), border_radius=3)
    fw = int(w * max(0, min(100, value)) / 100)
    if fw > 0:
        pygame.draw.rect(surf, _bar_color(value), (x, by, fw, 12), border_radius=3)
    surf.blit(font.render(f"{int(value)}", True, S.C_TEXT), (x + w + 6, y + 6))


def _draw_stockpile(surf, font, world):
    px = S.PLAY_W
    sy = S.TOPBAR + S.PLAY_H - 112
    pygame.draw.line(surf, S.C_BAR_BG, (px + 12, sy), (px + S.PANEL_W - 12, sy), 1)
    surf.blit(font.render("SETTLEMENT", True, S.C_DIM), (px + 16, sy + 4))
    l1 = "  ".join(f"{k}:{world.stock[k]}" for k in ("wood", "stone", "ore", "ingot"))
    l2 = (f"grain:{world.stock['grain']}  food:{world.stock['food']}  "
          f"berries:{world.berry_count()}  water:{world.stock['water']}")
    counts = {k: 0 for k in S.TOOL_KINDS}
    for t in world.tools:
        counts[t["kind"]] = counts.get(t["kind"], 0) + 1
    tools_str = " ".join(f"{k[:2]}{counts[k]}" for k in S.TOOL_KINDS)
    l3 = f"bucket:{world.stock['bucket']}   tools {tools_str}"
    surf.blit(font.render(l1, True, S.C_GOLD), (px + 16, sy + 22))
    surf.blit(font.render(l2, True, S.C_GOLD), (px + 16, sy + 40))
    surf.blit(font.render(l3, True, S.C_GOLD), (px + 16, sy + 58))
    name, ins, _o = S.RECIPES[world.sel_recipe]
    cost = ", ".join(f"{v} {k}" for k, v in ins.items())
    surf.blit(font.render(f"Bench [C]: {name} ({cost})", True, S.C_DIM), (px + 16, sy + 78))


def draw_build_panel(surf, font, big, build_sel, world):
    """The build palette shown while in build mode — click a row to choose."""
    px = S.PLAY_W
    pygame.draw.rect(surf, S.C_PANEL, (px, S.TOPBAR, S.PANEL_W, S.PLAY_H))
    x = px + 16
    surf.blit(big.render("BUILD", True, S.C_GOLD), (x, S.TOPBAR + 12))
    surf.blit(font.render("click a row to choose", True, S.C_DIM), (x, S.TOPBAR + 40))
    y0 = S.TOPBAR + 60
    for i, (name, kind, mat, cost) in enumerate(S.BUILDABLES):
        y = y0 + i * 22
        if i == build_sel:
            pygame.draw.rect(surf, S.C_PANEL2, (px + 8, y - 2, S.PANEL_W - 16, 22))
        if cost:
            label = name + "  (" + ", ".join(f"{v} {k}" for k, v in cost.items()) + ")"
            col = S.C_TEXT if world.afford(cost) else S.C_BAD
        else:
            label = name + "  (labor)"
            col = S.C_TEXT
        if i == build_sel:
            col = S.C_SELECT
        surf.blit(font.render(label, True, col), (x, y))
    _draw_stockpile(surf, font, world)


def draw_panel(surf, font, big, selected, villagers, world):
    px = S.PLAY_W
    pygame.draw.rect(surf, S.C_PANEL, (px, S.TOPBAR, S.PANEL_W, S.PLAY_H))
    _draw_stockpile(surf, font, world)
    x = px + 16
    y = S.TOPBAR + 16

    if selected is None:
        surf.blit(big.render("Hearthkin", True, S.C_GOLD), (x, y))
        surf.blit(font.render("a fantasy life-sim", True, S.C_DIM), (x, y + 30))
        msg = ["", "Click a villager to inspect them.",
               "", "Select one, then right-click to",
               "assign work:",
               "  trees -> wood    rocks -> stone",
               "  field -> farming   bench -> craft",
               "or a bush/hut/shrine/villager to",
               "send them there.",
               "", "They may say no — it depends on",
               "how much they like you.",
               "", "PgUp/PgDn or the mouse-wheel",
               "change z-level: trees rise from",
               "trunk to branches to leafy crown."]
        for i, line in enumerate(msg):
            surf.blit(font.render(line, True, S.C_TEXT), (x, y + 60 + i * 20))
        return

    c = selected
    # header
    pygame.draw.circle(surf, c.color, (x + 12, y + 10), 11)
    surf.blit(big.render(c.name, True, S.C_TEXT), (x + 32, y - 2))
    gender = {"M": "Male", "F": "Female"}.get(c.gender, "—")
    sub = f"{c.race} · {gender} · {int(c.age)}" + ("  (You)" if c.controlled else "")
    surf.blit(font.render(sub, True, S.C_DIM), (x + 32, y + 22))
    y += 48

    surf.blit(font.render("Traits: " + ", ".join(c.traits), True, S.C_GOLD), (x, y))
    y += 24
    pr = c.player_rel
    pcol = S.C_GOOD if pr >= 8 else (S.C_BAD if pr <= -8 else S.C_DIM)
    surf.blit(font.render(f"Likes you: {S.rel_label(pr)} ({int(pr):+d})", True, pcol), (x, y))
    y += 22
    recent = sorted(c.opinions, key=lambda op: -abs(op["delta"]))
    for op in recent[:2]:                       # the reasons behind the number
        col = S.C_GOOD if op["delta"] > 0 else S.C_BAD
        surf.blit(font.render(f"  {op['delta']:+d} {op['text']}", True, col), (x, y))
        y += 18
    y += 4

    # mood + health share the highlight box
    pygame.draw.rect(surf, S.C_PANEL2, (x - 4, y - 4, S.PANEL_W - 24, 28), border_radius=4)
    surf.blit(font.render(f"Mood: {S.mood_label(c.mood)} ({int(c.mood)})",
                          True, _bar_color(c.mood)), (x, y))
    hp = font.render(f"HP {int(c.health)}", True, _bar_color(c.health))
    surf.blit(hp, (x + S.PANEL_W - 32 - hp.get_width(), y))
    y += 32

    # thoughts: the story behind the mood number
    strongest = sorted(c.thoughts, key=lambda th: -abs(th["mood"]))
    for th in strongest[:3]:
        col = S.C_GOOD if th["mood"] > 0 else S.C_BAD
        surf.blit(font.render(f"{th['mood']:+d} {th['text']}", True, col), (x, y))
        y += 18

    surf.blit(font.render(f"Now: {c.label}", True, S.C_TEXT), (x, y))
    y += 26

    surf.blit(font.render("NEEDS", True, S.C_DIM), (x, y))
    y += 20
    for n in S.NEEDS:
        _need_bar(surf, font, x, y, S.PANEL_W - 70, S.NEED_LABEL[n], c.needs[n])
        y += 32

    y += 4
    surf.blit(font.render("RELATIONSHIPS", True, S.C_DIM), (x, y))
    y += 20
    others = [o for o in villagers if o is not c]
    for o in others:
        score = c.rel.get(o.id, 0)
        col = S.C_GOOD if score >= 8 else (S.C_BAD if score <= -8 else S.C_DIM)
        line = f"{o.name}: {S.rel_label(score)} ({int(score):+d})"
        surf.blit(font.render(line, True, col), (x, y))
        y += 20

    skills = sorted(((k, lv) for k, lv in c.skills.items() if lv > 0.05),
                    key=lambda kv: -kv[1])
    if skills and y < S.TOPBAR + S.PLAY_H - 160:   # keep clear of the stockpile
        y += 4
        surf.blit(font.render("SKILLS", True, S.C_DIM), (x, y))
        y += 20
        for k, lv in skills[:2]:
            surf.blit(font.render(f"{k}: Lv {lv:.1f}", True, S.C_TEXT), (x, y))
            y += 20
