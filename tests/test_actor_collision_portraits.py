
import pygame

import engine
import night_delivery


def test_house_actors_block_each_other():
    mask = pygame.Surface((250, 250))
    mask.fill("white")
    player = engine.HousePlayer(50, 100)
    companion = engine.CompanionAI((100, 100))
    keys = {key: False for key in (pygame.K_w, pygame.K_a, pygame.K_s, pygame.K_d,
                                   pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT)}
    keys[pygame.K_d] = True
    player.update(keys, mask, 10, actors=(companion.pos,))
    assert player.pos.distance_to(companion.pos) >= 42
    companion.change_scene("HOUSE", companion.pos, mask)
    companion.pos.update(100, 100)
    companion.update(1 / 60, player, None, False, engine.WorldNavigator(), mask)
    destination = companion._slide_move(player.pos, mask, ())
    assert destination.distance_to(player.pos) >= 42


def test_city_actors_block_each_other():
    mask = pygame.Surface((250, 250))
    mask.fill("white")
    player = engine.Player(50, 100)
    keys = {key: False for key in (pygame.K_w, pygame.K_a, pygame.K_s, pygame.K_d,
                                   pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT,
                                   pygame.K_LSHIFT)}
    keys[pygame.K_d] = True
    player.update(keys, mask, frame_scale=30, actors=(pygame.Vector2(100, 100),))
    assert player.pos.distance_to(pygame.Vector2(100, 100)) >= 18


def test_portraits_keep_proportions_and_share_baseline():
    pygame.display.init()
    pygame.display.set_mode((1, 1))
    mission = night_delivery.NightDeliveryMission.__new__(night_delivery.NightDeliveryMission)
    mission._portraits = {}
    for character in ("atom", "copper", "cesium", "platinum"):
        original = pygame.image.load(night_delivery.portrait_path(character, "neutral"))
        bounds = original.get_bounding_rect(min_alpha=32)
        fitted = mission._portrait(character, "neutral").get_bounding_rect(min_alpha=32)
        assert abs(fitted.width / fitted.height - bounds.width / bounds.height) < 0.04
        assert fitted.bottom == 120
        assert max(fitted.width, fitted.height) in range(111, 114)


def test_all_portraits_clean_monochrome_and_no_transparent_rgb():
    pygame.display.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1, 1))

    for character in ("atom", "copper", "cesium", "platinum"):
        for emotion in night_delivery.EMOTION_INDEX:
            path = night_delivery.portrait_path(character, emotion)
            surf = pygame.image.load(path)
            w, h = surf.get_size()
            assert (w, h) == (128, 128), path
            raw = pygame.image.tobytes(surf.convert_alpha(), "RGBA")
            for i in range(0, len(raw), 4):
                r, g, b, a = raw[i], raw[i + 1], raw[i + 2], raw[i + 3]
                if a == 0:
                    assert r == 0 and g == 0 and b == 0, f"dirty transparent RGB in {path}"
                else:
                    assert r == g == b, f"chroma noise in {path}: {(r, g, b)}"
    # Ensure stray far-left artifact was removed from platinum_07_surprised.png
    pt_surprised = pygame.image.load(night_delivery.portrait_path("platinum", "surprised"))
    assert pt_surprised.get_bounding_rect(min_alpha=32).left >= 14


def test_interior_draw_order_follows_world_y():
    class Actor:
        in_car = False

        def __init__(self, y, color):
            self.pos = pygame.Vector2(100, y)
            self.color = color

        def draw(self, screen, x, y, zoom):
            center = self.pos + pygame.Vector2(x, y)
            pygame.draw.circle(screen, self.color, center, 30)

    visual = pygame.Surface((250, 250))
    screen = pygame.Surface((500, 500))
    player, companion = Actor(100, "red"), Actor(102, "blue")
    engine.draw_interior_scene(screen, visual, player, zoom=2, other_actor=companion)
    cam_x, cam_y, _ = engine.interior_camera(player.pos, visual.get_size(), screen.get_size(), 2)
    point = (round(player.pos.x * 2 - cam_x), round(player.pos.y * 2 - cam_y))
    assert screen.get_at(point)[:3] == pygame.Color("blue")[:3]
    companion.pos.y = 98
    engine.draw_interior_scene(screen, visual, player, zoom=2, other_actor=companion)
    assert screen.get_at(point)[:3] == pygame.Color("red")[:3]
