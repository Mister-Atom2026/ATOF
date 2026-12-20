from types import SimpleNamespace

import pygame

import engine
import traffic


def test_visibility_reuses_results_for_three_frames(monkeypatch):
    monkeypatch.setattr(engine, "_VISION_FRAME", 0)
    monkeypatch.setattr(engine, "_VISION_FOCUS", None)
    calls = []
    monkeypatch.setattr(engine, "line_of_sight", lambda *args: calls.append(args) or True)
    unit = SimpleNamespace(pos=pygame.Vector2(100, 100), angle=180)
    mask = pygame.Surface((500, 500))
    target = pygame.Vector2(200, 100)
    for _ in range(3):
        engine._begin_vision_frame(target)
        assert engine.vision_cone_contains(unit, target, mask)
    assert len(calls) == 1
    engine._begin_vision_frame(target)
    assert engine.vision_cone_contains(unit, target, mask)
    assert len(calls) == 2


def test_visibility_cache_invalidates_on_mask_and_position_change(monkeypatch):
    monkeypatch.setattr(engine, "_VISION_FRAME", 0)
    monkeypatch.setattr(engine, "_VISION_FOCUS", None)
    calls = []
    monkeypatch.setattr(engine, "line_of_sight", lambda *args: calls.append(args) or True)
    unit = SimpleNamespace(pos=pygame.Vector2(100, 100), angle=180)
    target = pygame.Vector2(200, 100)
    mask = pygame.Surface((500, 500))
    engine._begin_vision_frame(target)
    assert engine.vision_cone_contains(unit, target, mask)
    engine._begin_vision_frame(target)
    assert engine.vision_cone_contains(unit, target, mask.copy())
    unit.pos.x += 10
    assert engine.vision_cone_contains(unit, target, mask)
    assert len(calls) == 3


def test_npc_projectile_matches_player_appearance_and_speed():
    speed = engine.WeaponWheel.WEAPON_STATS["pistol"]["projectile_speed"]
    texture = engine._player_projectile_texture()
    assert texture is not None
    player = engine.create_projectile((0, 0), (100, 0), "player", speed=speed, damage=1, texture=texture)
    npc = engine.create_projectile((0, 0), (100, 0), "police", speed=1, damage=1)
    assert npc.velocity.length() == player.velocity.length()
    assert npc.texture is player.texture


def test_deployed_actors_join_world_once():
    patrol = traffic.PoliceTrafficCar("A", 1)
    patrol.pos = pygame.Vector2(500, 500)
    patrol.is_uwst = True
    patrol.deployed_officers = []
    other = traffic.PoliceTrafficCar("A", 2)
    other.pos = pygame.Vector2(1800, 1800)
    other.is_uwst = True
    other.deployed_officers = []
    target = SimpleNamespace(pos=pygame.Vector2(700, 500))
    wanted = SimpleNamespace(level=2, last_known_pos=target.pos)
    officers = []
    for _ in range(2):
        engine._update_uwst_patrols([patrol, other], wanted, target, None, 1, officers)
    assert len(officers) == 2
    assert all(unit.ai_state == "combat" for unit in officers)
    assert officers == patrol.deployed_officers
