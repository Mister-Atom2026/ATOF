import json

import pygame

import engine
import settings_manager
from city_web import CityBrowser, CityNews, LANGUAGES, SITES, TEXT, search_sites, tr


def test_all_sites_and_translations_are_available():
    assert len(SITES) == 10
    assert len({s.domain for s in SITES}) == 10
    assert all(len(row) == len(LANGUAGES) for row in TEXT.values())
    for language in LANGUAGES:
        assert search_sites("UWST", language) == [1]
        assert search_sites("Vyshneve News", language) == [0]
        assert tr("mission_body", language)


def test_news_events_and_save_loading(tmp_path):
    news = CityNews()
    news.publish("crime", 3)
    news.publish("mission", 4)
    news.publish("mission", 4)
    assert [e["kind"] for e in news.entries] == ["mission", "crime"]
    news.advance_day(True)
    news.advance_day(False, 2)
    assert news.peace_days == 2
    path = tmp_path / "save.json"
    path.write_text(json.dumps({
        "player": {"x": 1, "y": 2}, "car": {"x": 3, "y": 4},
        "city_news": news.to_save_data(),
    }), encoding="utf-8")
    restored = CityNews(settings_manager.load_game_save(path)["city_news"])
    assert restored.to_save_data() == news.to_save_data()


def test_story_outcome_updates_honor_and_news():
    news = CityNews()
    reputation = engine.HonorAndRespect()
    reputation.city_news = news
    reputation.city_news_day = lambda: 5
    reputation.record_rescue("mission")
    assert (reputation.honor, reputation.respect) == (5, 3)
    assert news.entries == [{"kind": "mission", "day": 5}]


def test_browser_navigation_and_rendering():
    pygame.init()
    pygame.display.set_mode((640, 480))
    browser = CityBrowser(engine._FONT_PATH)
    browser.show()
    surface = pygame.Surface((640, 480))
    news = CityNews()
    browser.draw(surface, "Українська", news, 0, 0, 25)
    browser._activate(("edit",))
    browser.handle_event(pygame.event.Event(pygame.TEXTINPUT, text="UWST"), surface.get_size())
    browser.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0), surface.get_size())
    assert browser.page == ("results", "UWST")
    browser.go(("site", 1))
    browser.draw(surface, "Français", news, 5, 3, 27)
    browser.back()
    assert browser.page == ("results", "UWST")
    browser.handle_event(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0), surface.get_size())
    assert not browser.open
