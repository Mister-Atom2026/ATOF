import pygame
from types import SimpleNamespace

import engine


def test_player_status_renders():
    pygame.font.init()
    screen = pygame.Surface((800, 600))
    engine.draw_player_status(screen, None, 7, 30, 3, {})
    assert pygame.mask.from_threshold(screen, (0, 0, 0), (1, 1, 1)).count() < 800 * 600


def test_minimap_renders():
    pygame.font.init()
    screen = pygame.Surface((800, 600))
    background = pygame.Surface((1000, 1000))
    background.fill((40, 60, 40))
    target = SimpleNamespace(pos=pygame.Vector2(500, 500), angle=0)
    engine.draw_gta_minimap(screen, background, target, 1000, 1000, hunger=80, health=90)
    assert screen.get_at((670, 470)) != (0, 0, 0, 255)


def test_speedometer_renders():
    pygame.font.init()
    screen = pygame.Surface((800, 600))
    car = SimpleNamespace(speed=10, health=80, max_health=100, ui_radius=45,
                          ui_font=pygame.font.Font(None, 16))
    engine.Car.draw_speedometer(car, screen)
    assert pygame.mask.from_threshold(screen, (0, 0, 0), (1, 1, 1)).count() < 800 * 600
