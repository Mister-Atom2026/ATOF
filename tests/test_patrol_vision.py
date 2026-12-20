"""City patrol sensors, radar rendering and alert cooldown."""

from types import SimpleNamespace

import pygame
import pytest

import engine
from wanted_system import SCANNER_DECAY_FRAMES, WantedState


@pytest.mark.parametrize("continue_game", [False, True])
def test_open_world_initializes_patrols_after_loading_collision_mask(monkeypatch, continue_game):
    mask = clear_map()
    assets = SimpleNamespace(
        atom=None, original_nav_map=None, world_background=None,
        full_map=None, collision_mask=mask,
    )
    audio = SimpleNamespace(
        phone_click=None, engine_channel=None, crash_channel=None,
        footstep_channel=None, horn_channel=None, car_sounds={}, footsteps={},
    )
    monkeypatch.setattr(engine, "load_game_resources", lambda *args: SimpleNamespace(assets=assets, audio=audio))
    monkeypatch.setattr(engine.traffic, "init_traffic", lambda *args: [])
    monkeypatch.setattr(engine, "load_game_save", lambda: None)
    monkeypatch.setattr(engine, "get_phone_settings", lambda: {})
    monkeypatch.setattr(engine, "configure_game_audio", lambda *args: None)
    monkeypatch.setattr(engine.traffic, "configure_audio", lambda *args: None)
    monkeypatch.setattr(engine.WeaponWheel, "new_game", lambda: SimpleNamespace(bind_reload_audio=lambda audio: None))

    class PatrolsInitialized(Exception):
        pass

    def check_mask(collision_mask):
        assert collision_mask is mask
        raise PatrolsInitialized

    monkeypatch.setattr(engine, "_create_patrol_drones", check_mask)
    with pytest.raises(PatrolsInitialized):
        engine.run_open_world(pygame.Surface((32, 32)), {}, continue_game=continue_game)


def clear_map():
    mask = pygame.Surface((800, 800))
    mask.fill((255, 255, 255))
    return mask


def unit_at(x=400, y=400, angle=180):
    # Traffic angle 180 faces right in world coordinates.
    return SimpleNamespace(pos=pygame.Vector2(x, y), angle=angle, is_alive=True)


def test_sensor_range_angle_and_heading():
    unit = unit_at()
    assert engine.vision_cone_contains(unit, (750, 400), None)
    assert not engine.vision_cone_contains(unit, (751, 400), None)
    for angle in (-40, 40):
        point = unit.pos + pygame.Vector2(100, 0).rotate(angle)
        assert engine.vision_cone_contains(unit, point, None)
    for angle in (-41, 41, 180):
        point = unit.pos + pygame.Vector2(100, 0).rotate(angle)
        assert not engine.vision_cone_contains(unit, point, None)
    unit.angle = 270
    assert engine.vision_cone_contains(unit, (400, 500), None)
    assert not engine.vision_cone_contains(unit, (500, 400), None)


def test_single_pixel_wall_blocks_sensor_and_radar_rays():
    mask = clear_map()
    pygame.draw.line(mask, (255, 0, 0), (450, 0), (450, 799))
    unit = unit_at()
    assert engine.line_of_sight(unit.pos, (449, 400), mask)
    assert not engine.line_of_sight(unit.pos, (451, 400), mask)
    assert not engine.vision_cone_contains(unit, (500, 400), mask)
    polygon = engine._vision_cone_polygon(unit, mask)
    assert all(point.x <= 449 for point in polygon)
    assert polygon[21].x == 449
    assert not engine.line_of_sight(unit.pos, (-1, 400), mask)


def test_radar_draws_clipped_sector_and_marker():
    mask = clear_map()
    pygame.draw.line(mask, (0, 0, 0), (450, 0), (450, 799))
    surface = pygame.Surface((160, 160), pygame.SRCALPHA)
    engine._draw_radar_patrols(surface, [unit_at()], mask, 0.2, 0.2, (0, 0))
    assert surface.get_at((80, 80)).a == 255
    assert 0 < surface.get_at((87, 80)).a < 255
    assert surface.get_at((95, 80)).a == 0


def test_sensor_cannot_see_through_touching_wall_corners():
    mask = clear_map()
    mask.set_at((401, 400), engine._constants.C_WALL)
    mask.set_at((400, 401), engine._constants.C_WALL)
    assert not engine.line_of_sight((400, 400), (402, 402), mask)


