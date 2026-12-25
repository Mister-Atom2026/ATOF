from types import SimpleNamespace

import pygame

import constants
import engine
import traffic


def test_authored_graph_is_shared_and_has_valid_edges():
    assert traffic.TRAFFIC_NODES == constants.TRAFFIC_NODES
    assert set(constants.TRAFFIC_NODES) == set(
        "A B C D E F G H I K L M N A1 B1 C1 D1 E1 F1".split()
    )
    for node in constants.TRAFFIC_NODES.values():
        assert node["next"]
        assert all(target in constants.TRAFFIC_NODES for target in node["next"])


def test_civilian_spawns_outside_view_and_already_moving():
    focus = pygame.Vector2(10000, 6680)
    assert traffic.spawn_local_traffic(3, focus, is_visible=lambda car: True) == []
    cars = traffic.spawn_local_traffic(3, focus, is_visible=lambda car: False)
    assert cars
    for car in cars:
        assert car.current_speed > 0
        assert car.motion_velocity.length() > 0
        assert car.target_node in constants.TRAFFIC_NODES


def test_distant_civilian_survives_grace_period_and_visible_area():
    camera = engine.Camera2D((1280, 720), (10000, 10000))
    focus = pygame.Vector2(4000, 4000)
    camera.follow(focus)
    car = SimpleNamespace(pos=pygame.Vector2(7000, 4000), is_alive=True,
                          is_police=False, traffic_age_frames=0)
    cars = [car]
    engine._retire_distant_civilians(cars, camera, (1280, 720), 1.25, focus)
    assert cars == [car]
    car.traffic_age_frames = 8 * 60
    engine._retire_distant_civilians(cars, camera, (1280, 720), 1.25, focus)
    assert cars == []
