"""Mission 01 — «Нічна доставка» regression coverage."""

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

pygame.init()
pygame.display.set_mode((1, 1))

import constants
import engine
import night_delivery
import settings_manager


class _FakeBandit:
    def __init__(self, position):
        self.pos = pygame.Vector2(position)
        self.is_alive = True
        self.fire_cooldown = 0.0
        self.damage_taken = 0.0
        self.health = 100.0

    def take_damage(self, amount, *, impact_vector=None):
        self.health -= amount
        self.damage_taken += amount
        if self.health <= 0:
            self.is_alive = False

    def draw(self, screen, offset_x, offset_y):
        pass


def _make_mission(**kwargs):
    font = pygame.font.Font(None, 20)
    defaults = dict(
        copper_sprite=pygame.Surface((48, 48), pygame.SRCALPHA),
        bandit_factory=lambda pos: _FakeBandit(pos),
        create_projectile=lambda *a, **k: SimpleNamespace(
            owner=k.get("owner", a[2] if len(a) > 2 else "police"),
            position=a[0],
            damage=k.get("damage", 10),
        ),
        game_font=font,
        small_font=font,
        title_font=font,
    )
    defaults.update(kwargs)
    return night_delivery.NightDeliveryMission(**defaults)


class NightDeliveryTests(unittest.TestCase):
    def test_marker_letters_include_all_quest_givers(self):
        letters = constants.QUEST_MARKER_LETTERS
        self.assertEqual(letters["atom"], "A")
        self.assertEqual(letters["copper"], "C")
        self.assertEqual(letters["cesium"], "Cs")
        self.assertEqual(letters["platinum"], "P")

    def test_dialogues_match_the_script(self):
        self.assertEqual(len(night_delivery.ENTER_DIALOGUE), 17)
        self.assertEqual(len(night_delivery.AFTER_FIGHT_DIALOGUE), 10)
        self.assertEqual(len(night_delivery.COMPLETE_DIALOGUE), 11)
        self.assertEqual(
            night_delivery.ENTER_DIALOGUE[0][0::2],
            ("atom", "Ну ти й швидко встигла натягнути куртку й вискочити на вулицю."),
        )
        self.assertTrue(
            any("з Узі ти справляєшся в рази краще" in line and emotion == "laughing"
                for _speaker, emotion, line in night_delivery.AFTER_FIGHT_DIALOGUE)
        )
        self.assertTrue(
            any("створена дляpattern" in line and emotion == "cheerful"
                for _speaker, emotion, line in night_delivery.COMPLETE_DIALOGUE)
            or any("пристрасть" in line and emotion == "laughing"
                for _speaker, emotion, line in night_delivery.COMPLETE_DIALOGUE)
        )

    def test_portraits_resolve_to_128x128_files(self):
        for character in ("atom", "copper", "cesium", "platinum"):
            for emotion in ("neutral", "smiling", "serious", "laughing", "ironic", "sad"):
                path = night_delivery.portrait_path(character, emotion)
                self.assertTrue(os.path.exists(path), path)
                self.assertEqual(pygame.image.load(path).get_size(), (128, 128))

    def test_mission_starts_only_from_copper_marker(self):
        mission = _make_mission()
        keyboard = SimpleNamespace(matches=lambda event, key: event.key == key)
        atom = SimpleNamespace(pos=pygame.Vector2(0, 0))
        car = SimpleNamespace(pos=pygame.Vector2(0, 0))
        far = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e)
        self.assertFalse(mission.handle_event(
            far, keyboard, atom=atom, car=car, in_car=False, game_state="CITY"
        ))
        self.assertIsNone(mission.dialogue)

        atom.pos.update(
            constants.NIGHT_DELIVERY_COPPER_POS[0] + 50,
            constants.NIGHT_DELIVERY_COPPER_POS[1],
        )
        self.assertTrue(mission.handle_event(
            far, keyboard, atom=atom, car=car, in_car=False, game_state="CITY"
        ))
        self.assertIs(mission.dialogue, night_delivery.ENTER_DIALOGUE)
        self.assertTrue(mission.blocked)

    def test_stage_flow_reward_and_done(self):
        mission = _make_mission()
        mission._start_dialogue(night_delivery.ENTER_DIALOGUE)
        for _ in night_delivery.ENTER_DIALOGUE:
            mission._advance_dialogue()
        self.assertEqual(mission.stage, mission.STAGE_PICKUP_UZI)
        self.assertIn(
            "mission.night_delivery.house_uzi",
            [marker.id for marker in mission.markers()],
        )
        mission.complete_house_uzi_pickup()
        self.assertTrue(mission.uzi_taken)
        self.assertEqual(mission.stage, mission.STAGE_DRIVE)

        car = SimpleNamespace(pos=pygame.Vector2(constants.NIGHT_DELIVERY_ROADSIDE_POS))
        atom = SimpleNamespace(pos=pygame.Vector2(0, 0))
        wanted = SimpleNamespace(level=0, clear=lambda: setattr(wanted, "level", 0))
        weapons = SimpleNamespace(
            weapon_pickups=set(), collect_uzi=lambda: weapons.weapon_pickups.add("uzi")
        )
        projectiles = []
        mission.update(
            1.0, atom=atom, car=car, in_car=True, wanted=wanted,
            projectiles=projectiles, weapons=weapons,
        )
        self.assertEqual(mission.stage, mission.STAGE_AMBUSH)
        self.assertEqual(len(mission.bandits), 4)

        for bandit in mission.bandits:
            bandit.take_damage(999)
        mission.update(
            1.0, atom=atom, car=car, in_car=False, wanted=wanted,
            projectiles=projectiles, weapons=weapons,
        )
        self.assertIs(mission.dialogue, night_delivery.AFTER_FIGHT_DIALOGUE)
        for _ in night_delivery.AFTER_FIGHT_DIALOGUE:
            mission._advance_dialogue()
        self.assertEqual(mission.stage, mission.STAGE_CHASE)

        car.pos.update(constants.NIGHT_DELIVERY_GARAGE_POS)
        mission.update(
            1.0, atom=atom, car=car, in_car=True, wanted=wanted,
            projectiles=projectiles, weapons=weapons,
        )
        self.assertEqual(wanted.level, 0)
        self.assertIs(mission.dialogue, night_delivery.COMPLETE_DIALOGUE)
        for _ in night_delivery.COMPLETE_DIALOGUE:
            mission._advance_dialogue()
        self.assertTrue(mission.done)
        self.assertEqual(mission.consume_reward(), 500)
        self.assertEqual(mission.consume_reward(), 0)
        self.assertEqual(mission.markers(), ())

    def test_house_texture_has_no_baked_copper(self):
        source = open("engine.py", encoding="utf-8").read()
        self.assertIn('load_image("ch_home/hm_non_cuper.png")', source)
        self.assertNotIn('load_image("ch_home/hm.png")', source)

    def test_uzi_display_scale_and_offset(self):
        self.assertEqual(engine.HOUSE_UZI_TABLE_SCALE, 2.5)
        self.assertEqual(engine.HOUSE_UZI_TABLE_OFFSET, (-20, -20))

    def test_save_normalization_keeps_night_delivery(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "savegame.json"
            state = {
                "money": 500,
                "player": {"x": 1, "y": 2, "angle": 0},
                "car": {"x": 3, "y": 4, "angle": 0},
                "game_state": "CITY",
                "night_delivery": {"done": True, "stage": 5},
            }
            path.write_text(json.dumps(state), encoding="utf-8")
            with patch.object(settings_manager, "GAME_SAVE_PATH", path):
                loaded = settings_manager.load_game_save()
        self.assertEqual(
            loaded["night_delivery"], {"done": True, "stage": 5}
        )


if __name__ == "__main__":
    unittest.main()
