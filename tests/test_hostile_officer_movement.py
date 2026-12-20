import pygame

import engine


def wall_map():
    surface = pygame.Surface((180, 140))
    surface.fill((255, 255, 255))
    pygame.draw.rect(surface, (255, 0, 0), (80, 35, 2, 70))
    return surface


def test_movement_cannot_cross_a_thin_wall():
    mask = wall_map()
    pygame.draw.rect(mask, (255, 0, 0), (80, 0, 2, mask.get_height()))
    officer = engine.HostileOfficer((50, 70))
    for _ in range(12):
        next_pos = officer._slide_move(officer.pos + pygame.Vector2(70, 0), mask, ())
        assert next_pos.x < 80
        assert engine._npc_position_clear(next_pos, mask, radius=officer.collision_radius)
        officer.pos = next_pos


def test_guard_can_return_home_around_an_edge():
    mask = wall_map()
    officer = engine.HostileOfficer((50, 70))
    officer.home = pygame.Vector2(115, 70)
    for _ in range(160):
        officer.update(0.03, col_mask=mask, pursue=False)
        assert engine._npc_position_clear(officer.pos, mask, radius=officer.collision_radius)
    assert officer.pos.distance_to(officer.home) <= 20


def test_overlapping_units_separate_without_duplicate_pushes():
    mask = wall_map()
    first = engine.HostileOfficer((40, 70))
    second = engine.HostileOfficer((40, 70))
    engine.resolve_npc_collisions(None, [first, first, second], mask, 1 / 60)
    assert first.pos.distance_to(second.pos) > 0
    assert engine._npc_position_clear(first.pos, mask, radius=first.collision_radius)
    assert engine._npc_position_clear(second.pos, mask, radius=second.collision_radius)


def test_player_car_is_solid_during_movement_and_separation():
    mask = wall_map()
    car = type("Car", (), {"pos": pygame.Vector2(35, 70), "angle": 0})()
    officer = engine.HostileOfficer((35, 35))
    next_pos = officer._slide_move((35, 95), mask, (car,))
    assert engine._npc_position_clear(next_pos, mask, (car,), officer.collision_radius)
    assert next_pos.y < car.pos.y


def test_officer_steers_around_wall_corner_in_combat():
    mask = pygame.Surface((420, 260))
    mask.fill((255, 255, 255))
    # Short vertical wall blocking direct line from officer to player.
    pygame.draw.rect(mask, (255, 0, 0), (200, 90, 14, 80))
    officer = engine.HostileOfficer((140, 130))
    officer.activate_combat()
    player_pos = pygame.Vector2(360, 130)
    start_x = officer.pos.x
    for _ in range(180):
        officer.update(1 / 60, player_pos, mask, pursue=True)
        assert engine._npc_position_clear(officer.pos, mask, radius=officer.collision_radius)
    assert officer.pos.x > start_x + 40


def test_ambush_bandit_matches_player_starter_pistol():
    import night_delivery

    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1, 1))

    pistol = engine.WeaponWheel.WEAPON_STATS["pistol"]
    assert engine.HostileOfficer.WEAPON_DAMAGE == pistol["damage"]
    assert engine.HostileOfficer.WEAPON_FIRE_DELAY == pistol["fire_delay"]
    assert engine.HostileOfficer.WEAPON_PROJECTILE_SPEED == pistol["projectile_speed"]
    assert engine.HostileOfficer.WEAPON_MAG_SIZE == pistol["mag_size"]
    assert engine.HostileOfficer.WEAPON_RELOAD_TIME == pistol["reload_time"]
    assert engine.HostileOfficer.WEAPON_RANGE == pistol["range"]
    assert engine.HostileOfficer.WEAPON_NOISE_RADIUS == pistol["noise_radius"]

    mask = pygame.Surface((600, 400))
    mask.fill((255, 255, 255))
    companion = engine.CompanionAI((50, 350))
    mission = night_delivery.NightDeliveryMission(
        copper_sprite=pygame.Surface((16, 16)),
        bandit_factory=engine.HostileOfficer,
        create_projectile=engine.create_projectile,
        game_font=None, small_font=None, title_font=None,
        companion=companion,
        navigator=engine.WorldNavigator(),
        stage=night_delivery.NightDeliveryMission.STAGE_AMBUSH,
        bandit_projectile_texture=engine._player_projectile_texture(),
    )
    mission._bandits_prepared = True
    bandit = engine.HostileOfficer((100, 200))
    bandit.fire_cooldown = 0.0
    bandit._reaction_delay = 0.0
    mission.bandits = [bandit]
    player = engine.Player(300, 200)
    car = engine.Car(500, 350)
    wanted = engine.WantedLevel()
    projectiles = []
    shot_times = []

    dt_sec = 0.05
    for step in range(90):  # 4.5 seconds total — single-shot pistol cadence (~1.0s)
        before = len(projectiles)
        mission.update(
            dt_sec * 60.0, atom=player, car=car, in_car=False,
            wanted=wanted, projectiles=projectiles, weapons=None, col_mask=mask,
        )
        if len(projectiles) > before:
            shot_times.append(round(step * dt_sec, 2))
            for p in projectiles[before:]:
                assert p.damage == pistol["damage"]
                assert abs(p.velocity.length() - pistol["projectile_speed"]) < 1e-3
                assert p.texture == engine._player_projectile_texture()

    assert len(shot_times) == 5, f"Expected 5 single pistol shots in 4.5s, got {shot_times}"
    gaps = [round(shot_times[i] - shot_times[i - 1], 2) for i in range(1, len(shot_times))]
    assert all(0.95 <= g <= 1.10 for g in gaps), f"Expected ~1.0s pistol cadence, got {gaps}"


def test_four_ambush_bandits_respect_walls_cars_and_separation():
    import night_delivery

    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1, 1))

    mask = pygame.Surface((600, 400))
    mask.fill((255, 255, 255))
    pygame.draw.rect(mask, (255, 0, 0), (260, 0, 16, 400))
    companion = engine.CompanionAI((40, 350))
    mission = night_delivery.NightDeliveryMission(
        copper_sprite=pygame.Surface((16, 16)),
        bandit_factory=engine.HostileOfficer,
        create_projectile=engine.create_projectile,
        game_font=None, small_font=None, title_font=None,
        companion=companion,
        navigator=engine.WorldNavigator(),
        stage=night_delivery.NightDeliveryMission.STAGE_AMBUSH,
    )
    mission._bandits_prepared = True
    # Intentionally stack all 4 bandits at the same point near wall & car.
    mission.bandits = [engine.HostileOfficer((160, 200)) for _ in range(4)]
    for b in mission.bandits:
        b.activate_combat()
    player = engine.Player(360, 200)
    player_car = engine.Car(225, 200)
    npc_car = engine.Car(95, 200)
    wanted = engine.WantedLevel()
    projectiles = []

    for _ in range(30):
        mission.update(
            1.0, atom=player, car=player_car, in_car=False,
            wanted=wanted, projectiles=projectiles, weapons=None,
            col_mask=mask, npc_cars=[npc_car],
        )
        for b in mission.bandits:
            assert b.pos.x < 260
            assert engine._npc_position_clear(
                b.pos, mask, (player_car, npc_car), b.collision_radius
            )

    for i, first in enumerate(mission.bandits):
        for second in mission.bandits[i + 1:]:
            assert first.pos.distance_to(second.pos) > 1.0
