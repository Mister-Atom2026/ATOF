import pytest
import pygame
import engine

@pytest.fixture(autouse=True)
def init_pygame():
    pygame.init()
    pygame.font.init()

def test_draw_gta56_top_right_hud_renders_without_error():
    screen = pygame.Surface((800, 600))
    engine.draw_gta56_top_right_hud(
        screen,
        money=1500,
        weapon_name="pistol",
        ammo=7,
        reserve_ammo=30,
        wanted_level=3,
        fine=100,
        bribe_cost=200,
        notice="POLICE SEARCHING",
    )
    # Cash text is rendered around sw - 24 = 776
    assert screen.get_at((750, 30)) != (0, 0, 0, 255)

def test_draw_gta56_minimap_renders_without_error():
    screen = pygame.Surface((800, 600))
    bg_img = pygame.Surface((1000, 1000))
    bg_img.fill((40, 60, 40))

    class DummyTarget:
        pos = pygame.Vector2(500, 500)

    engine.draw_gta56_minimap(
        screen,
        bg_img,
        DummyTarget(),
        world_w=1000,
        world_h=1000,
        hunger=80.0,
        health=90.0,
        wanted_level=2,
    )
    # Check that bottom-left area around (40, 500) has rendered minimap content
    assert screen.get_at((40, 500)) != (0, 0, 0, 255)

def test_draw_gta56_speedometer_renders_without_error():
    screen = pygame.Surface((800, 600))

    class DummyCar:
        speed = 10.0
        health = 80.0
        max_health = 100.0

    engine.draw_gta56_speedometer(DummyCar(), screen)
    # Check bottom-right area around (700, 550)
    assert screen.get_at((700, 550)) != (0, 0, 0, 255)
