import pygame
import pytest

import engine
import save_system
import settings_manager


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_manager, "SAVE_SLOTS_DIR", tmp_path / "slots")
    monkeypatch.setattr(settings_manager, "GAME_SAVE_PATH", tmp_path / "legacy.json")
    return tmp_path


def state(money):
    return {
        "player": {"x": 20, "y": 30},
        "car": {"x": 40, "y": 50},
        "game_state": "CITY",
        "money": money,
        "last_mission": "Нічна доставка",
    }


def test_manual_slots_and_independent_autosave(storage):
    assert [s["slot"] for s in save_system.list_slots()] == ["autosave", 1, 2, 3, 4]
    save_system.save_manual(1, state(100))
    save_system.save_autosave(state(200))
    save_system.save_manual(1, state(300))
    assert save_system.load_slot(1)["money"] == 300
    assert save_system.load_slot(save_system.AUTOSAVE)["money"] == 200
    assert save_system.slot_info(1)["mission"] == "Нічна доставка"
    save_system.delete_manual(1)
    assert save_system.load_slot(1) is None
    assert save_system.load_latest()["money"] == 200
    with pytest.raises(ValueError):
        save_system.save_manual(save_system.AUTOSAVE, state(0))
    with pytest.raises(ValueError):
        save_system.delete_manual(save_system.AUTOSAVE)


def test_radio_below_mission_panel():
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_mode((800, 600))
    screen = pygame.display.get_surface()
    mission = engine.draw_mission_objective(screen, "Ціль: Закупіться у магазині")
    radio = engine._radio_panel_rect(800, (300, 25), (100, 20))
    assert radio.y > 64
    assert not mission.colliderect(radio)
    assert radio.top > mission.bottom


def test_officer_approaches_after_four_updates():
    officer = engine.HostileOfficer((100, 100))
    target = pygame.Vector2(400, 100)
    initial = officer.pos.distance_to(target)
    for _ in range(4):
        officer.update(0.1, target, pursue=True)
    assert officer.pos.distance_to(target) < initial
    assert officer.combat_state == "approach"
    close_target = officer.pos + pygame.Vector2(80, 0)
    officer.update(0.1, close_target, pursue=True)
    assert officer.combat_state != "retreat"
    assert officer.pos.distance_to(close_target) < 100


def test_bed_placement_and_load_normalization(storage):
    player = type("HousePlayer", (), {"pos": pygame.Vector2(300, 48)})()
    assert engine.place_player_at_bed(player) == "HOUSE"
    assert player.pos == pygame.Vector2(163, 158)
    save_system.save_manual(2, state(100))
    loaded = save_system.load_slot(2)
    assert loaded is not None
    assert engine.place_player_at_bed(player) == "HOUSE"
    assert player.pos == pygame.Vector2(163, 158)


def test_save_menu_confirmation_and_delete(storage, monkeypatch):
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_mode((800, 600))
    screen = pygame.display.get_surface()
    font = pygame.font.Font(None, 22)
    save_system.save_manual(1, state(100))
    events = iter([
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN),
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE),
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x),
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN),
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)]
    ])
    monkeypatch.setattr(pygame.event, "get", lambda: next(events))
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    assert engine.save_slot_menu(screen, font, font) == 1
    assert save_system.load_slot(1) is None


def test_autosave_cannot_be_overwritten_in_menu(storage, monkeypatch):
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_mode((800, 600))
    screen = pygame.display.get_surface()
    font = pygame.font.Font(None, 22)
    save_system.save_autosave(state(100))
    events = iter([
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP),
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN),
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DELETE),
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE),
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)],
        [],
    ])
    monkeypatch.setattr(pygame.event, "get", lambda: next(events, []))
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    assert engine.save_slot_menu(screen, font, font) == "BACK"
    assert save_system.load_slot(save_system.AUTOSAVE)["money"] == 100


def test_overwrite_requires_confirmation(storage, monkeypatch):
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_mode((800, 600))
    screen = pygame.display.get_surface()
    font = pygame.font.Font(None, 22)
    save_system.save_manual(1, state(100))
    keys = iter([pygame.K_RETURN, pygame.K_ESCAPE, pygame.K_RETURN, pygame.K_RETURN])
    monkeypatch.setattr(pygame.event, "get", lambda: [
        pygame.event.Event(pygame.KEYDOWN, key=next(keys))
    ])
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    slot = engine.save_slot_menu(screen, font, font)
    assert slot == 1
    assert save_system.load_slot(1)["money"] == 100
    save_system.save_manual(slot, state(300))
    assert save_system.load_slot(1)["money"] == 300


def test_load_menu_selects_any_slot(storage, monkeypatch):
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_mode((800, 600))
    screen = pygame.display.get_surface()
    font = pygame.font.Font(None, 22)
    save_system.save_autosave(state(200))
    save_system.save_manual(3, state(300))
    monkeypatch.setattr(pygame.event, "get", lambda: [
        pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN),
        pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN),
        pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN),
        pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN),
    ])
    assert engine.save_slot_menu(screen, font, font, load_mode=True) == 3


def test_continue_opens_slot_picker(storage, monkeypatch):
    import main

    save_system.save_manual(2, state(250))
    monkeypatch.setattr(main.engine, "save_slot_menu", lambda *args, **kwargs: 2)
    launched = []
    monkeypatch.setattr(main, "launch_open_world", lambda **kwargs: launched.append(kwargs) or True)
    assert main.start_open_world() is True
    assert launched[0]["continue_game"] is True
    assert launched[0]["save_data"]["money"] == 250


def test_autosave_preserves_mission_title_and_bed_spawn(storage):
    save_system.save_manual(1, state(500))
    mission_state = state(1500)
    mission_state["mission_title"] = "Нічна доставка"
    mission_state["house_player"] = {"x": 723, "y": 128, "angle": 0}
    save_system.save_autosave(mission_state)

    auto_info = save_system.slot_info(save_system.AUTOSAVE)
    assert not auto_info["empty"]
    assert auto_info["money"] == 1500
    assert auto_info["mission"] == "Нічна доставка"
    assert save_system.load_slot(1)["money"] == 500

    loaded = save_system.load_slot(save_system.AUTOSAVE)
    assert loaded["mission_title"] == "Нічна доставка"
    assert (loaded["house_player"]["x"], loaded["house_player"]["y"]) == (163.0, 158.0)

    player = type("HousePlayer", (), {"pos": pygame.Vector2(500, 300)})()
    assert engine.place_player_at_bed(player) == "HOUSE"
    assert tuple(player.pos) == save_system.BED_SPAWN == (163, 158)
