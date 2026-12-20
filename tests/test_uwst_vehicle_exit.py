from types import SimpleNamespace

import pygame

import engine
import traffic


def test_patrol_stops_and_places_two_actors_beside_car():
    patrol = traffic.PoliceTrafficCar("A", 1)
    patrol.pos = pygame.Vector2(500, 500)
    patrol.angle = 0
    patrol.is_uwst = True
    patrol.deployed_officers = []
    patrol.current_speed = patrol.speed = 5
    other = traffic.PoliceTrafficCar("A", 2)
    other.pos = pygame.Vector2(1800, 1800)
    other.is_uwst = True
    other.deployed_officers = []
    target = SimpleNamespace(pos=pygame.Vector2(700, 500))
    wanted = SimpleNamespace(level=2, last_known_pos=target.pos)
    engine._update_uwst_patrols([patrol, other], wanted, target, None, 1)
    assert len(patrol.deployed_officers) == 2
    side = pygame.Vector2(-traffic._forward(patrol.angle).y, traffic._forward(patrol.angle).x)
    offsets = [unit.pos - patrol.pos for unit in patrol.deployed_officers]
    assert offsets[0].dot(side) * offsets[1].dot(side) < 0
    assert patrol.deployment_stopped
    position = patrol.pos.copy()
    patrol.update(None, target, [patrol, other], "RED")
    assert patrol.pos == position
    assert patrol.current_speed == 0


def test_blocked_exit_waits_for_clearance():
    patrol = traffic.PoliceTrafficCar("A", 1)
    patrol.pos = pygame.Vector2(500, 500)
    patrol.is_uwst = True
    patrol.deployed_officers = []
    other = traffic.PoliceTrafficCar("A", 2)
    other.pos = pygame.Vector2(1800, 1800)
    other.is_uwst = True
    other.deployed_officers = []
    mask = pygame.Surface((2000, 2000))
    mask.fill("white")
    pygame.draw.rect(mask, engine._constants.C_WALL, (300, 300, 400, 400))
    target = SimpleNamespace(pos=pygame.Vector2(700, 500))
    wanted = SimpleNamespace(level=2, last_known_pos=target.pos)
    engine._update_uwst_patrols([patrol, other], wanted, target, mask, 1)
    assert not patrol.deployed_officers


def test_uwst_car_does_not_create_projectiles(monkeypatch):
    patrol = traffic.PoliceTrafficCar("A", 1)
    patrol.pos = pygame.Vector2(500, 500)
    patrol.is_uwst = True
    player = engine.Player(600, 500)
    car = engine.Car(-1000, -1000)
    wanted = engine.WantedLevel()
    wanted.level = 2
    monkeypatch.setattr(engine, "create_projectile", lambda *a, **kw: (_ for _ in ()).throw(
        AssertionError("UWST vehicle created a projectile")
    ))
    projectiles = []
    engine.update_combat_system(
        1, [], [], [patrol], projectiles, player, car, False, None, wanted, None
    )
    assert not projectiles
