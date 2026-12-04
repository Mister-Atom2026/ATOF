
import os
import unittest

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
import pygame
pygame.init()
pygame.display.set_mode((1, 1))

import traffic
import constants


class TrafficTests(unittest.TestCase):
    def test_traffic_vehicle_profiles_drive_mass_sensitive_physics(self):
        sedan = traffic.TrafficCar("A", 1)
        patrol = traffic.PoliceTrafficCar("A", 2)
        sedan_profile = constants.VEHICLE_CONFIGS["sedan"]
        patrol_profile = constants.VEHICLE_CONFIGS["pursuit"]

        self.assertEqual(sedan.mass, sedan_profile["mass"])
        self.assertEqual(sedan.drive_type, sedan_profile["drive_type"])
        self.assertEqual(sedan.has_abs, sedan_profile["has_abs"])
        self.assertEqual(patrol.mass, patrol_profile["mass"])
        self.assertEqual(patrol.drive_type, patrol_profile["drive_type"])
        self.assertEqual(patrol.has_abs, patrol_profile["has_abs"])

        light_car = traffic.TrafficCar("A", 3)
        light_car.mass = 1450.0
        light_car.acceleration_factor = 1.0
        heavy_car = traffic.TrafficCar("A", 4)
        heavy_car.vehicle_class = "heavy"
        heavy_profile = constants.VEHICLE_CONFIGS["heavy"]
        heavy_car.mass = heavy_profile["mass"]
        heavy_car.acceleration_factor = heavy_profile["acceleration"]
        heavy_car.braking_factor = heavy_profile["braking"]

        self.assertGreater(
            traffic._accel_rate(0.1, 1.0, light_car),
            traffic._accel_rate(0.1, 1.0, heavy_car),
        )
        self.assertGreater(
            traffic._brake_rate(10.0, 1.0, car=light_car),
            traffic._brake_rate(10.0, 1.0, car=heavy_car),
        )

    def test_init_traffic_count(self):
        cars = traffic.init_traffic(5, police_chance=0.0)
        self.assertEqual(len(cars), 5)
        for car in cars:
            self.assertTrue(hasattr(car, 'pos'))
            self.assertTrue(getattr(car, 'is_alive', True))

    def test_init_traffic_can_create_police(self):
        cars = traffic.init_traffic(10, police_chance=1.0)
        self.assertTrue(any(getattr(c, 'is_police', False) for c in cars))

    def test_respond_to_horn_sets_pause_timer(self):
        cars = traffic.init_traffic(3, police_chance=0.0)
        target = cars[0]
        target.pos.update(100, 100)
        for c in cars[1:]:
            c.pos.update(10000, 10000)
        traffic.respond_to_horn(cars, pygame.Vector2(100, 100), radius=500, pause_frames=30)
        self.assertGreaterEqual(getattr(target, 'horn_pause_timer', 0), 30)

    def test_prepare_and_world_obstacle_mask(self):
        surf = pygame.Surface((10, 10))
        surf.fill((255, 255, 255))
        traffic.prepare_collision_mask(surf)
        mask = traffic._world_obstacle_mask(surf)
        self.assertIsNotNone(mask)

    def test_destroyed_traffic_keeps_its_original_sprite_without_center_dot(self):
        car = traffic.TrafficCar("A", 5)
        car.is_alive = False
        car.death_timer = 60.0
        car.image = pygame.Surface((96, 39), pygame.SRCALPHA)
        car.image.fill((20, 120, 210, 255))
        screen = pygame.Surface((160, 100), pygame.SRCALPHA)
        car.pos.update(80, 50)

        car.draw(screen, 0, 0)

        self.assertEqual(screen.get_at((80, 50)), (20, 120, 210, 255))

    def test_can_move_to_false_on_blocked_mask(self):
        col = pygame.Surface((200, 200))
        col.fill((0, 0, 0))
        traffic.prepare_collision_mask(col)
        car = traffic.init_traffic(1, police_chance=0.0)[0]
        car.pos.update(50, 50)
        self.assertFalse(traffic.can_move_to(car, pygame.Vector2(50, 50), [], col_mask=col))
