import pygame

import constants
import traffic


def test_ambient_patrol_chance(monkeypatch):
    assert constants.NPC_TRAFFIC_PATROL_CHANCE == 0.25
    focus = pygame.Vector2(10000, 6680)
    monkeypatch.setattr(traffic.random, "random", lambda: 0.249)
    patrol = traffic.spawn_local_traffic(1, focus, mix_patrols=True)[0]
    assert isinstance(patrol, traffic.PoliceTrafficCar)
    assert patrol.ambient_traffic

    monkeypatch.setattr(traffic.random, "random", lambda: 0.25)
    civilian = traffic.spawn_local_traffic(1, focus, mix_patrols=True)[0]
    assert type(civilian) is traffic.TrafficCar
    assert civilian.ambient_traffic


def test_unmixed_traffic_remains_civilian(monkeypatch):
    monkeypatch.setattr(traffic.random, "random", lambda: 0.0)
    cars = traffic.spawn_local_traffic(1, (10000, 6680))
    assert cars and type(cars[0]) is traffic.TrafficCar
