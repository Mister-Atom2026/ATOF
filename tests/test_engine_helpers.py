
import os
import unittest
from types import SimpleNamespace

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
import pygame
pygame.init()
pygame.display.set_mode((1, 1))

import engine


class HelperFunctionTests(unittest.TestCase):
    def test_is_at_sleep_spot(self):
        self.assertTrue(engine.is_at_sleep_spot('HOUSE', engine.HOUSE_SLEEP_SPOT))
        self.assertFalse(engine.is_at_sleep_spot('CITY', engine.HOUSE_SLEEP_SPOT))
        self.assertFalse(engine.is_at_sleep_spot('HOUSE', (0, 0)))

    def test_layered_renderer_zoom_keeps_ui_on_top(self):
        calls = []
        renderer = engine.LayeredRenderer()
        renderer.begin_frame()
        renderer.submit(engine.RenderLayer.BACKGROUND, lambda: calls.append('bg'))
        renderer.submit(engine.RenderLayer.WORLD, lambda: calls.append('world'))
        renderer.submit(engine.RenderLayer.UI, lambda: calls.append('ui'))
        renderer.render(world_zoom=1.25, focus=(0, 0))
        self.assertEqual(calls, ['bg', 'world', 'ui'])

    def test_format_gps_distance(self):
        s = engine._format_gps_distance(50)
        self.assertIsInstance(s, str)
        s2 = engine._format_gps_distance(1500)
        self.assertIsInstance(s2, str)

    def test_interaction_text_fallback(self):
        self.assertIsInstance(engine._interaction_text('English', 'enter_house'), str)
        self.assertIsInstance(engine._interaction_text('Українська', 'sleep'), str)

    def test_fridge_foods_and_stock(self):
        self.assertEqual(len(engine.FRIDGE_FOODS), 3)
        self.assertEqual(len(engine.FRIDGE_STARTING_STOCK), 3)

    def test_supported_languages(self):
        self.assertEqual(len(engine.SUPPORTED_LANGUAGES), 6)

    def test_weapon_textures_and_assets_paths_constants(self):
        self.assertTrue(hasattr(engine, 'GUNSHOP_POS'))
        self.assertTrue(hasattr(engine, 'GUNSHOP_EXIT_SPOT'))


class ReusableWorldSystemTests(unittest.TestCase):
    @staticmethod
    def _mask(width=400, height=300):
        mask = pygame.Surface((width, height))
        mask.fill((255, 255, 255))
        return mask

    def test_world_navigator_plans_around_wall(self):
        mask = self._mask()
        pygame.draw.rect(mask, (255, 0, 0), pygame.Rect(190, 0, 20, 200))
        navigator = engine.WorldNavigator()
        start = pygame.Vector2(100, 100)
        goal = pygame.Vector2(300, 100)

        self.assertFalse(navigator.line_clear(start, goal, mask))
        path = navigator.plan_path(start, goal, mask)
        self.assertGreater(len(path), 1)
        for point in path:
            self.assertTrue(navigator.can_stand(point, mask, 10), point)
        self.assertGreater(max(point.y for point in path), 200.0)

    def test_visible_approach_point_restores_line_of_sight(self):
        mask = self._mask(400, 320)
        pygame.draw.rect(mask, (255, 0, 0), pygame.Rect(200, 0, 20, 200))
        navigator = engine.WorldNavigator()
        target = pygame.Vector2(180, 150)
        blocked = pygame.Vector2(260, 150)
        self.assertFalse(navigator.line_clear(blocked, target, mask))

        approach = navigator.visible_approach_point(target, blocked, mask)
        self.assertTrue(navigator.can_stand(approach, mask, 10), approach)
        self.assertTrue(navigator.line_clear(approach, target, mask), approach)

    def test_companion_ai_rides_and_steps_out(self):
        mask = self._mask()
        navigator = engine.WorldNavigator()
        companion = engine.CompanionAI((100, 100))
        atom = SimpleNamespace(pos=pygame.Vector2(100, 100), angle=0)
        car = SimpleNamespace(pos=pygame.Vector2(300, 200), angle=0)

        # Player enters car: companion starts running to passenger door
        companion.update(1 / 60, atom, car, True, navigator, mask)
        self.assertFalse(companion.in_car)  # Not in car yet, running to it
        self.assertTrue(companion._player_entered_car)
        self.assertEqual(companion._target_car, car)

        # Simulate running to car - after enough updates, should enter
        for _ in range(120):  # ~2 seconds at 60 FPS
            companion.update(1 / 60, atom, car, True, navigator, mask)
            if companion.in_car:
                break
        
        self.assertTrue(companion.in_car)
        self.assertEqual(companion.pos, car.pos)

        # Player exits car
        companion.update(1 / 60, atom, car, False, navigator, mask)
        self.assertFalse(companion.in_car)
        self.assertTrue(navigator.can_stand(companion.pos, mask))


class SceneAndCameraExtraTests(unittest.TestCase):
    def test_scene_manager_initial_state(self):
        sm = engine.SceneManager('CITY')
        self.assertEqual(sm.current, 'CITY')

    def test_camera_world_to_screen_and_back(self):
        cam = engine.Camera2D((800, 600), (4000, 4000))
        cam.offset.update(0, 0)
        s = cam.world_to_screen(pygame.Vector2(100, 100))
        w = cam.screen_to_world(s)
        self.assertAlmostEqual(w.x, 100, delta=1)
        self.assertAlmostEqual(w.y, 100, delta=1)

    def test_frame_clock_basic(self):
        clock = pygame.time.Clock()
        fc = engine.FrameClock()
        dt = fc.tick(clock, 60)
        self.assertIsInstance(dt, float)
