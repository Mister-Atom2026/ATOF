from pathlib import Path
from unittest.mock import patch

import main


REPO_ROOT = Path(__file__).resolve().parent.parent


def test_menu_music_asset_exists_and_is_bundled_in_spec():
    music_path = main.get_menu_music_path()
    assert music_path == REPO_ROOT / "music" / "main_menu_theme.mp3"
    assert music_path.is_file()
    assert music_path.stat().st_size > 0

    spec_text = (REPO_ROOT / "ATOF.spec").read_text(encoding="utf-8")
    assert '"music"' in spec_text


def test_load_and_play_menu_music_loops_and_applies_volume():
    call_order = []

    def fake_load(path):
        call_order.append(("load", path))

    def fake_configure(settings):
        call_order.append(("volume", settings.get("music_volume")))

    def fake_play(loops):
        call_order.append(("play", loops))

    with (
        patch.object(main.pygame.mixer.music, "load", side_effect=fake_load),
        patch.object(main.engine, "configure_audio", side_effect=fake_configure),
        patch.object(main.pygame.mixer.music, "play", side_effect=fake_play),
    ):
        assert main.load_and_play_menu_music() is True

    assert call_order == [
        ("load", str(REPO_ROOT / "music" / "main_menu_theme.mp3")),
        ("volume", main.APP_SETTINGS.get("music_volume")),
        ("play", -1),
    ]


def test_fade_out_menu_music_uses_fadeout_when_playing():
    with (
        patch.object(main.pygame.mixer, "get_init", return_value=(44100, -16, 2)),
        patch.object(main.pygame.mixer.music, "get_busy", return_value=True),
        patch.object(main.pygame.mixer.music, "fadeout") as fadeout,
        patch.object(main.pygame.mixer.music, "stop") as stop,
    ):
        main.fade_out_menu_music()

    fadeout.assert_called_once_with(main.MENU_MUSIC_FADEOUT_MS)
    stop.assert_not_called()


def test_launch_open_world_fades_out_menu_music_and_restarts_on_return():
    with (
        patch.object(main, "fade_out_menu_music") as fade_out,
        patch.object(main.open_world, "run", return_value="MENU"),
        patch.object(main.pygame.display, "get_surface", return_value=main.screen),
        patch.object(main, "rebuild_fonts"),
        patch.object(main, "load_statistics", return_value={}),
        patch.object(main.engine, "configure_audio"),
        patch.object(main, "load_and_play_menu_music") as restart_music,
    ):
        assert main.launch_open_world(continue_game=True) is True

    fade_out.assert_called_once_with()
    restart_music.assert_called_once_with()
