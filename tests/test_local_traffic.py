import pygame
import traffic


def test_spawn_clearance_from_both_player_positions():
    car = traffic.TrafficCar("A", 1)
    car.pos = pygame.Vector2(1000, 1000)
    assert not traffic.can_spawn_traffic_car(car, [], [(1299, 1000)])
    assert not traffic.can_spawn_traffic_car(car, [], [(0, 0), (1000, 1299)])
    assert traffic.can_spawn_traffic_car(car, [], [(1300, 1000)])


def test_spawn_checks_vehicle_silhouettes():
    car = traffic.TrafficCar("A", 1)
    other = traffic.TrafficCar("B", 2)
    other.pos = car.pos.copy()
    assert not traffic.can_spawn_traffic_car(car, [other])
    other.pos.x += 500
    assert traffic.can_spawn_traffic_car(car, [other])


def test_local_spawns_stay_in_window_and_clear_each_other():
    focus = pygame.Vector2(10000, 6680)
    cars = traffic.spawn_local_traffic(12, focus, player_positions=[focus])
    assert cars
    for index, car in enumerate(cars):
        assert 300 <= car.pos.distance_to(focus) <= 1700
        assert traffic.can_spawn_traffic_car(car, cars[:index], [focus])


def test_vehicle_exit_leaves_car_free_to_move():
    import engine

    car = traffic.TrafficCar("A", 1)
    car.pos = pygame.Vector2(1000, 1000)
    car.angle = 0
    exit_pos = engine._vehicle_exit_position(car, None, [car])
    assert exit_pos is not None
    assert exit_pos.distance_to(car.pos) >= 50
    driver = engine.FleeingDriver(exit_pos, car.pos)
    destination = car.pos + pygame.Vector2(0, 20)
    assert traffic.can_move_to(car, destination, [], pedestrians=[driver])


def test_vehicle_exit_avoids_blocked_side():
    import engine

    car = traffic.TrafficCar("A", 1)
    car.pos = pygame.Vector2(1000, 1000)
    car.angle = 0
    side = pygame.Vector2(-traffic._forward(car.angle).y, traffic._forward(car.angle).x)
    blocker = traffic.TrafficCar("A", 2)
    blocker.pos = car.pos + side * 65
    blocker.angle = car.angle
    exit_pos = engine._vehicle_exit_position(car, None, [car, blocker])
    assert exit_pos is not None
    assert (exit_pos - car.pos).dot(side) < 0
