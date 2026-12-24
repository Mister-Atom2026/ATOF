from string import Formatter

import pygame

import engine
import engine_tutorial
import engine_ui
import mission_i18n
import night_delivery


def fields(text):
    return {field for _, field, _, _ in Formatter().parse(text) if field is not None}


def test_mission_translations_have_all_keys_and_format_fields():
    english = mission_i18n.MISSION_TEXT["English"]
    for language in engine.SUPPORTED_LANGUAGES:
        labels = mission_i18n.MISSION_TEXT[language]
        assert labels.keys() == english.keys()
        for key, value in labels.items():
            assert value.strip()
            assert fields(value) == fields(english[key])
        assert len(mission_i18n.OBJECTIVES[language]) == 4
        assert len(engine_tutorial.get_tutorial_steps(language)) == 12


def test_ui_tables_cover_all_languages():
    for table in (engine._GARAGE_TEXTS, engine._INTERACTION_TEXTS,
                  engine._STORY_UI_TRANSLATIONS, engine._UI_POLISH_TRANSLATIONS,
                  engine.PHONE_TRANSLATIONS):
        english = table["English"]
        for language in engine.SUPPORTED_LANGUAGES:
            labels = table[language]
            assert english.keys() <= labels.keys()
            for key, value in english.items():
                if isinstance(value, str):
                    assert labels[key].strip()
                    assert fields(labels[key]) == fields(value)
    assert set(engine_ui.AUTOSAVE_LABELS) == set(engine.SUPPORTED_LANGUAGES)


def test_menu_rows_and_long_labels_fit():
    pygame.font.init()
    font = pygame.font.Font(None, 36)
    for size in ((640, 480), (800, 600), (1280, 720)):
        rows = engine_ui.menu_rows(size, 6)
        assert all(pygame.Rect((0, 0), size).contains(row) for row in rows)
        assert all(not first.colliderect(second) for first, second in zip(rows, rows[1:]))
        for language in engine.SUPPORTED_LANGUAGES:
            label = engine_ui.autosave_label(language, True)
            rendered = engine_ui.render_fitted(font, label * 3, "white", rows[0].width - 20)
            assert rendered.get_width() <= rows[0].width - 20


def test_saved_mission_title_uses_selected_language():
    for language, title in mission_i18n.MISSION_TITLES.items():
        assert mission_i18n.localize_mission_title("Нічна доставка", language) == title
    assert mission_i18n.localize_mission_title("Custom title", "English") == "Custom title"


def test_dialogue_reveals_text_over_time(monkeypatch):
    pygame.font.init()
    font = pygame.font.Font(None, 20)
    mission = night_delivery.NightDeliveryMission(
        copper_sprite=pygame.Surface((16, 16)), bandit_factory=lambda pos: None,
        create_projectile=lambda *args: None, game_font=font, small_font=font, title_font=font,
    )
    mission._portrait = lambda *args: pygame.Surface((128, 128), pygame.SRCALPHA)
    clock = [1000]
    monkeypatch.setattr(pygame.time, "get_ticks", lambda: clock[0])
    mission._start_dialogue((("atom", "neutral", "A short dialogue line."),))
    early = pygame.Surface((800, 600))
    late = pygame.Surface((800, 600))
    mission.draw_dialogue(early)
    clock[0] += 1000
    mission.draw_dialogue(late)
    area = pygame.Rect(184, 452, 450, 40)
    assert pygame.image.tobytes(early.subsurface(area), "RGB") != pygame.image.tobytes(late.subsurface(area), "RGB")
