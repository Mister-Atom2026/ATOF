import random
from types import SimpleNamespace

import pygame

import engine


def _walkable_surface(size=(200, 200)):
    surf = pygame.Surface(size)
    surf.fill((255, 255, 255))
    return surf


def _keys_pressed(*pressed_keys):
    class _Keys:
        def __getitem__(self, key):
            return key in pressed_keys

    return _Keys()


def test_copper_hitbox_matches_cropped_sprite_silhouette_and_is_not_square():
    pygame.init()
    companion = engine.CompanionAI((100, 100))
    # Build a synthetic 16x16 sprite with transparent margins and an asymmetric 12x6 oval body.
    sprite = pygame.Surface((16, 16), pygame.SRCALPHA)
    pygame.draw.ellipse(sprite, (255, 140, 50, 255), (2, 5, 12, 6))
    companion.original_image = sprite
    companion.image = sprite
    companion.render_angle = 0.0

    mask, rect = companion.get_collision_mask()
    assert rect.size == (12, 6)
    assert rect.width != rect.height
    assert mask.count() < rect.width * rect.height  # oval silhouette, not a solid box
    # Corner of the 16x16 sprite (outside oval) must not overlap a 1px probe.
    assert not companion.overlaps_circle((100 - 7, 100 - 7), radius=1)
    assert companion.overlaps_circle((100, 100), radius=1)


def test_copper_step_aside_chance_distance_cooldown_and_wall_check():
    pygame.init()
    col_mask = _walkable_surface((200, 200))
    # Place a solid black wall immediately to the right of Copper (x >= 103).
    pygame.draw.rect(col_mask, (0, 0, 0), (103, 0, 97, 200))

    companion = engine.CompanionAI((100, 100))
    companion._rng = random.Random(42)
    assert 0.15 <= companion.STEP_ASIDE_CHANCE <= 0.20
    assert companion.STEP_ASIDE_COOLDOWN == 2.5

    # Deterministic RNG that always triggers on first approach.
    companion._rng = SimpleNamespace(random=lambda: 0.05)
    navigator = engine.WorldNavigator()
    atom = SimpleNamespace(pos=pygame.Vector2(140, 100))
    companion.update(1 / 60, atom, None, False, navigator, col_mask)
    assert not companion._player_was_close

    # Player steps close to Copper -> triggers smooth ~5px step-aside away from wall.
    start_pos = companion.pos.copy()
    atom.pos.update(110, 100)
    for _ in range(15):
        companion.update(1 / 60, atom, None, False, navigator, col_mask)

    moved = companion.pos.distance_to(start_pos)
    assert 3.5 <= moved <= 5.5
    assert engine._actor_can_stand(companion.pos, col_mask, ())
    assert companion._step_aside_cooldown > 2.0

    # Stepping away and back inside cooldown must NOT trigger another step-aside.
    pos_after_step = companion.pos.copy()
    atom.pos.update(140, 100)
    companion.update(1 / 60, atom, None, False, navigator, col_mask)
    atom.pos.update(110, 100)
    for _ in range(10):
        companion.update(1 / 60, atom, None, False, navigator, col_mask)
    assert companion.pos.distance_to(pos_after_step) < 0.1


def test_player_pushes_copper_smoothly_without_pushing_through_walls():
    pygame.init()
    col_mask = _walkable_surface((300, 200))
    # Solid wall starting at x = 140
    pygame.draw.rect(col_mask, (0, 0, 0), (140, 0, 160, 200))

    companion = engine.CompanionAI((120, 100))
    atom = engine.Player(108, 100)
    keys_right = _keys_pressed(pygame.K_d)

    initial_copper_x = companion.pos.x
    for _ in range(60):
        atom.update(keys_right, col_mask, frame_scale=1.0, actors=(companion,))

    # Copper was pushed rightward toward the wall, but never entered the wall (x < 140).
    assert companion.pos.x > initial_copper_x + 5.0
    assert companion.pos.x < 140.0
    assert engine._actor_can_stand(companion.pos, col_mask, ())
    # Atom also did not pass through Copper into the wall.
    assert atom.pos.x < companion.pos.x
