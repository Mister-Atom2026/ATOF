import pygame

import engine
import engine_ui


def test_companion_name_does_not_overlap_prefix():
    screen = pygame.Surface((800, 600))
    screen.fill("white")
    panel = engine.draw_return_to_companion_prompt(screen, "Мідь")
    white_x, orange_x = [], []
    for x in range(panel.left + 8, panel.right - 8):
        for y in range(panel.top + 12, panel.bottom - 12):
            r, g, b = screen.get_at((x, y))[:3]
            if r > 210 and g > 210 and b > 210:
                white_x.append(x)
            if r > 200 and 80 < g < 180 and b < 100:
                orange_x.append(x)
    assert white_x and orange_x
    assert max(white_x) < min(orange_x)


def test_hud_panels_have_no_bright_sheen():
    screen = pygame.Surface((800, 600))
    screen.fill("white")
    panels = [
        engine.draw_return_to_companion_prompt(screen, "Мідь"),
        engine.draw_mission_objective(screen, "Ціль: Поверніться додому"),
    ]
    for panel in panels:
        assert max(screen.get_at((panel.right - 12, panel.top + 10))[:3]) < 80
    cached_panel = engine_ui.get_glass_panel_surface((200, 60), alpha=240)
    assert max(cached_panel.get_at((30, 10))[:3]) < 80
