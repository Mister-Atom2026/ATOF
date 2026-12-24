"""Mission 01: Copper cover, 50px approach, Enter-only dialogue, localization."""

import os
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

pygame.init()
pygame.display.set_mode((1, 1))

import engine
import night_delivery
from mission_i18n import MISSION_TEXT, OBJECTIVES, build_scripts


def _bandit(position):
    return SimpleNamespace(
        pos=pygame.Vector2(position),
        is_alive=True,
        GUARD_TO_COMBAT_PLAYER_DIST=0,
        GUARD_TO_COMBAT_SOUND_DIST=0,
        WEAPON_RANGE=0,
        fire_cooldown=1.0,
        is_reloading=False,
        ammo=7,
        magazine_size=7,
        WEAPON_FIRE_DELAY=1.0,
        WEAPON_RELOAD_TIME=1.5,
        WEAPON_PROJECTILE_SPEED=26.0,
        WEAPON_DAMAGE=34.0,
        activate_combat=lambda: None,
        update=lambda **kwargs: None,
    )


def _make_mission(copper_pos=(300, 300)):
    font = pygame.font.Font(None, 20)
    return night_delivery.NightDeliveryMission(
        copper_sprite=pygame.Surface((16, 16), pygame.SRCALPHA),
        bandit_factory=_bandit,
        create_projectile=lambda *a, **k: None,
        game_font=font,
        small_font=font,
        title_font=font,
        navigator=engine.WorldNavigator(),
        companion=engine.CompanionAI(copper_pos),
        stage=night_delivery.NightDeliveryMission.STAGE_AMBUSH,
    )


def _world_args(atom_pos, car_pos=(300, 300), col_mask=None):
    return dict(
        atom=SimpleNamespace(pos=pygame.Vector2(atom_pos)),
        car=SimpleNamespace(pos=pygame.Vector2(car_pos), angle=0),
        in_car=False,
        wanted=None,
        projectiles=[],
        weapons=None,
        col_mask=col_mask,
    )


def test_copper_hides_behind_car_opposite_bandits():
    mission = _make_mission((300, 250))
    mission._bandits_prepared = True
    mission.bandits = [_bandit((100, 300)), _bandit((120, 340))]
    mask = pygame.Surface((600, 600))
    mask.fill("white")
    args = _world_args((450, 300), (300, 300), mask)
    for _ in range(120):
        mission.update(1.0, **args)

    car_pos = pygame.Vector2((300, 300))
    threat = pygame.Vector2((110, 320))
    away = (car_pos - threat).normalize()
    to_copper = mission.copper_pos - car_pos
    assert to_copper.dot(away) > 0
    assert to_copper.length() >= 50

    # She holds cover even when Atom moves back toward the enemies.
    cover_pos = pygame.Vector2(mission.copper_pos)
    args["atom"].pos.update((160, 300))
    for _ in range(60):
        mission.update(1.0, **args)
    assert mission.copper_pos.distance_to(cover_pos) <= 20


def test_after_fight_requires_player_within_50px_of_copper():
    mission = _make_mission((300, 300))
    mission._bandits_prepared = True
    mission.bandits = [_bandit((100, 100))]
    args = _world_args((500, 500), (300, 300))
    mission.update(1.0, **args)
    mission.bandits[0].is_alive = False
    mission.update(1.0, **args)

    assert mission._copper_waiting_for_player
    assert mission.dialogue is None
    markers = list(mission.markers())
    assert len(markers) == 1
    assert markers[0].id == "mission.night_delivery.copper.cover"
    assert markers[0].position == tuple(mission.copper_pos)

    args["atom"].pos.update(mission.copper_pos + pygame.Vector2(60, 0))
    mission.update(1.0, **args)
    assert mission.dialogue is None

    args["atom"].pos.update(mission.copper_pos + pygame.Vector2(49, 0))
    mission.update(1.0, **args)
    assert mission.dialogue is night_delivery.AFTER_FIGHT_DIALOGUE
    assert not mission._copper_waiting_for_player


def test_dialogue_only_advances_on_enter():
    mission = _make_mission()
    keyboard = SimpleNamespace(matches=lambda event, key: event.key == key)
    args = dict(keyboard=keyboard, atom=SimpleNamespace(pos=(0, 0)),
                car=SimpleNamespace(pos=(0, 0)), in_car=False, game_state="CITY")
    mission._start_dialogue(night_delivery.ENTER_DIALOGUE)
    assert mission.dialogue_index == 0

    for key in (pygame.K_SPACE, pygame.K_e, pygame.K_f, pygame.K_ESCAPE, pygame.K_UP):
        mission.handle_event(pygame.event.Event(pygame.KEYDOWN, key=key), **args)
        assert mission.dialogue_index == 0

    mission.handle_event(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(10, 10)), **args
    )
    assert mission.dialogue_index == 0

    mission.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN), **args)
    assert mission.dialogue_index == 1
    mission.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_KP_ENTER), **args)
    assert mission.dialogue_index == 2


def test_mission_localization_covers_all_languages():
    assert MISSION_TEXT.keys() == OBJECTIVES.keys()
    for lang, text in MISSION_TEXT.items():
        assert "Enter" in text["hint_continue"] or "Entrée" in text["hint_continue"]
        assert "E /" not in text["hint_continue"]
        assert text["marker_copper"]
        assert text["hint_approach_copper"]
        assert all(len(script) >= 9 for script in build_scripts(lang).values())
        assert len(OBJECTIVES[lang]) == 4
