import os
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import engine
import night_delivery
from mission_i18n import MISSION_TEXT, OBJECTIVES


def test_objective_translations_cover_all_languages():
    mission = SimpleNamespace(
        done=False, stage=night_delivery.NightDeliveryMission.STAGE_CHASE,
        STAGE_PICKUP_UZI=1, STAGE_DRIVE=2, STAGE_AMBUSH=3, STAGE_CHASE=4,
    )
    assert MISSION_TEXT.keys() == OBJECTIVES.keys()
    for language in MISSION_TEXT:
        assert engine._get_mission_objective_text(mission, language) == OBJECTIVES[language][3]
    mission.done = True
    assert engine._get_mission_objective_text(mission, "English") is None


def test_skull_icons_are_drawn_without_font_glyphs():
    bright = engine._wanted_skull_icon(True)
    dim = engine._wanted_skull_icon(False)
    assert bright.get_size() == dim.get_size() == (20, 22)
    assert bright.get_at((10, 4)) != dim.get_at((10, 4))
    assert bright.get_at((0, 0)).a == 0
