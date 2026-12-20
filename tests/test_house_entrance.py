import pygame

import constants
import engine


def test_house_interaction_uses_city_door_coordinates():
    door = pygame.Vector2(constants.HOUSE_CITY_ENTRY_POS)
    outside = pygame.Vector2(constants.HOUSE_CITY_EXIT_POS)
    assert engine.HOUSE_POS == constants.HOUSE_CITY_ENTRY_POS
    assert engine._near_house_entry(door)
    assert engine._near_house_entry(outside)
    assert not engine._near_house_entry(door + pygame.Vector2(constants.HOUSE_ENTRY_RADIUS + 1, 0))
    assert not engine._near_house_entry(constants.HOUSE_ENTRY_SPOT)


def test_interior_spawn_is_walkable_and_next_to_exit():
    collision = pygame.transform.scale(
        pygame.image.load("ch_home/hkm.png"), (750, 300)
    )
    info = pygame.transform.scale(pygame.image.load("ch_home/him.png"), (750, 300))
    spawn = engine._safe_house_spawn(collision)
    assert spawn == pygame.Vector2(constants.HOUSE_ENTRY_SPOT)
    assert collision.get_at(tuple(map(int, spawn)))[:3] != (0, 0, 0)
    assert engine.check_house_exit(type("Player", (), {"pos": pygame.Vector2(300, 30)})(), info)
    assert not engine.check_house_exit(type("Player", (), {"pos": spawn})(), info)
