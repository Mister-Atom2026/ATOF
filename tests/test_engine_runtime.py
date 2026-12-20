import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

pygame.init()
pygame.display.set_mode((1, 1))

import engine
import settings_manager


class EngineRuntimeTests(unittest.TestCase):
    def test_car_keeps_its_original_image_for_garage_vehicle_selection(self):
        car = engine.Car(0, 0)

        self.assertIsNot(car.image, car.original_image)
        self.assertEqual(car.image.get_size(), car.original_image.get_size())
        self.assertEqual(
            pygame.image.tobytes(car.image, "RGBA"),
            pygame.image.tobytes(car.original_image, "RGBA"),
        )

    def test_safe_spawns_match_first_entry_points(self):
        raw_house = engine.load_image("ch_home/hkm.png")
        house_collision = pygame.transform.scale(
            raw_house, (raw_house.get_width() * 3, raw_house.get_height() * 3)
        )
        house_spawn = engine._safe_house_spawn(house_collision, engine.HOUSE_ENTRY_SPOT)
        self.assertIsNotNone(house_spawn)
        self.assertEqual(tuple(house_spawn), engine.HOUSE_ENTRY_SPOT)

        city_collision = engine.load_image("world/vyshneve_collision.png")
        city_spawn = engine._safe_city_spawn(city_collision, engine.CITY_START_POSITION)
        self.assertIsNotNone(city_spawn)
        self.assertEqual(tuple(city_spawn), engine.CITY_START_POSITION)

    def test_garage_models_resolve_to_their_own_preview_textures(self):
        engine._GARAGE_VEHICLE_IMAGE_CACHE.clear()
        sport = engine._garage_vehicle_image("sport")
        civilian = engine._garage_vehicle_image("stolen-sedan")
        police = engine._garage_vehicle_image("stolen-police")

        self.assertEqual(
            [sport.get_size(), civilian.get_size(), police.get_size()],
            [(96, 48), (96, 39), (96, 39)],
        )
        self.assertEqual(len({id(sport), id(civilian), id(police)}), 3)
        self.assertEqual(
            engine._garage_vehicle_name({"vehicle_class": "stolen-sedan"}),
            "NTK-2107 Classic (Zhiguli)",
        )

    def test_garage_navigation_maps_arrows_and_wasd_to_actions(self):
        keyboard = SimpleNamespace(matches=lambda event, key: event.key == key)
        key_actions = {
            pygame.K_LEFT: "previous_vehicle",
            pygame.K_a: "previous_vehicle",
            pygame.K_RIGHT: "next_vehicle",
            pygame.K_d: "next_vehicle",
            pygame.K_UP: "engine_upgrade",
            pygame.K_w: "engine_upgrade",
            pygame.K_DOWN: "wheel_upgrade",
            pygame.K_s: "wheel_upgrade",
        }

        for key, action in key_actions.items():
            with self.subTest(key=key):
                event = SimpleNamespace(key=key)
                self.assertEqual(engine._garage_key_action(event, keyboard), action)

    def test_new_game_starts_with_only_a_full_mathew_37_magazine(self):
        weapons = engine.WeaponWheel.new_game()

        self.assertEqual(weapons.selected, "pistol")
        self.assertEqual(len(weapons.carried_firearms), 1)
        self.assertEqual(weapons.carried_firearms[0]["type"], "pistol")
        self.assertEqual(weapons.carried_firearms[0]["ammo"], 7)
        self.assertEqual(weapons.carried_firearms[0]["reserve"], 30)
        self.assertFalse(weapons.carried_knife)

    def test_weapon_catalog_includes_requested_names_and_reserve_limits(self):
        catalog = engine.WeaponWheel

        self.assertEqual(catalog.WEAPON_DISPLAY_NAMES["pistol"], "Mathew 37")
        self.assertEqual(catalog.WEAPON_DISPLAY_NAMES["shotgun"], "Svityaz 111")
        self.assertEqual(catalog.WEAPON_DISPLAY_NAMES["rifle"], "Goida G-10")
        self.assertEqual(catalog.WEAPON_DISPLAY_NAMES["machinegun"], "Borzik MK2")
        self.assertEqual(catalog.WEAPON_STATS["uzi"]["mag_size"], 30)
        self.assertEqual(catalog.WEAPON_STATS["uzi"]["reserve_max"], 180)
        self.assertEqual(catalog.WEAPON_STATS["machinegun"]["mag_size"], 100)
        self.assertEqual(catalog.WEAPON_STATS["machinegun"]["reserve_max"], 300)

    def test_uzi_pickup_collects_once_and_uses_home_storage_when_slots_are_full(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[
                {"type": "pistol", "ammo": 7, "reserve": 30},
                {"type": "shotgun", "ammo": 5, "reserve": 10},
            ],
            selected="pistol",
        )

        self.assertTrue(weapons.collect_uzi())
        self.assertEqual(weapons.home_storage[0]["type"], "uzi")
        self.assertEqual(weapons.home_storage[0]["ammo"], 30)
        self.assertEqual(weapons.home_storage[0]["reserve"], 60)
        self.assertIn("uzi", weapons.weapon_pickups)
        self.assertFalse(weapons.collect_uzi())

    def test_weapon_mods_are_independent_and_apply_to_the_owned_item(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[
                {"type": "pistol", "ammo": 7, "reserve": 30},
                {"type": "shotgun", "ammo": 5, "reserve": 10},
            ],
            selected="pistol",
        )

        self.assertTrue(weapons.install_mod("shotgun", "quick_extractor"))
        self.assertTrue(weapons.install_mod("shotgun", "silencer"))
        self.assertTrue(weapons.install_mod("shotgun", "reinforced_barrel"))
        self.assertFalse(weapons.install_mod("shotgun", "extended_magazine"))
        self.assertEqual(
            weapons.stats_for("shotgun")["noise_radius"],
            engine.WeaponWheel.WEAPON_STATS["shotgun"]["noise_radius"] * 0.4,
        )
        self.assertEqual(
            weapons.stats_for("shotgun")["damage"],
            engine.WeaponWheel.WEAPON_STATS["shotgun"]["damage"] * 1.2,
        )
        self.assertEqual(
            weapons.stats_for("shotgun")["reload_time"],
            engine.WeaponWheel.WEAPON_STATS["shotgun"]["reload_time"] * 0.72,
        )

    def test_collimator_reduces_randomized_weapon_spread(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[
                {
                    "type": "uzi",
                    "ammo": 30,
                    "reserve": 60,
                    "mods": ["collimator"],
                }
            ],
            selected="uzi",
        )

        with (
            patch("engine.time.perf_counter", return_value=10.0),
            patch("engine.random.uniform", return_value=0.0) as spread,
        ):
            weapons.fire((0, 0), (100, 0))

        spread.assert_called_once_with(-1.2, 1.2)

    def test_reload_end_time_matches_reload_sound_duration(self):
        weapons = engine.WeaponWheel(ammo=1, selected="pistol")
        reload_sound = Mock()
        reload_sound.get_length.return_value = 2.375

        with patch("engine.time.perf_counter", return_value=10.0):
            transferred = weapons.reload(
                SimpleNamespace(weapon_sounds={"pistol_reload": reload_sound})
            )

        self.assertEqual(transferred, 6)
        self.assertEqual(weapons.reload_end_time, 12.375)
        reload_sound.play.assert_called_once_with()

    def test_load_game_audio_uses_requested_reload_files(self):
        expected_files = {
            "pistol_reload": "uzi_reload.wav",
            "uzi_reload": "squarebun-m4a1-reload-sound-316890.mp3",
            "shotgun_reload": "freesound_community-shot-reload-sfx-36524.mp3",
            "rifle_reload": "freesound_community-gunreload_9-92134.mp3",
            "machinegun_reload": "borzik_mk2_reload.wav",
            "shotgun_quick_reload": "svityaz111_quick_reload.wav",
        }
        def fake_sound(path):
            sound = Mock()
            sound.filename = Path(path).name
            return sound

        with (
            patch("engine.pygame.mixer.Sound", side_effect=fake_sound),
            patch("engine.pygame.mixer.Channel", return_value=Mock()),
        ):
            audio = engine.load_game_audio()

        self.assertEqual(
            {
                key: sound.filename
                for key, sound in audio.weapon_sounds.items()
                if key.endswith("reload")
            },
            expected_files,
        )

    def test_reload_audio_binding_uses_each_weapon_sound_length(self):
        sound_files = {
            "pistol_reload": "uzi_reload.wav",
            "uzi_reload": "squarebun-m4a1-reload-sound-316890.mp3",
            "shotgun_reload": "freesound_community-shot-reload-sfx-36524.mp3",
            "rifle_reload": "freesound_community-gunreload_9-92134.mp3",
            "machinegun_reload": "borzik_mk2_reload.wav",
            "shotgun_quick_reload": "svityaz111_quick_reload.wav",
        }
        sounds = {
            key: pygame.mixer.Sound(str(Path(engine._ASSET_ROOT) / "sounds" / name))
            for key, name in sound_files.items()
        }
        original_times = {
            weapon: engine.WeaponWheel.WEAPON_STATS[weapon]["reload_time"]
            for weapon in engine.WeaponWheel.FIREARM_TYPES
        }
        self.addCleanup(
            lambda: [
                engine.WeaponWheel.WEAPON_STATS[weapon].update(reload_time=duration)
                for weapon, duration in original_times.items()
            ]
        )

        weapons = engine.WeaponWheel.new_game()
        weapons.bind_reload_audio(SimpleNamespace(weapon_sounds=sounds))

        key_by_weapon = {
            "pistol": "pistol_reload",
            "uzi": "uzi_reload",
            "shotgun": "shotgun_reload",
            "rifle": "rifle_reload",
            "machinegun": "machinegun_reload",
        }
        for weapon, sound_key in key_by_weapon.items():
            self.assertEqual(
                engine.WeaponWheel.WEAPON_STATS[weapon]["reload_time"],
                sounds[sound_key].get_length(),
            )
        self.assertEqual(
            weapons.quick_shotgun_reload_time,
            sounds["shotgun_quick_reload"].get_length(),
        )

    def test_reload_audio_binding_uses_constant_fallback_without_mixer_length(self):
        expected = engine._constants.WEAPON_RELOAD_TIME_FALLBACKS["pistol"]
        original_time = engine.WeaponWheel.WEAPON_STATS["pistol"]["reload_time"]
        self.addCleanup(
            lambda: engine.WeaponWheel.WEAPON_STATS["pistol"].update(
                reload_time=original_time
            )
        )
        broken_sound = Mock()
        broken_sound.get_length.side_effect = pygame.error("mixer unavailable")
        weapons = engine.WeaponWheel.new_game()

        weapons.bind_reload_audio(
            SimpleNamespace(weapon_sounds={"pistol_reload": broken_sound})
        )

        self.assertEqual(
            engine.WeaponWheel.WEAPON_STATS["pistol"]["reload_time"], expected
        )

    def test_camera_follow_and_coordinate_conversion(self):
        camera = engine.Camera2D((100, 80), (500, 400))

        self.assertEqual(camera.follow((250, 200)), (-200, -160))
        self.assertEqual(camera.world_to_screen((250, 200)), pygame.Vector2(50, 40))
        self.assertEqual(camera.screen_to_world((50, 40)), pygame.Vector2(250, 200))

    def test_camera_clamps_to_world_edges(self):
        camera = engine.Camera2D((100, 80), (500, 400))

        self.assertEqual(camera.follow((0, 0)), (0, 0))
        self.assertEqual(camera.follow((500, 400)), (-400, -320))

    def test_scene_transition_runs_exit_before_enter(self):
        calls = []
        scenes = engine.SceneManager("HOUSE")
        scenes.register("HOUSE", on_exit=lambda next_scene, _: calls.append(("exit", next_scene)))
        scenes.register("CITY", on_enter=lambda previous, _: calls.append(("enter", previous)))

        self.assertTrue(scenes.transition("CITY"))
        self.assertFalse(scenes.transition("CITY"))
        self.assertEqual(scenes.current, "CITY")
        self.assertEqual(scenes.previous, "HOUSE")
        self.assertEqual(calls, [("exit", "CITY"), ("enter", "HOUSE")])

    def test_scene_transition_rejects_unregistered_scene(self):
        scenes = engine.SceneManager("HOUSE")

        with self.assertRaises(KeyError):
            scenes.transition("CITY")
        self.assertEqual(scenes.current, "HOUSE")

    def test_scene_transition_switches_only_on_a_black_frame(self):
        transition = engine.SceneTransition(duration=0.8)
        current_scene = "CITY"

        self.assertTrue(transition.begin("HOUSE", 10.0))
        self.assertEqual(transition.overlay_alpha(10.0), 0)
        self.assertIsNone(transition.advance(10.2))
        self.assertEqual(current_scene, "CITY")
        self.assertGreater(transition.overlay_alpha(10.2), 0)

        destination = transition.advance(10.42)
        self.assertEqual(destination, "HOUSE")
        current_scene = destination
        self.assertEqual(transition.overlay_alpha(10.42), 255)

        transition.advance(10.44)
        self.assertEqual(transition.overlay_alpha(10.44), 255)
        self.assertGreater(transition.overlay_alpha(10.64), 0)
        self.assertLess(transition.overlay_alpha(10.64), 255)
        self.assertTrue(transition.finish_if_complete(10.84))
        self.assertFalse(transition.active)
        self.assertEqual(current_scene, "HOUSE")

    def test_player_shot_plays_gunshot_sound(self):
        sound = Mock()
        audio = SimpleNamespace(weapon_sounds={"shot": sound})
        weapons = engine.WeaponWheel(ammo=1, selected="pistol")

        with patch("engine.time.perf_counter", return_value=10.0):
            projectiles = weapons.fire((0, 0), (100, 0), audio)

        self.assertEqual(len(projectiles), 1)
        sound.play.assert_called_once_with()

    def test_silenced_shot_has_reduced_hearing_radius(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[
                {
                    "type": "pistol",
                    "ammo": 7,
                    "reserve": 30,
                    "mods": ["silencer"],
                }
            ],
            selected="pistol",
        )
        audio = SimpleNamespace(weapon_sounds={"shot": Mock()})

        weapons.fire((0, 0), (100, 0), audio)

        noise = weapons.consume_shot_noise()
        self.assertIsNotNone(noise)
        self.assertEqual(noise[1], 700.0 * 0.4)

    def test_audible_weapon_noise_alerts_nearby_witnesses(self):
        wanted = engine.WantedLevel()
        witness = SimpleNamespace(is_alive=True, pos=pygame.Vector2(80, 0))

        engine.update_combat_system(
            1,
            [],
            [],
            [],
            [],
            SimpleNamespace(pos=pygame.Vector2(0, 0)),
            SimpleNamespace(pos=pygame.Vector2(0, 0)),
            False,
            None,
            wanted,
            engine.HonorAndRespect(),
            shot_noise=(pygame.Vector2(0, 0), 100),
            witnesses=[witness],
        )

        self.assertEqual(wanted.level, 3)

    def test_police_shot_plays_gunshot_sound(self):
        sound = Mock()
        police = SimpleNamespace(
            is_police=True,
            is_alive=True,
            pos=pygame.Vector2(100, 100),
            fire_cooldown=0,
        )
        atom = SimpleNamespace(
            pos=pygame.Vector2(0, 0),
            take_damage=Mock(),
        )
        car = SimpleNamespace(
            pos=pygame.Vector2(0, 0),
            health=100,
            is_broken=False,
        )
        collision_mask = pygame.Surface((200, 200))
        collision_mask.fill((255, 255, 255))

        engine.update_combat_system(
            1,
            [],
            [],
            [police],
            [],
            atom,
            car,
            False,
            collision_mask,
            engine.WantedLevel(level=1),
            engine.HonorAndRespect(),
            shot_sound=sound,
        )

        sound.play.assert_called_once_with()

    def test_ammo_and_wanted_hud_are_lowered_by_twenty_pixels(self):
        screen = SimpleNamespace(blit=Mock())
        font = pygame.font.Font(None, 24)

        with patch("engine._cached_ui_font", return_value=font):
            engine.draw_player_status(screen, None, 7, 48, 0, {})

        self.assertEqual(
            [call.args[1] for call in screen.blit.call_args_list],
            [(20, 252), (20, 279)] + [(20 + font.size("Wanted: ")[0] + 21 * i, 280) for i in range(5)],
        )

    def test_renderer_executes_callbacks_by_layer(self):
        calls = []
        renderer = engine.LayeredRenderer()
        renderer.submit(engine.RenderLayer.UI, lambda: calls.append("ui"))
        renderer.submit(engine.RenderLayer.BACKGROUND, lambda: calls.append("background"))
        renderer.submit(engine.RenderLayer.WORLD, lambda: calls.append("world"))

        renderer.render()

        self.assertEqual(calls, ["background", "world", "ui"])

    def test_frame_clock_bounds_elapsed_step(self):
        clock = pygame.time.Clock()
        frame_clock = engine.FrameClock()
        with patch("engine.time.perf_counter", side_effect=(10.0, 10.0001, 11.0)):
            frame_clock.reset()
            self.assertEqual(frame_clock.tick(clock, 0), 0.05)
            self.assertEqual(frame_clock.tick(clock, 0), 3.0)

    def test_player_health_is_clamped_at_zero(self):
        player = engine.Player(10, 20)

        player.take_damage(35)
        self.assertEqual(player.health, 65)
        player.take_damage(100)
        self.assertEqual(player.health, 0)

    def test_wanted_level_cools_off_and_can_be_cleared(self):
        wanted = engine.WantedLevel()

        wanted.raise_level(2)
        self.assertEqual(wanted.level, 2)
        timer = wanted.escape_timer
        wanted.update(120, nearby_police=True)
        self.assertEqual(wanted.escape_timer, timer)
        wanted.update(timer)
        self.assertEqual(wanted.level, 1)
        wanted.clear()
        self.assertEqual(wanted.level, 0)

    def test_weapon_wheel_selects_shotgun_with_middle_mouse_and_releases(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[
                {"type": "pistol", "ammo": 7, "reserve": 30},
                {"type": "shotgun", "ammo": 5, "reserve": 10},
            ],
            selected="pistol",
        )
        screen_size = (800, 600)

        weapons.process_event(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=2, pos=(400, 200)),
            screen_size,
        )
        self.assertTrue(weapons.wheel_open)
        self.assertEqual(weapons.selected, "pistol")

        # second slot (shotgun) is at 90 degrees from top in 4-slot wheel
        weapons.process_event(
            pygame.event.Event(
                pygame.MOUSEMOTION,
                pos=(500, 300),
                rel=(100, 100),
                buttons=(False, False, True),
            ),
            screen_size,
        )
        self.assertEqual(weapons.selected, "shotgun")

        weapons.process_event(
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=2, pos=(500, 300)),
            screen_size,
        )
        self.assertFalse(weapons.wheel_open)

    def test_switching_weapon_immediately_shows_its_ammo_and_keeps_each_magazine(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[
                {"type": "pistol", "ammo": 4, "reserve": 12},
                {"type": "shotgun", "ammo": 5, "reserve": 25},
            ],
            selected="pistol",
        )
        screen_size = (800, 600)

        weapons.process_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=2, pos=(400, 200)), screen_size)
        self.assertEqual(weapons.selected, "pistol")
        weapons.process_event(pygame.event.Event(pygame.MOUSEMOTION, pos=(500, 300), rel=(100, 100), buttons=(False, False, True)), screen_size)
        self.assertEqual(weapons.selected, "shotgun")
        self.assertEqual((weapons.ammo, weapons.reserve_ammo), (5, 25))

        with patch("engine.time.perf_counter", return_value=2.1):
            weapons.fire((0, 0), (100, 0))
        self.assertEqual(weapons.ammo, 4)

        weapons.process_event(pygame.event.Event(pygame.MOUSEMOTION, pos=(400, 200), rel=(-100, -100), buttons=(False, False, True)), screen_size)
        self.assertEqual(weapons.selected, "pistol")
        self.assertEqual((weapons.ammo, weapons.reserve_ammo), (4, 12))

        weapons.process_event(pygame.event.Event(pygame.MOUSEMOTION, pos=(500, 300), rel=(100, 100), buttons=(False, False, True)), screen_size)
        self.assertEqual((weapons.ammo, weapons.reserve_ammo), (4, 25))

    def test_held_fire_repeats_at_weapon_rate_until_button_release(self):
        weapons = engine.WeaponWheel(ammo=3, selected="pistol")
        weapons.process_event(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(500, 300)),
            (800, 600),
        )
        self.assertTrue(weapons.fire_button_held)

        with patch("engine.time.perf_counter", side_effect=(1.1, 1.5, 2.2)):
            first = weapons.fire_if_held((0, 0), (100, 0))
            too_soon = weapons.fire_if_held((0, 0), (100, 0))
            repeated = weapons.fire_if_held((0, 0), (100, 0))

        self.assertEqual(len(first), 1)
        self.assertEqual(too_soon, [])
        self.assertEqual(len(repeated), 1)
        self.assertEqual(weapons.ammo, 1)

        weapons.process_event(
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(500, 300)),
            (800, 600),
        )
        self.assertFalse(weapons.fire_button_held)
        with patch("engine.time.perf_counter", return_value=10.0):
            self.assertEqual(weapons.fire_if_held((0, 0), (100, 0)), [])

    def test_game_state_survives_a_save_round_trip(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[
                {"type": "pistol", "ammo": 4, "reserve": 12},
                {"type": "shotgun", "ammo": 2, "reserve": 9},
            ],
            selected="pistol",
        )
        player = SimpleNamespace(pos=pygame.Vector2(1, 2), angle=3, health=100)
        house_player = SimpleNamespace(pos=pygame.Vector2(4, 5), angle=6)
        car = SimpleNamespace(
            pos=pygame.Vector2(7, 8),
            angle=9,
            speed=0,
            health=200,
            is_broken=False,
            vehicle_class="stolen-sedan",
            engine_upgrade=2,
            wheel_upgrade=3,
        )
        garage_cars = [{
            "name": "Special Tornado",
            "vehicle_class": "sport",
            "engine_upgrade": 1,
            "wheel_upgrade": 2,
            "health": 180,
            "is_broken": False,
        }]

        state = engine.build_game_state_data(
            "CITY",
            player,
            house_player,
            car,
            weapons,
            engine.WantedLevel(),
            engine.HonorAndRespect(),
            100,
            0,
            0,
            480,
            set(),
            0,
            0,
            None,
            garage_cars,
        )
        with tempfile.TemporaryDirectory() as directory:
            save_path = Path(directory) / "savegame.json"
            with patch.object(settings_manager, "GAME_SAVE_PATH", save_path):
                settings_manager.save_game_save(state)
                saved = settings_manager.load_game_save()

        restored = engine.WeaponWheel(
            saved["ammo"],
            saved["reserve_ammo"],
            saved["weapon"],
            saved.get("ammo_by_weapon"),
            saved.get("reserve_ammo_by_weapon"),
            carried_firearms=saved.get("carried_firearms"),
            carried_knife=saved.get("carried_knife", False),
            home_storage=saved.get("home_storage", []),
            car_storage=saved.get("car_storage", {}),
            carrying_out=saved.get("carrying_out", []),
        )
        restored.selected = "shotgun"
        restored._sync_selected_counts()
        self.assertEqual((restored.ammo, restored.reserve_ammo), (2, 9))
        self.assertEqual(saved["car"]["vehicle_class"], "stolen-sedan")
        self.assertEqual(saved["car"]["engine_upgrade"], 2)
        self.assertEqual(saved["car"]["wheel_upgrade"], 3)
        self.assertEqual(saved["garage_cars"], garage_cars)

    def test_weapon_wheel_fires_pistol_and_spread_shotgun(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[
                {"type": "pistol", "ammo": 2, "reserve": 5},
                {"type": "shotgun", "ammo": 5, "reserve": 25},
            ],
            selected="pistol",
        )

        with patch("engine.time.perf_counter", side_effect=(1.1, 3.2, 4.0, 10.1)):
            pistol_shots = weapons.fire((0, 0), (100, 0))
            self.assertEqual(len(pistol_shots), 1)
            self.assertEqual(weapons.ammo, 1)

            weapons.selected = "shotgun"
            weapons._sync_selected_counts()
            self.assertEqual(weapons.ammo, 5)
            shotgun_pellets = weapons.fire((0, 0), (100, 0))
            self.assertEqual(len(shotgun_pellets), 8)
            self.assertEqual(weapons.ammo, 4)
            self.assertEqual(weapons.reload(), 1)
            self.assertEqual(weapons.ammo, 4)
            self.assertTrue(weapons.update_reload())

        self.assertEqual(weapons.ammo, 5)
        self.assertEqual(weapons.reserve_ammo, 24)
        weapons.selected = "pistol"
        weapons._sync_selected_counts()
        self.assertEqual((weapons.ammo, weapons.reserve_ammo), (1, 5))

    def test_projectiles_start_at_the_top_of_the_selected_weapon(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[
                {"type": "pistol", "ammo": 7, "reserve": 30},
                {"type": "shotgun", "ammo": 5, "reserve": 25},
            ],
            selected="pistol",
        )
        # allow switching to rifle for geometry check
        weapons.carried_firearms.append({"type": "rifle", "ammo": 50, "reserve": 150})
        weapons.weapon_textures["pistol"] = pygame.Surface((6, 12), pygame.SRCALPHA)
        pygame.draw.rect(
            weapons.weapon_textures["pistol"], (255, 255, 255, 255), (2, 1, 2, 10)
        )
        weapons.weapon_textures["shotgun"] = pygame.Surface((2, 22), pygame.SRCALPHA)
        weapons.weapon_textures["shotgun"].fill((255, 255, 255, 255))

        with patch("engine.time.perf_counter", side_effect=(1.1, 3.2, 4.0)):
            pistol_projectile = weapons.fire((100, 100), (200, 100))[0]
            weapons.selected = "shotgun"
            weapons._sync_selected_counts()
            shotgun_projectile = weapons.fire((100, 100), (200, 100))[0]
            weapons.selected = "rifle"
            weapons._sync_selected_counts()
            rifle_projectile = weapons.fire((100, 100), (200, 100))[0]

        self.assertEqual(pistol_projectile.position, pygame.Vector2(112, 103))
        self.assertEqual(shotgun_projectile.position, pygame.Vector2(128, 103))
        self.assertEqual(rifle_projectile.position, pygame.Vector2(135, 100))

    def test_unarmed_selection_does_not_consume_ammo(self):
        weapons = engine.WeaponWheel(
            carried_firearms=[{"type": "pistol", "ammo": 3, "reserve": 5}],
            selected="none",
        )

        self.assertEqual(weapons.fire((0, 0), (100, 0)), [])
        self.assertEqual(weapons.ammo, 0)
        self.assertEqual(weapons.ammo_by_weapon["pistol"], 3)

    def test_honor_and_respect_are_bounded(self):
        reputation = engine.HonorAndRespect(95, -95)

        reputation.change(honor=20, respect=-20)

        self.assertEqual(reputation.honor, 100)
        self.assertEqual(reputation.respect, -100)

    def test_projectile_stops_at_collision_mask_walls(self):
        mask = pygame.Surface((40, 20))
        mask.fill((255, 255, 255))
        mask.set_at((20, 10), (0, 0, 0))

        self.assertTrue(engine.projectile_hits_wall((10, 10), (30, 10), mask))
        self.assertFalse(engine.projectile_hits_wall((10, 5), (30, 5), mask))

    def test_legacy_modules_reexport_engine_types(self):
        from house import HousePlayer
        from navigator import GPS

        self.assertIs(HousePlayer, engine.HousePlayer)
        self.assertIs(GPS, engine.GPS)

    def test_selection_menu_returns_selected_option(self):
        screen = pygame.display.set_mode((800, 600))
        event = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)

        with patch("pygame.event.get", return_value=[event]):
            result, returned_screen = engine.selection_menu(
                screen,
                "Play",
                ["Start Open World", "Settings"],
                pygame.font.SysFont(None, 32),
                pygame.font.SysFont(None, 24),
                "Back",
                {},
            )

        self.assertEqual(result, 0)
        self.assertIs(returned_screen, screen)

    def test_game_save_ignores_legacy_chapter_identifier(self):
        with tempfile.TemporaryDirectory() as directory:
            save_path = Path(directory) / "savegame.json"
            with patch.object(settings_manager, "GAME_SAVE_PATH", save_path):
                settings_manager.save_game_save({
                    "chapter_id": "chapter-2",
                    "game_state": "CITY",
                    "player": {"x": 1, "y": 2},
                    "car": {"x": 3, "y": 4},
                })
                self.assertNotIn("chapter_id", settings_manager.load_game_save())

                save_path.write_text(
                    '{"game_state":"CITY","player":{"x":1,"y":2},"car":{"x":3,"y":4}}',
                    encoding="utf-8",
                )
                self.assertNotIn("chapter_id", settings_manager.load_game_save())

    def test_save_normalization_includes_health_ammo_and_honor(self):
        with tempfile.TemporaryDirectory() as directory:
            save_path = Path(directory) / "savegame.json"
            with patch.object(settings_manager, "GAME_SAVE_PATH", save_path):
                save_path.write_text(
                    '{"player":{"x":1,"y":2},"car":{"x":3,"y":4},'
                    '"hero_health":130,"hunger":130,"survival_minute_progress":61,'
                    '"ammo":20,"reserve_ammo":50,'
                    '"ammo_by_weapon":{"pistol":12,"shotgun":-2,"rifle":52,"unknown":9},'
                    '"reserve_ammo_by_weapon":{"smg":100,"unknown":8},'
                    '"honor":-120,"respect":120,"wanted_level":7}',
                    encoding="utf-8",
                )
                saved = settings_manager.load_game_save()

        self.assertEqual(saved["hero_health"], 100)
        self.assertEqual(saved["hunger"], 100)
        self.assertEqual(saved["survival_minute_progress"], 59.999)
        self.assertEqual(saved["ammo"], 20)
        self.assertEqual(saved["reserve_ammo"], 50)
        self.assertEqual(saved["ammo_by_weapon"], {"pistol": 7, "shotgun": 0, "rifle": 50})
        self.assertEqual(saved["reserve_ammo_by_weapon"], {})
        self.assertEqual(saved["honor"], -100)
        self.assertEqual(saved["respect"], 100)
        self.assertEqual(saved["wanted_level"], 5)

    def test_statistics_persist_honor_and_respect(self):
        with tempfile.TemporaryDirectory() as directory:
            statistics_path = Path(directory) / "statistics.json"
            with patch.object(settings_manager, "STATISTICS_PATH", statistics_path):
                settings_manager.save_statistics({"honor": -30, "respect": 45})
                statistics = settings_manager.load_statistics()

        self.assertEqual(statistics["honor"], -30)
        self.assertEqual(statistics["respect"], 45)


if __name__ == "__main__":
    unittest.main()