def test_drone_follows_loop_and_faces_direction():
    drone = engine.PatrolDrone([(100, 100), (200, 100), (200, 200)])
    drone.update(60)
    assert drone.pos == pygame.Vector2(145, 100)
    assert engine.vision_cone_contains(drone, (160, 100), None)
    drone.update(120)
    assert drone.pos.x == 200
    assert drone.pos.y == pytest.approx(135)
    assert engine.vision_cone_contains(drone, (200, 150), None)


def test_spawned_drones_follow_clear_paths(monkeypatch):
    monkeypatch.setattr(engine._constants, "GARAGE_POS", (200, 200))
    monkeypatch.setattr(engine._constants, "GUNSHOP_POS", (400, 400))
    monkeypatch.setattr(engine._constants, "NIGHT_DELIVERY_COPPER_POS", (600, 600))
    mask = clear_map()
    drones = engine._create_patrol_drones(mask)
    assert len(drones) == 3
    for drone in drones:
        points = drone.waypoints
        assert all(engine.line_of_sight(a, b, mask)
                   for a, b in zip(points, points[1:] + points[:1]))


def test_alert_cools_every_thirty_seconds_and_scan_restarts_timer():
    wanted = WantedState(level=3, fines=200)
    wanted.enable_scanner_alert()
    wanted.update(SCANNER_DECAY_FRAMES - 1, scanner_visible=False)
    assert wanted.level == 3
    wanted.update(1, scanner_visible=True)
    assert wanted.escape_timer == SCANNER_DECAY_FRAMES
    wanted.update(SCANNER_DECAY_FRAMES, scanner_visible=False)
    assert wanted.level == 2
    wanted.update(2 * SCANNER_DECAY_FRAMES + 10, scanner_visible=False)
    assert (wanted.level, wanted.escape_timer, wanted.fines) == (0, 0, 200)


def test_new_alert_uses_full_cooldown_and_vehicle_switch_does_not_accelerate():
    wanted = WantedState()
    wanted.enable_scanner_alert()
    wanted.raise_level(2)
    wanted.mark_vehicle_switch()
    wanted.update(SCANNER_DECAY_FRAMES - 1, scanner_visible=False)
    assert wanted.level == 2
    wanted.update(1, scanner_visible=False)
    assert wanted.level == 1
    wanted.clear()
    assert wanted.level == 0
    assert wanted.escape_timer == 0


def test_saved_scanner_timer_resumes_and_legacy_timer_gets_full_duration():
    restored = WantedState(level=2, escape_timer=100)
    restored.enable_scanner_alert(restore_remaining=True)
    restored.update(100, scanner_visible=False)
    assert restored.level == 1
    legacy = WantedState(level=2, escape_timer=100)
    legacy.enable_scanner_alert()
    assert legacy.escape_timer == SCANNER_DECAY_FRAMES


def test_skull_brightness_tracks_scan_without_changing_count():
    bright = engine._wanted_skull_icon(True, True)
    dim = engine._wanted_skull_icon(True, False)
    inactive = engine._wanted_skull_icon(False, False)
    assert bright.get_at((10, 4)) != dim.get_at((10, 4))
    assert dim.get_at((10, 4)) != inactive.get_at((10, 4))


def test_final_route_point_clears_alert_before_dialogue(monkeypatch):
    import night_delivery

    mission = night_delivery.NightDeliveryMission(
        copper_sprite=pygame.Surface((16, 16)), bandit_factory=None,
        create_projectile=None, game_font=None, small_font=None, title_font=None,
        stage=night_delivery.NightDeliveryMission.STAGE_CHASE,
    )
    monkeypatch.setattr(mission, "_update_copper_ai", lambda *args: None)
    wanted = WantedState(level=4)
    wanted.enable_scanner_alert()
    car = SimpleNamespace(pos=pygame.Vector2(engine._constants.GARAGE_POS))
    mission.update(
        1, atom=SimpleNamespace(pos=pygame.Vector2()), car=car, in_car=True,
        wanted=wanted, projectiles=[], weapons=None,
    )
    assert wanted.level == 0
    assert wanted.escape_timer == 0
    assert mission.dialogue is not None
