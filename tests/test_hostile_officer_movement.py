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
