import json

import engine
import settings_manager
import traffic
from traffic_patrol_policy import TrafficPatrolPolicy


def test_crimes_and_peaceful_days_adjust_percentage_points():
    policy = TrafficPatrolPolicy()
    assert policy.chance == 0.25
    policy.record_crime()
    policy.record_crime()
    assert policy.percent == 27
    policy.advance_days(1)
    assert policy.percent == 27
    policy.advance_days(1)
    assert policy.percent == 26
    policy.record_crime()
    policy.advance_days(3)
    assert policy.percent == 25


def test_limits_and_save_roundtrip():
    policy = TrafficPatrolPolicy(79)
    policy.record_crime()
    policy.record_crime()
    assert policy.percent == 80
    restored = TrafficPatrolPolicy.from_save_data(policy.to_save_data())
    restored.advance_days(1)
    assert restored.percent == 80
    restored.advance_days(100)
    assert restored.percent == 0
    assert TrafficPatrolPolicy.from_save_data({}).percent == 25


def test_wanted_event_updates_policy():
    wanted = engine.WantedLevel()
    wanted.traffic_patrol_policy = TrafficPatrolPolicy()
    wanted.raise_level(1)
    assert wanted.traffic_patrol_policy.percent == 26
    assert wanted.traffic_patrol_policy.day_had_crime


def test_save_loader_preserves_patrol_policy(tmp_path):
    path = tmp_path / "save.json"
    path.write_text(json.dumps({
        "player": {"x": 1, "y": 2},
        "car": {"x": 3, "y": 4},
        "traffic_patrol_percent": 42,
        "traffic_day_had_crime": True,
    }), encoding="utf-8")
    policy = TrafficPatrolPolicy.from_save_data(settings_manager.load_game_save(path))
    assert policy.percent == 42
    assert policy.day_had_crime
    policy.advance_days(1)
    assert policy.percent == 42


def test_spawn_uses_current_patrol_share(monkeypatch):
    monkeypatch.setattr(traffic.random, "random", lambda: 0.40)
    patrol = traffic.spawn_local_traffic(
        1, (10000, 6680), mix_patrols=True, patrol_chance=0.41
    )[0]
    assert isinstance(patrol, traffic.PoliceTrafficCar)
    civilian = traffic.spawn_local_traffic(
        1, (10000, 6680), mix_patrols=True, patrol_chance=0.40
    )[0]
    assert type(civilian) is traffic.TrafficCar
