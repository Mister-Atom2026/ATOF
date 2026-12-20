from collections import defaultdict

import pygame
import pytest

import engine


def test_player_and_companion_share_movement_and_wall_collision():
    mask = pygame.Surface((500, 500))
    mask.fill("white")
    pygame.draw.rect(mask, (255, 0, 0), (140, 0, 10, 500))
    player = engine.Player(100, 100)
    companion = engine.CompanionAI((100, 100))
    keys = defaultdict(bool, {pygame.K_d: True})
    for _ in range(40):
        player.update(keys, mask)
        companion.velocity = engine._actor_velocity_step(
            companion.velocity, (1, 0), companion.speed, 1 / 60
        )
        companion.pos.update(companion._slide_move(
            companion.pos + companion.velocity / 60, mask, ()
        ))
        assert player.pos.distance_to(companion.pos) < 1e-6
    assert player.pos.x < 140
    assert engine._actor_turn(350, 10, 1 / 60) == pytest.approx(2)
