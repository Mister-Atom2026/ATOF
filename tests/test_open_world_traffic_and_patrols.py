"""Open-world civilian traffic and UWST patrol response on the real city map."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

import constants
import engine
import traffic


@pytest.fixture(scope="module")
def city_collision_mask():
    pygame.init()
    pygame.display.set_mode((1, 1))
    source = pygame.image.load("world/vyshneve_collision.png").convert()
    mask = pygame.transform.scale(
        source, (constants.WORLD_WIDTH * 4, constants.WORLD_HEIGHT * 4)
    )
    traffic.prepare_collision_mask(mask, source)
    return mask


def _spawn_civilians(focus, mask):
    return traffic.spawn_local_traffic(
        constants.NPC_TRAFFIC_LIMIT, focus,
        player_positions=(focus, (-1000, -1000)), col_mask=mask,
    )


@pytest.mark.parametrize("focus", [
    constants.HOUSE_CITY_EXIT_POS,
    constants.GARAGE_POS,
    constants.GUNSHOP_POS,
])
def test_civilian_traffic_spawns_near_player(city_collision_mask, focus):
    cars = _spawn_civilians(focus, city_collision_mask)
    assert len(cars) >= 10
    for car in cars:
        assert not car.is_police
        assert 300 <= car.pos.distance_to(focus) <= 1700
        assert traffic.can_spawn_traffic_car(car, [], (focus,), city_collision_mask)


def test_civilian_traffic_drives_along_northern_roads(city_collision_mask):
    focus = pygame.Vector2(constants.HOUSE_CITY_EXIT_POS)
    cars = _spawn_civilians(focus, city_collision_mask)
    player_car = engine.Car(-1000, -1000)
    start_positions = [car.pos.copy() for car in cars]
    for _ in range(180):
        for car in cars:
            car.update(city_collision_mask, player_car, cars, "RED", 1.0)
    moved = sum(
        car.pos.distance_squared_to(start) > 100 ** 2
        for car, start in zip(cars, start_positions)
    )
    assert moved >= 5


@pytest.mark.parametrize("focus", [
    constants.HOUSE_CITY_EXIT_POS,   # near northern road intersections
    (10000, 6680),                   # middle of a long road segment
])
def test_uwst_patrols_spawn_and_pursue_during_wanted(city_collision_mask, focus):
    target = engine.Player(*focus)
    player_car = engine.Car(*focus)
    wanted = engine.WantedLevel(2)
    cars = []
    engine._update_uwst_patrols(cars, wanted, target, city_collision_mask, 1.0)
    assert len(cars) == 2
    for patrol in cars:
        assert patrol.is_uwst
        assert patrol.state == "chasing"
        assert patrol.player_target
        assert patrol.siren_active
        assert patrol.target_car is target
        assert patrol.pos.distance_to(target.pos) >= 300
        assert traffic.can_spawn_traffic_car(
            patrol, [], (target.pos,), city_collision_mask
        )
    before = [patrol.pos.copy() for patrol in cars]
    for _ in range(90):
        engine._update_uwst_patrols(cars, wanted, target, city_collision_mask, 1.0)
        for patrol in cars:
            patrol.update(city_collision_mask, player_car, cars, "RED", 1.0)
    assert any(
        patrol.pos.distance_squared_to(start) > 50 ** 2
        for patrol, start in zip(cars, before)
    )


def test_uwst_patrols_retire_when_wanted_clears(city_collision_mask):
    target = engine.Player(*constants.HOUSE_CITY_EXIT_POS)
    wanted = engine.WantedLevel(3)
    cars = []
    engine._update_uwst_patrols(cars, wanted, target, city_collision_mask, 1.0)
    assert len(cars) == 3
    wanted.clear()
    engine._update_uwst_patrols(cars, wanted, target, city_collision_mask, 1.0)
    assert not cars
