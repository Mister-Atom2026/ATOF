from types import SimpleNamespace

import pygame

import engine


def test_blocked_exit_keeps_player_in_car_then_allows_exit():
    car = SimpleNamespace(pos=pygame.Vector2(150, 150), angle=35)
    player = SimpleNamespace(pos=pygame.Vector2(150, 150), is_moving=True)
    mask = pygame.Surface((300, 300))
    mask.fill("black")
    assert engine.handle_car_logic(player, car, True, mask) is True
    assert player.pos == car.pos
    mask.fill("white")
    assert engine.handle_car_logic(player, car, True, mask) is False
    assert player.pos != car.pos
    local = (player.pos - car.pos).rotate(-car.angle)
    assert abs(local.x) >= 46 or abs(local.y) >= 22


def test_exit_avoids_other_cars_and_walls():
    car = SimpleNamespace(pos=pygame.Vector2(150, 150), angle=0)
    mask = pygame.Surface((300, 300))
    mask.fill("white")
    first = engine._safe_car_exit_position(None, car, mask)
    blocker = SimpleNamespace(pos=first, angle=0)
    second = engine._safe_car_exit_position(None, car, mask, [blocker])
    assert second is not None
    local = (second - blocker.pos).rotate(-blocker.angle)
    assert abs(local.x) >= 46 or abs(local.y) >= 22


def test_companion_waits_inside_until_exit_is_clear():
    car = SimpleNamespace(pos=pygame.Vector2(150, 150), angle=0)
    player = SimpleNamespace(pos=pygame.Vector2(30, 30))
    companion = engine.CompanionAI((150, 150))
    companion.in_car = companion._prev_in_car = True
    mask = pygame.Surface((300, 300))
    mask.fill("black")
    companion.update(1 / 60, player, car, False, engine.WorldNavigator(), mask)
    assert companion.in_car
    mask.fill("white")
    companion.update(1 / 60, player, car, False, engine.WorldNavigator(), mask)
    assert not companion.in_car
    assert companion.pos != car.pos
