"""Ambient bandit armament, civilian car immunity and civic rescue rewards."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

import city_web
import engine


def test_ambient_bandits_use_single_shot_player_pistol():
    pistol = engine.WeaponWheel.WEAPON_STATS["pistol"]
    officer = engine.HostileOfficer((100, 100))

    assert pistol["spread_count"] == 1
    assert pistol["spread_angles"] == (0,)
    assert pistol["fire_delay"] > engine.WeaponWheel.WEAPON_STATS["uzi"]["fire_delay"]
    assert officer.WEAPON_DAMAGE == pistol["damage"]
    assert officer.WEAPON_FIRE_DELAY == pistol["fire_delay"]
    assert officer.WEAPON_MAG_SIZE == pistol["mag_size"]
    assert officer.WEAPON_RELOAD_TIME == pistol["reload_time"]
    assert officer.WEAPON_PROJECTILE_SPEED == pistol["projectile_speed"]
    assert officer.WEAPON_RANGE == pistol["range"]
    assert officer.WEAPON_NOISE_RADIUS == pistol["noise_radius"]
    assert officer.magazine_size == pistol["mag_size"]
    assert officer.ammo == pistol["mag_size"]

    officer.register_shot()
    assert officer.ammo == pistol["mag_size"] - 1
    assert officer.fire_cooldown == pistol["fire_delay"]


def test_ambient_bandits_ignore_random_civilian_cars():
    pygame.init()
    mask = pygame.Surface((900, 600))
    mask.fill((255, 255, 255))
    officer = engine.HostileOfficer((100, 100))
    civilian = engine.Car(160, 100)
    civilian.is_police = False
    player = engine.Player(880, 580)
    player_car = engine.Car(880, 580)
    wanted = engine.WantedLevel(0)
    projectiles = []
    reputation = engine.HonorAndRespect()

    engine.update_combat_system(
        1.0, [], [officer], [civilian], projectiles,
        player, player_car, False, mask, wanted, reputation,
        vehicle_obstacles=(civilian, player_car),
    )
    assert projectiles == []
    assert wanted.level == 0
    assert officer.wants_to_fire is False


def test_rescue_rewards_honor_respect_and_fresh_city_news():
    news = city_web.CityNews()
    reputation = engine.HonorAndRespect()
    reputation.city_news = news
    reputation.city_news_day = lambda: 7

    reputation.record_rescue("mission")
    assert (reputation.honor, reputation.respect) == (5, 3)
    news.publish("rescue", 7)
    assert news.entries[0] == {"kind": "rescue", "day": 7}
    assert "rescue" in city_web.NEWS_KINDS
    for language in city_web.LANGUAGES:
        assert city_web.tr("rescue", language)
        assert city_web.tr("rescue_body", language)
