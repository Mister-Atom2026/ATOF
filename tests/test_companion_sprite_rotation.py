import math

import pygame
import pytest

import engine


@pytest.mark.parametrize("heading", [0, 45, 90, 135, 180, 225, 270, 315])
def test_companion_sprite_uses_atom_rotation_for_heading(heading):
    companion = engine.CompanionAI((50, 50))
    sprite = pygame.Surface((16, 16), pygame.SRCALPHA)
    pygame.draw.circle(sprite, (255, 255, 255), (8, 12), 2)
    companion.original_image = companion.image = sprite
    companion._smooth_rotate(heading, 1.0)

    actual = pygame.Surface((100, 100), pygame.SRCALPHA)
    expected = pygame.Surface((100, 100), pygame.SRCALPHA)
    companion.draw(actual, 0, 0)
    engine.draw_atom_character(expected, 50, 50, sprite, heading - 90)
    assert pygame.image.tobytes(actual, "RGBA") == pygame.image.tobytes(expected, "RGBA")

    pixels = pygame.mask.from_surface(actual)
    points = pixels.outline()
    center = pygame.Vector2(sum(x for x, _ in points) / len(points),
                            sum(y for _, y in points) / len(points))
    forward = pygame.Vector2(math.cos(math.radians(heading)), math.sin(math.radians(heading)))
    assert (center - pygame.Vector2(50, 50)).dot(forward) > 2


@pytest.mark.parametrize("heading", [0, 45, 90, 135, 180, 225, 270, 315])
def test_mission_draws_copper_with_atom_rotation(heading):
    import night_delivery

    companion = engine.CompanionAI((50, 50))
    companion._smooth_rotate(heading, 1.0)
    sprite = pygame.Surface((16, 16), pygame.SRCALPHA)
    pygame.draw.circle(sprite, (255, 255, 255), (8, 12), 2)
    mission = night_delivery.NightDeliveryMission.__new__(night_delivery.NightDeliveryMission)
    mission.done = False
    mission.copper_in_house = False
    mission._copper_waiting_for_player = False
    mission._companion = companion
    mission.copper_sprite = sprite
    mission.bandits = []

    actual = pygame.Surface((100, 100), pygame.SRCALPHA)
    expected = pygame.Surface((100, 100), pygame.SRCALPHA)
    mission.draw_world(actual, 0, 0)
    engine.draw_atom_character(expected, 50, 50, sprite, heading - 90)
    assert pygame.image.tobytes(actual, "RGBA") == pygame.image.tobytes(expected, "RGBA")
