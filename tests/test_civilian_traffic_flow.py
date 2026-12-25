from types import SimpleNamespace

import pygame

import constants
import traffic


def test_junction_clears_for_occupied_center():
    car = traffic.TrafficCar("A", 2)
    center = pygame.Vector2(constants.TRAFFIC_NODES["B"]["pos"])
    car.target_node = "B"
    car.pos = center - pygame.Vector2(130, 0)
    car.angle = 180
    occupying = SimpleNamespace(pos=center.copy(), is_alive=True, id=1, angle=180)
    assert traffic._civilian_junction_yield(car, [occupying])
    car.pos = center - pygame.Vector2(40, 0)
    assert not traffic._civilian_junction_yield(car, [occupying])
    car.pos = center - pygame.Vector2(130, 0)
    occupying.pos = center + pygame.Vector2(100, 0)
    assert not traffic._civilian_junction_yield(car, [occupying])


def test_only_one_opposing_civilian_starts_recovery():
    first = traffic.TrafficCar("A", 1)
    second = traffic.TrafficCar("B", 2)
    first.pos.update(1000, 1000)
    second.pos.update(1080, 1000)
    first.angle, second.angle = 180, 0
    first.current_speed = second.current_speed = 0
    first._update_stall_state([second], None, 150, True)
    second._update_stall_state([first], None, 150, True)
    assert first.reverse_timer == 0
    assert second.reverse_timer > 0
    assert second.deadlock_cooldown > 0


def test_civilian_spawns_are_spaced():
    focus = pygame.Vector2(10000, 6680)
    cars = traffic.spawn_local_traffic(8, focus, player_positions=[focus])
    assert cars
    for index, car in enumerate(cars):
        assert car.pos.distance_to(focus) >= constants.NPC_TRAFFIC_MIN_SPACING
        assert all(car.pos.distance_to(other.pos) >= constants.NPC_TRAFFIC_MIN_SPACING
                   for other in cars[:index])
