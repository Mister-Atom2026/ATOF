import os
import unittest
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import main
import engine


EXPECTED_PLAY_LABELS = {
    "English": "Play",
    "Українська": "Грати",
    "Русский": "Играть",
    "Español": "Jugar",
    "Deutsch": "Spielen",
    "Français": "Jouer",
}


class PlayFlowTests(unittest.TestCase):
    def setUp(self):
        self.previous_language = main.APP_SETTINGS["lang_idx"]
        main.APP_SETTINGS["lang_idx"] = engine.SUPPORTED_LANGUAGES.index("English")
        for target, result in (("save_system.list_slots", []), ("save_system.load_latest", None)):
            patcher = patch(target, return_value=result)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        main.APP_SETTINGS["lang_idx"] = self.previous_language

    def test_saved_game_starts_the_open_world(self):
        with (
            patch.object(main.engine, "load_game_save", return_value={"money": 100}),
            patch.object(main, "launch_open_world", return_value=True) as launch,
        ):
            self.assertTrue(main.start_open_world())

        launch.assert_called_once_with(continue_game=True, save_data={"money": 100})

    def test_play_auto_loads_latest_save_without_opening_slot_picker(self):
        latest = {"money": 250, "saved_at": "2026-12-25T12:00:00"}
        with (
            patch("save_system.load_latest", return_value=latest) as load_latest,
            patch.object(main, "choose_saved_game") as picker,
            patch.object(main, "launch_open_world", return_value=True) as launch,
        ):
            self.assertTrue(main.start_open_world())

        load_latest.assert_called_once_with()
        picker.assert_not_called()
        launch.assert_called_once_with(continue_game=True, save_data=latest)

    def test_missing_save_starts_a_fresh_open_world(self):
        with (
            patch.object(main.engine, "load_game_save", return_value=None),
            patch.object(main, "launch_open_world", return_value=True) as launch,
        ):
            self.assertTrue(main.start_open_world())

        launch.assert_called_once_with(continue_game=False)

    def test_play_menu_option_opens_the_world_directly(self):
        with (
            patch.object(main, "start_open_world", return_value=True) as launch,
        ):
            self.assertTrue(main.activate_menu_option(0))

        launch.assert_called_once_with()

    def test_load_save_menu_option_opens_slot_picker(self):
        with patch.object(main, "choose_saved_game", return_value="BACK") as picker:
            self.assertEqual(main.activate_menu_option(5), "BACK")

        picker.assert_called_once_with()

    def test_play_button_is_short_in_all_six_languages(self):
        self.assertEqual(set(main.translations), set(EXPECTED_PLAY_LABELS))
        for language, label in EXPECTED_PLAY_LABELS.items():
            self.assertEqual(main.translations[language]["play"], label)
            self.assertLessEqual(len(main.translations[language]["play"]), 8)
            self.assertTrue(main.translations[language]["load_save"])

    def test_menu_labels_share_one_font_size_and_even_grid(self):
        for language in main.translations:
            text = main.translations[language]
            options = [text["play"], text["load_save"], text["settings"],
                       text["tutorial"], text["additional_content"], text["exit"]]
            rects = main.get_menu_rects(options)
            steps = [rects[i + 1].top - rects[i].top for i in range(len(rects) - 1)]
            self.assertEqual(len(set(steps)), 1, language)

            labels = main.render_main_menu_labels(options, rects[0].width)
            self.assertEqual(len({label.get_height() for label in labels}), 1, language)
            self.assertTrue(all(label.get_width() <= rects[0].width for label in labels))

    def test_engine_owns_the_open_world_entrypoint(self):
        self.assertTrue(callable(engine.run_open_world))


if __name__ == "__main__":
    unittest.main()
