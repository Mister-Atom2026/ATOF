import pygame

import save_system
import settings_manager
import engine


def test_delete_autosave_only_removes_autosave(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_manager, "SAVE_SLOTS_DIR", tmp_path / "slots")
    monkeypatch.setattr(settings_manager, "GAME_SAVE_PATH", tmp_path / "legacy.json")
    state = {"player": {"x": 1, "y": 2}, "car": {"x": 3, "y": 4}, "game_state": "CITY", "money": 50, "last_mission": "M"}
    save_system.save_autosave(state)
    save_system.save_manual(1, dict(state, money=99))
    assert save_system.load_slot(save_system.AUTOSAVE)["money"] == 50
    save_system.delete_autosave()
    assert save_system.load_slot(save_system.AUTOSAVE) is None
    assert save_system.load_slot(1)["money"] == 99


def test_autosave_setting_defaults_and_normalizes(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_manager, "SETTINGS_PATH", tmp_path / "settings.json")
    settings = settings_manager.load_settings()
    assert settings["autosave_enabled"] is True
    settings_manager.save_settings({"autosave_enabled": False})
    loaded = settings_manager.load_settings()
    assert loaded["autosave_enabled"] is False


def test_save_menu_can_clear_autosave(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_manager, "SAVE_SLOTS_DIR", tmp_path / "slots")
    monkeypatch.setattr(settings_manager, "GAME_SAVE_PATH", tmp_path / "legacy.json")
    pygame.display.init()
    pygame.font.init()
    pygame.display.set_mode((800, 600))
    screen = pygame.display.get_surface()
    font = pygame.font.Font(None, 22)
    save_system.save_autosave({"player": {"x": 1, "y": 2}, "car": {"x": 3, "y": 4}, "game_state": "CITY", "money": 77, "last_mission": "M"})
    events = iter([
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP),      # select autosave
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DELETE),  # ask delete autosave
         pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)], # confirm
        [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)], # exit menu
        [],
    ])
    monkeypatch.setattr(pygame.event, "get", lambda: next(events, []))
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    assert engine.save_slot_menu(screen, font, font) == "BACK"
    assert save_system.load_slot(save_system.AUTOSAVE) is None
