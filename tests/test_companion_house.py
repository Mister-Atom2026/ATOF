from types import SimpleNamespace

import pygame

import constants
import engine


def house_mask():
    return pygame.transform.scale(pygame.image.load("ch_home/hkm.png"), (750, 300))


def test_companion_enters_house_follows_and_returns_to_city():
    mask = house_mask()
    companion = engine.CompanionAI(constants.HOUSE_CITY_ENTRY_POS)
    player = SimpleNamespace(pos=pygame.Vector2(constants.HOUSE_ENTRY_SPOT))
    companion.change_scene("HOUSE", player.pos, mask)
    assert companion._scene == "HOUSE"
    assert companion.pos.distance_to(player.pos) <= 49
    assert engine._actor_can_stand(companion.pos, mask, ())
    start = companion.pos.copy()
    navigator = engine.WorldNavigator()
    for frame in range(160):
        player.pos.update(300, min(210, 48 + frame * 1.2))
        companion.update(1 / 60, player, None, False, navigator, mask)
    assert companion.pos.distance_to(start) > 20
    saved = companion.pos.copy()
    companion.change_scene("HOUSE", player.pos, mask)
    assert companion.pos == saved

    city = pygame.Surface((100, 100))
    city.fill("white")
    companion.change_scene("CITY", (50, 50), city)
    assert companion._scene == "CITY"
    assert companion.pos.distance_to(pygame.Vector2(50, 50)) <= 49
    assert not companion._player_trail
    assert not companion.in_car


def test_house_draws_companion_in_same_camera_space():
    visual = pygame.Surface((750, 300))
    screen = pygame.Surface((800, 600))
    player = engine.HousePlayer(300, 48)
    companion = engine.CompanionAI((320, 75))
    sprite = pygame.Surface((16, 16), pygame.SRCALPHA)
    sprite.fill((255, 0, 255, 255))
    companion.image = companion.original_image = sprite
    engine.draw_house_scene(screen, visual, None, player, None, {}, companion)
    cam_x, cam_y, _ = engine.interior_camera(player.pos, visual.get_size(), screen.get_size())
    point = (round(companion.pos.x * engine.INTERIOR_CAMERA_ZOOM - cam_x),
             round(companion.pos.y * engine.INTERIOR_CAMERA_ZOOM - cam_y))
    assert screen.get_at(point)[:3] == (255, 0, 255)


def test_companion_matches_atom_interior_sprite_size_and_rotation():
    source = pygame.Surface((16, 16), pygame.SRCALPHA)
    pygame.draw.polygon(source, (220, 130, 40), [(2, 5), (12, 3), (14, 10), (8, 14), (3, 10)])
    companion = engine.CompanionAI((120, 120))
    companion.image = companion.original_image = source
    player = engine.HousePlayer(120, 120)
    player.image = pygame.transform.scale(source, (48, 48))
    for angle in (0, 30, 45, 90, 135, 180, 270):
        companion.render_angle = player.angle = angle
        actual = pygame.Surface((300, 300), pygame.SRCALPHA)
        expected = pygame.Surface((300, 300), pygame.SRCALPHA)
        companion.draw(actual, 0, 0, zoom=4)
        player.draw(expected, 0, 0, zoom=4)
        assert pygame.image.tobytes(actual, "RGBA") == pygame.image.tobytes(expected, "RGBA")


def test_companion_steps_aside_when_player_overlaps():
    mask = pygame.Surface((200, 200))
    mask.fill("white")
    companion = engine.CompanionAI((100, 100))
    for _ in range(12):
        companion.keep_clear_of_player((100, 100), mask, 1 / 60)
    assert companion.pos.distance_to(pygame.Vector2(100, 100)) >= 42 - 1e-6


def test_interior_rotation_matches_original_atom_rendering():
    sprite = pygame.Surface((48, 48), pygame.SRCALPHA)
    pygame.draw.polygon(sprite, (255, 130, 0), [(6, 24), (24, 6), (42, 24), (24, 42)])
    actual = pygame.Surface((300, 300), pygame.SRCALPHA)
    expected = pygame.Surface((300, 300), pygame.SRCALPHA)
    engine._draw_interior_actor_sprite(actual, sprite, (150, 150), 37, 4)
    rotated = pygame.transform.rotate(sprite, -37)
    scaled = pygame.transform.smoothscale(rotated, (rotated.get_width() * 4, rotated.get_height() * 4))
    expected.blit(scaled, scaled.get_rect(center=(150, 150)))
    assert pygame.image.tobytes(actual, "RGBA") == pygame.image.tobytes(expected, "RGBA")
