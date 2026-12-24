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
    # Match HostileOfficer weapon stats (base pistol)
    WEAPON_MAG_SIZE = 7
    WEAPON_RELOAD_TIME = 1.55
    WEAPON_DAMAGE = 34.0
    WEAPON_FIRE_DELAY = 1.0
    WEAPON_PROJECTILE_SPEED = 26.0
    WEAPON_RANGE = 900.0
    GUARD_TO_COMBAT_PLAYER_DIST = 420.0
    GUARD_TO_COMBAT_SOUND_DIST = 550.0
    
    def __init__(self, position):
        self.pos = pygame.Vector2(position)
        self.is_alive = True
        self.fire_cooldown = 0.0
        self.damage_taken = 0.0
        self.health = 100.0
        self.magazine_size = self.WEAPON_MAG_SIZE
        self.ammo = self.WEAPON_MAG_SIZE
        self.is_reloading = False
        self.reload_timer = 0.0
        self.weapon_texture = None

    def take_damage(self, amount, *, impact_vector=None):
        self.health -= amount
        self.damage_taken += amount
        if self.health <= 0:
            self.is_alive = False

    def draw(self, screen, offset_x, offset_y):
        pass
    
    def activate_combat(self):
        pass


def _make_mission(**kwargs):
    font = pygame.font.Font(None, 20)
    defaults = dict(
        copper_sprite=pygame.Surface((16, 16), pygame.SRCALPHA),
        bandit_factory=lambda pos: _FakeBandit(pos),
        create_projectile=lambda *a, **k: SimpleNamespace(
            owner=k.get("owner", a[2] if len(a) > 2 else "police"),
            position=a[0],
            damage=k.get("damage", 10),
        ),
        game_font=font,
        small_font=font,
        title_font=font,
        navigator=engine.WorldNavigator(),
        companion=engine.CompanionAI(constants.NIGHT_DELIVERY_COPPER_POS),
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
        self.assertEqual(len(night_delivery.ENTER_DIALOGUE), 11)
        self.assertEqual(len(night_delivery.AFTER_FIGHT_DIALOGUE), 9)
        self.assertEqual(len(night_delivery.COMPLETE_DIALOGUE), 10)
        self.assertEqual(night_delivery.ENTER_DIALOGUE[0][:2], ("atom", "ironic"))
        self.assertEqual(night_delivery.AFTER_FIGHT_DIALOGUE[0][:2], ("atom", "serious"))
        self.assertEqual(night_delivery.COMPLETE_DIALOGUE[-1][:2], ("cesium", "cheerful"))
        reference = night_delivery._SCRIPTS["Українська"]
        for scripts in night_delivery._SCRIPTS.values():
            for kind, lines in scripts.items():
                self.assertEqual([line[:2] for line in lines],
                                 [line[:2] for line in reference[kind]])
                self.assertTrue(all(text and emotion in night_delivery.EMOTION_INDEX
                                    for _, emotion, text in lines))

    def test_portraits_resolve_to_128x128_files(self):
        for character in ("atom", "copper", "cesium", "platinum"):
            for emotion in ("neutral", "smiling", "serious", "laughing", "ironic", "sad"):
                path = night_delivery.portrait_path(character, emotion)
                self.assertTrue(os.path.exists(path), path)
                self.assertEqual(pygame.image.load(path).get_size(), (128, 128))

    def test_portraits_are_trimmed_and_forced_to_128(self):
        mission = _make_mission()
        for character in ("atom", "copper", "cesium", "platinum"):
            portrait = mission._portrait(character, "neutral")
            self.assertEqual(portrait.get_size(), (128, 128))

    def test_uzi_marker_switches_between_street_and_house(self):
        mission = _make_mission()
        mission.stage = mission.STAGE_PICKUP_UZI
        street = list(mission.markers("CITY"))
        self.assertEqual(len(street), 1)
        self.assertEqual(
            street[0].position, tuple(constants.HOUSE_CITY_ENTRY_POS)
        )
        house = list(mission.markers("HOUSE"))
        self.assertEqual(len(house), 1)
        self.assertEqual(
            house[0].position, tuple(constants.HOUSE_UZI_POS)
        )
        mission.stage = mission.STAGE_DRIVE
        self.assertEqual(list(mission.markers("HOUSE")), [])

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

        car = SimpleNamespace(pos=pygame.Vector2(constants.NIGHT_DELIVERY_ROADSIDE_POS), angle=0)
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
        self.assertIsNone(mission.dialogue)
        self.assertTrue(mission._copper_waiting_for_player)
        self.assertIn(
            "mission.night_delivery.copper.cover",
            [marker.id for marker in mission.markers()],
        )
        atom.pos.update(mission.copper_pos)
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

    def test_mission_reuses_engine_navigation_and_companion(self):
        navigator = engine.WorldNavigator()
        companion = engine.CompanionAI((100, 200))
        mission = _make_mission(navigator=navigator, companion=companion)

        self.assertIs(mission.navigator, navigator)
        self.assertIs(mission.companion, companion)
        self.assertEqual(tuple(mission.copper_pos), (100, 200))
        mission.copper_pos = (110, 210)
        self.assertEqual(tuple(companion.pos), (110, 210))
        self.assertFalse(mission.copper_in_car)

    def test_ambush_starts_within_250_pixels_of_entrance(self):
        mission = _make_mission(stage=night_delivery.NightDeliveryMission.STAGE_DRIVE)
        mission._update_copper_ai = lambda *args: None
        entrance = pygame.Vector2(constants.GUNSHOP_POS)
        atom = SimpleNamespace(pos=entrance + pygame.Vector2(251, 0))
        car = SimpleNamespace(pos=pygame.Vector2(0, 0))
        args = dict(atom=atom, car=car, in_car=False, wanted=None,
                    projectiles=[], weapons=None)
        mission.update(0.1, **args)
        self.assertEqual(mission.stage, mission.STAGE_DRIVE)
        self.assertFalse(mission.bandits)
        atom.pos = entrance + pygame.Vector2(250, 0)
        mission.update(0.1, **args)
        self.assertEqual(mission.stage, mission.STAGE_AMBUSH)
        self.assertEqual(len(mission.bandits), 4)
        self.assertIsNone(mission.dialogue)

    def test_blocked_spawn_retries_without_finishing_ambush(self):
        mission = _make_mission(stage=night_delivery.NightDeliveryMission.STAGE_AMBUSH)
        mission._update_copper_ai = lambda *args: None
        mission._pick_bandit_spawn = lambda *args: None
        atom = SimpleNamespace(pos=pygame.Vector2(constants.GUNSHOP_POS))
        mission.update(0.1, atom=atom, car=None, in_car=False, wanted=None,
                       projectiles=[], weapons=None)
        self.assertFalse(mission._bandits_prepared)
        self.assertIsNone(mission.dialogue)

    def test_bandit_spawns_inside_radius_and_separated(self):
        mission = _make_mission()
        # Keep the test on a small synthetic map instead of the world mask.
        mission.bandit_spawn_center = pygame.Vector2(200, 200)
        mission.bandit_spawn_radius = 100.0
        mission.bandit_spawn_count = 4
        mission.bandit_min_separation = 34.0
        mask = pygame.Surface((400, 400))
        mask.fill((255, 255, 255))

        mission._prepare_bandits(mask)

        self.assertEqual(len(mission.bandits), 4)
        for bandit in mission.bandits:
            distance = bandit.pos.distance_to(mission.bandit_spawn_center)
            self.assertLessEqual(distance, mission.bandit_spawn_radius + 0.01)
            self.assertTrue(mission._can_stand(bandit.pos, mask, 10))
        for i, first in enumerate(mission.bandits):
            for second in mission.bandits[i + 1:]:
                self.assertGreaterEqual(
                    first.pos.distance_to(second.pos),
                    mission.bandit_min_separation - 0.01,
                )

    def test_bandit_spawn_rejects_wall_and_occupancy(self):
        mission = _make_mission()
        mission.bandit_spawn_center = pygame.Vector2(200, 200)
        mission.bandit_spawn_radius = 100.0
        mission.bandit_spawn_count = 4
        mission.bandit_min_separation = 34.0
        mask = pygame.Surface((400, 400))
        mask.fill((255, 255, 255))
        # A wall stripe through the middle of the spawn disk.
        pygame.draw.rect(mask, (255, 0, 0), pygame.Rect(180, 0, 40, 400))

        mission._prepare_bandits(mask)

        self.assertEqual(len(mission.bandits), 4)
        for bandit in mission.bandits:
            self.assertTrue(mission._can_stand(bandit.pos, mask, 10))
            self.assertTrue(
                bandit.pos.x <= 170.0 or bandit.pos.x >= 230.0,
                f"spawn {bandit.pos} too close to the wall",
            )

    def test_smart_step_routes_around_wall(self):
        mission = _make_mission()
        mask = pygame.Surface((600, 400))
        mask.fill((255, 255, 255))
        # Vertical wall with a gap at the bottom; the direct route is blocked.
        pygame.draw.rect(mask, (255, 0, 0), pygame.Rect(280, 0, 40, 280))

        start = pygame.Vector2(200, 200)
        goal = pygame.Vector2(400, 200)
        self.assertFalse(mission._line_clear(start, goal, mask))
        path = mission._plan_path(start, goal, mask)
        self.assertGreater(len(path), 1)
        for point in path:
            self.assertTrue(mission._can_stand(point, mask, 10), point)
        # The route must dip below the wall instead of crossing it.
        self.assertGreater(max(point.y for point in path), 280.0)

        position = pygame.Vector2(start)
        state = {"path": [], "goal": None, "timer": 0.0}
        for _ in range(900):
            position = mission._smart_step(
                position, goal, 120.0, 1 / 60, mask, state
            )
            if position.distance_to(goal) <= 24.0:
                break
        self.assertLessEqual(position.distance_to(goal), 24.0)
        self.assertTrue(mission._can_stand(position, mask))

    def test_house_texture_uses_baked_copper_when_copper_is_home(self):
        source = open("engine.py", encoding="utf-8").read()
        self.assertIn('load_image("ch_home/hm.png")', source)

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
            loaded["night_delivery"], {"done": True, "stage": 5, "copper_in_house": False}
        )


if __name__ == "__main__":
    unittest.main()
