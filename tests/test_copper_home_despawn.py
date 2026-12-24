import pygame

import constants
import engine
import night_delivery
import save_system
import settings_manager


def make_mission(**kwargs):
    pygame.font.init()
    font = pygame.font.Font(None, 20)
    return night_delivery.NightDeliveryMission(
        copper_sprite=pygame.Surface((16, 16), pygame.SRCALPHA),
        bandit_factory=lambda pos: None,
        create_projectile=lambda *args, **kwargs: None,
        game_font=font,
        small_font=font,
        title_font=font,
        companion=engine.CompanionAI(constants.NIGHT_DELIVERY_COPPER_POS),
        **kwargs,
    )


def test_copper_disappears_after_reaching_house():
    mission = make_mission(done=True)
    mission._smart_step = lambda start, target, *args, **kwargs: target.copy()
    assert mission.companion_active
    mission._update_copper_home_route(1 / 60, None)
    mission._update_copper_home_route(1 / 60, None)
    assert mission.copper_in_house
    assert not mission.copper_returning_home
    assert not mission.companion_active
    assert not mission.companion_follows_indoors
    screen = pygame.Surface((100, 100))
    before = pygame.image.tobytes(screen, "RGB")
    mission.draw_world(screen, 0, 0)
    assert pygame.image.tobytes(screen, "RGB") == before


def test_completed_legacy_save_hides_copper(monkeypatch, tmp_path):
    path = tmp_path / "save.json"
    path.write_text(
        '{"player":{"x":10,"y":20},"car":{"x":30,"y":40},'
        '"night_delivery":{"done":true,"stage":5}}',
        encoding="utf-8",
    )
    loaded = settings_manager.load_game_save(path)
    state = save_system.restore_night_delivery_state(loaded["night_delivery"])
    assert state["copper_in_house"]
    mission = make_mission(**state)
    assert not mission.companion_active
    assert not mission.companion_follows_indoors


def test_completed_save_hides_copper_even_if_saved_on_route():
    state = save_system.restore_night_delivery_state(
        {"done": True, "stage": 5, "copper_in_house": False}
    )
    mission = make_mission(**state)
    assert not mission.companion_active
    assert not mission.copper_returning_home
