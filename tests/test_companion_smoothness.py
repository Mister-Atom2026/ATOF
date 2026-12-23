import math
from types import SimpleNamespace

import pygame

from engine import CompanionAI, WorldNavigator


def test_companion_walks_without_jumps_for_500_frames():
    companion = CompanionAI((100, 100))
    atom = SimpleNamespace(pos=pygame.Vector2(100, 100))
    navigator = WorldNavigator()
    moved = False
    for frame in range(500):
        # A changing direction exercises turns as well as straight movement.
        angle = (frame // 50) * math.pi / 3
        atom.pos += pygame.Vector2(math.cos(angle), math.sin(angle)) * 3
        previous = companion.pos.copy()
        companion.update(1 / 60, atom, None, False, navigator, None)
        step = previous.distance_to(companion.pos)
        assert step <= 8.0 + 1e-6, (frame, step)
        moved |= step > 0
    assert moved


def test_companion_stops_inside_hysteresis_band():
    companion = CompanionAI((100, 100))
    atom = SimpleNamespace(pos=pygame.Vector2(200, 100))
    navigator = WorldNavigator()
    companion.update(1 / 60, atom, None, False, navigator, None)
    assert companion._state == companion.STATE_FOLLOW
    atom.pos.update(160, 100)
    previous = companion.pos.copy()
    companion.update(1 / 60, atom, None, False, navigator, None)
    assert companion._state == companion.STATE_IDLE
    assert companion.pos == previous
    assert companion.velocity.length_squared() == 0
    atom.pos.update(190, 100)
    companion.update(1 / 60, atom, None, False, navigator, None)
    assert companion.pos == previous
