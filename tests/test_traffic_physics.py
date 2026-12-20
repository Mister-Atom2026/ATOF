"""Tests for the NPC traffic vehicle physics in :mod:`traffic`.

The tests run head-less with the dummy SDL drivers and use a synthetic, all
white collision map so only the behaviour under test influences the cars.
"""

import math
import os
import random
import unittest
from unittest.mock import patch

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
import pygame
pygame.init()
pygame.display.set_mode((1, 1))

import engine
import traffic


class TrafficPhysicsTests(unittest.TestCase):
    def setUp(self):
        random.seed(1234)
        traffic.set_weather_grip(1.0)
        self._saved_nodes = dict(traffic.TRAFFIC_NODES)
        self._saved_intersection_nodes = set(traffic._INTERSECTION_NODES)
        traffic.TRAFFIC_NODES['TEST'] = {'pos': (3900, 2000), 'next': ['TEST']}

        self.clear_mask = pygame.Surface((4000, 4000))
        self.clear_mask.fill((255, 255, 255))
        traffic.prepare_collision_mask(self.clear_mask)

    def tearDown(self):
        traffic.TRAFFIC_NODES.clear()
        traffic.TRAFFIC_NODES.update(self._saved_nodes)
        traffic._INTERSECTION_NODES.clear()
        traffic._INTERSECTION_NODES.update(self._saved_intersection_nodes)
        traffic.set_weather_grip(1.0)

    # -- helpers ------------------------------------------------------------

    def _make_car(self, pos=(2000, 2000), angle=180, node_pos=(3900, 2000),
                  police=False, max_kmh=50.0):
        traffic.TRAFFIC_NODES['TEST']['pos'] = node_pos
        cls = traffic.PoliceTrafficCar if police else traffic.TrafficCar
        car = cls('TEST', 1)
        car.pos = pygame.Vector2(pos)
        car.angle = angle
        car.target_node = 'TEST'
        car.max_speed = traffic._kmh_to_speed(max_kmh)
        car.current_speed = 0.0
        car.speed = 0.0
        car.image = (traffic.get_rotated_police_resources(angle) if police
                     else traffic.get_rotated_resources(angle))
        return car

    # -- API compatibility --------------------------------------------------

    def test_public_api_still_available(self):
        for name in ('TrafficCar', 'PoliceTrafficCar', 'can_move_to',
                     'init_traffic', 'prepare_collision_mask', 'respond_to_horn',
                     'analyze_traffic_jams', 'get_rotated_resources',
                     'get_rotated_police_resources', 'configure_audio'):
            self.assertTrue(hasattr(traffic, name), name)
        car = self._make_car()
        # Old positional call shape must still work, as must the new optional
        # grip keyword used by weather-aware callers.
        car.update(self.clear_mask, None, [], 'RED', 1.0)
        car.update(self.clear_mask, None, [], 'RED', 1.0, weather_grip=0.5)
        self.assertTrue(math.isfinite(car.pos.x) and math.isfinite(car.pos.y))

    def test_realistic_speed_limits(self):
        cars = [traffic.TrafficCar('A', i) for i in range(12)]
        speeds_kmh = [traffic._speed_to_kmh(c.max_speed) for c in cars]
        for value in speeds_kmh:
            self.assertGreaterEqual(value, 40.0)
            self.assertLessEqual(value, 60.0)
        police = [traffic.PoliceTrafficCar('A', i) for i in range(12)]
        police_kmh = [traffic._speed_to_kmh(c.max_speed) for c in police]
        for value in police_kmh:
            self.assertGreaterEqual(value, 120.0)
            self.assertLessEqual(value, 123.0)
            self.assertLess(value, 130.0)
        self.assertGreater(sum(police_kmh) / len(police_kmh),
                           sum(speeds_kmh) / len(speeds_kmh))

    def test_population_has_at_least_twenty_two_civilian_cars(self):
        cars = traffic.init_traffic(26)
        civilians = [car for car in cars if not car.is_police]
        self.assertGreaterEqual(len(civilians), 22)
        self.assertLessEqual(len(civilians), 26)

    @patch.object(engine._constants, "NPC_PEDESTRIAN_LIMIT", new=14)
    def test_city_maintains_a_collision_safe_ambient_pedestrian_population(self):
        traffic.TRAFFIC_NODES.clear()
        traffic.TRAFFIC_NODES.update({
            'A': {'pos': (1000, 1000), 'next': ['B']},
            'B': {'pos': (3000, 1000), 'next': ['C']},
            'C': {'pos': (3000, 3000), 'next': ['D']},
            'D': {'pos': (1000, 3000), 'next': ['A']},
        })
        pedestrians = []
        engine._maintain_ambient_pedestrians(
            pedestrians, pygame.Vector2(2000, 2000), self.clear_mask
        )
        self.assertEqual(len(pedestrians), 14)
        self.assertTrue(all(ped.is_ambient for ped in pedestrians))
        for pedestrian in pedestrians:
            previous = pygame.Vector2(pedestrian.pos)
            pedestrian.update(self.clear_mask, 1.0)
            self.assertLessEqual(
                pedestrian.pos.distance_to(previous), pedestrian.speed + 1e-6
            )

    def test_vehicle_contact_resolver_impacts_and_separates_police_and_civilian(self):
        civilian = self._make_car(pos=(2000, 2000))
        police = self._make_car(pos=(2030, 2000), police=True)
        civilian.motion_velocity.update(6.0, 0.0)
        civilian.current_speed = civilian.speed = 6.0
        initial_speed = civilian.current_speed
        initial_civilian_pos = pygame.Vector2(civilian.pos)
        initial_police_pos = pygame.Vector2(police.pos)

        contacts = traffic.resolve_vehicle_contacts(
            [civilian, police], self.clear_mask, frame_scale=1.0
        )

        self.assertEqual(len(contacts), 1)
        self.assertTrue(contacts[0][2])
        self.assertNotEqual(civilian.current_speed, initial_speed)
        self.assertGreater(police.current_speed, 0.0)
        self.assertLessEqual(civilian.pos.distance_to(initial_civilian_pos), 32.0)
        self.assertLessEqual(police.pos.distance_to(initial_police_pos), 32.0)
        for _ in range(5):
            if not traffic._rotated_car_rect(
                civilian, civilian.pos
            ).colliderect(traffic._rotated_car_rect(police, police.pos)):
                break
            traffic.resolve_vehicle_contacts(
                [civilian, police], self.clear_mask, frame_scale=1.0
            )
        self.assertFalse(
            traffic._rotated_car_rect(civilian, civilian.pos).colliderect(
                traffic._rotated_car_rect(police, police.pos)
            )
        )

    def test_police_chase_movement_is_bounded_when_frame_time_spikes(self):
        police = self._make_car(
            pos=(2000, 2000), police=True, max_kmh=123.0
        )
        police.current_speed = police.speed = police.max_speed
        police.motion_velocity = traffic._forward(police.angle) * police.max_speed
        start = pygame.Vector2(police.pos)

        police.update(self.clear_mask, None, [], "RED", frame_scale=60.0)

        self.assertLessEqual(
            police.pos.distance_to(start), police.max_speed + 1.0
        )

    def test_pedestrian_route_checks_walls_and_vehicle_silhouettes(self):
        wall = self.clear_mask.copy()
        pygame.draw.rect(wall, (0, 0, 0), (2000, 1900, 12, 200))
        traffic.prepare_collision_mask(wall)
        self.assertFalse(
            engine._pedestrian_path_clear(
                (1950, 2000), (2050, 2000), wall, 9
            )
        )

        vehicle = self._make_car(pos=(2000, 2000))
        self.assertFalse(
            engine._pedestrian_path_clear(
                (1900, 2000), (2100, 2000), self.clear_mask, 9, [vehicle]
            )
        )

    # -- acceleration / braking / steering ---------------------------------

    def test_accelerates_smoothly_and_respects_speed_limit(self):
        car = self._make_car()
        car.update(self.clear_mask, None, [], 'RED', 1.0)
        self.assertGreater(car.current_speed, 0.0)
        self.assertLess(car.current_speed, car.max_speed * 0.5)
        self.assertEqual(car.current_speed, car.speed)
        for _ in range(90):
            car.update(self.clear_mask, None, [], 'RED', 1.0)
        self.assertGreaterEqual(car.current_speed, car.max_speed * 0.85)
        self.assertLessEqual(car.current_speed, car.max_speed + 1e-9)
        self.assertGreater(car.pos.x, 2100.0)

    def test_brakes_for_vehicle_ahead_without_overlapping(self):
        car = self._make_car()
        other = self._make_car(pos=(2130, 2000))
        for _ in range(25):
            car.update(self.clear_mask, None, [other], 'RED', 1.0)
        self.assertLess(car.current_speed, car.max_speed * 0.6)
        self.assertGreater(car.pos.x, 2000.0)
        self.assertLess(car.pos.x, other.pos.x)
        self.assertTrue(traffic.can_move_to(other, other.pos, [car], self.clear_mask))
        self.assertFalse(car.just_hit)

    def test_vehicle_sensor_stops_twenty_pixels_from_the_front_bumper(self):
        car = self._make_car()
        other = self._make_car(pos=(2200, 2000))
        car.current_speed = car.speed = traffic._kmh_to_speed(50.0)

        for _ in range(90):
            car.update(self.clear_mask, None, [other], 'RED', 1.0)

        gap = traffic._vehicle_ahead_gap(car, [other])
        self.assertGreaterEqual(gap, 18.0)
        self.assertLessEqual(gap, 24.0)
        self.assertLess(abs(car.current_speed) * 60.0, 5.0)
        self.assertTrue(traffic.can_move_to(other, other.pos, [car], self.clear_mask))

    def test_every_traffic_car_uses_eight_directional_sensors(self):
        car = self._make_car()
        car.update(self.clear_mask, None, [], 'RED', 1.0)
        self.assertEqual(len(car.sensor_distances), 8)
        self.assertEqual(
            traffic.SENSOR_LAYOUT,
            (
                (0.0, 110.0), (-22.0, 110.0), (22.0, 110.0),
                (-90.0, 45.0), (90.0, 45.0),
                (180.0, 65.0), (-155.0, 65.0), (155.0, 65.0),
            ),
        )

    def test_siren_police_has_priority_and_civilian_yields(self):
        civilian = self._make_car()
        police = self._make_car(pos=(2100, 2000), police=True)
        police.siren_active = True
        civilian.update(self.clear_mask, None, [police], 'RED', 1.0)
        self.assertEqual(tuple(civilian.pos), (2000, 2000))
        self.assertTrue(traffic._siren_yielding_police(civilian, [police]))

    def test_intersection_occupancy_reserves_junction_for_siren_patrol(self):
        traffic._INTERSECTION_NODES.add('TEST')
        civilian = self._make_car(pos=(3800, 2000))
        police = self._make_car(pos=(3900, 2000), police=True)
        self.assertTrue(traffic._junction_blocked(civilian, [police]))
        police.siren_active = True
        self.assertFalse(traffic._junction_blocked(civilian, [police]))

    def test_wanted_level_assigns_nearest_patrols_and_arrests_at_close_range(self):
        target = self._make_car(pos=(2000, 2000))
        nearest = self._make_car(pos=(2040, 2000), police=True)
        farther = self._make_car(pos=(2600, 2000), police=True)
        engine._assign_police_pursuit([farther, nearest], target, 1)
        self.assertEqual(nearest.state, 'chasing')
        self.assertTrue(nearest.siren_active)
        self.assertEqual(farther.state, 'chasing')
        wanted = engine.WantedLevel(level=1, fines=100)
        nearest.pos.update(target.pos)
        self.assertTrue(engine._player_arrested_by_police([nearest], target, wanted))
        self.assertEqual(wanted.level, 0)
        self.assertEqual(wanted.fines, 400)

    def test_police_only_acquires_target_with_line_of_sight_then_searches_last_seen(self):
        target = self._make_car(pos=(2400, 2000))
        patrol = self._make_car(pos=(2000, 2000), police=True)
        blocked_mask = self.clear_mask.copy()
        pygame.draw.rect(blocked_mask, (0, 0, 0), (2190, 1900, 20, 200))

        engine._assign_police_pursuit(
            [patrol], target, 1, col_mask=blocked_mask
        )
        self.assertEqual(patrol.state, "patrol")

        engine._assign_police_pursuit([patrol], target, 1, col_mask=self.clear_mask)
        self.assertEqual(patrol.state, "chasing")
        self.assertTrue(patrol.has_visual_contact)
        self.assertEqual(patrol.last_known_pos, target.pos)

        patrol.pos.update(target.pos)
        search_mask = self.clear_mask.copy()
        pygame.draw.rect(search_mask, (0, 0, 0), (2500, 1900, 20, 200))
        target.pos.update(2600, 2000)
        for _ in range(4 * engine.FPS):
            engine._assign_police_pursuit(
                [patrol], target, 1, col_mask=search_mask
            )
        self.assertTrue(patrol.search_expired)
        self.assertEqual(patrol.state, "patrol")

    def test_outstanding_fine_sends_one_patrol_without_sirens(self):
        target = self._make_car(pos=(2000, 2000))
        patrol = self._make_car(pos=(2100, 2000), police=True)
        engine._assign_police_pursuit([patrol], target, 0, outstanding_fine=250)
        self.assertEqual(patrol.state, 'chasing')
        self.assertTrue(patrol.fine_response)
        self.assertFalse(patrol.siren_active)

        patrol.state = 'stopping'
        patrol.target_car = target
        patrol.update(self.clear_mask, target, [patrol], 'RED', 1.0)
        self.assertEqual(patrol.state, 'fine_stop')
        self.assertTrue(target.is_stopped_by_police)

    def test_stalled_vehicle_reverses_after_two_and_a_half_seconds(self):
        car = self._make_car()
        other = self._make_car(pos=(2140, 2000))

        recovered = False
        for _ in range(4 * 60):
            car.update(self.clear_mask, None, [other], 'RED', 1.0)
            recovered = recovered or car.reverse_timer > 0

        self.assertTrue(recovered)
        self.assertLess(car.stuck_timer, 2.5 * 60)

    def test_steers_and_slows_before_a_turn(self):
        car = self._make_car(node_pos=(2000, 2400))
        speeds = []
        for _ in range(30):
            car.update(self.clear_mask, None, [], 'RED', 1.0)
            speeds.append(car.current_speed)
        self.assertGreater(car.angle, 240.0)
        self.assertLess(min(speeds[10:]), car.max_speed * 0.6)
        self.assertGreater(car.pos.y, 2005.0)

    def test_frame_scale_keeps_acceleration_consistent(self):
        single = self._make_car()
        double = self._make_car()
        for _ in range(40):
            single.update(self.clear_mask, None, [], 'RED', 1.0)
        for _ in range(20):
            double.update(self.clear_mask, None, [], 'RED', 2.0)
        self.assertAlmostEqual(single.current_speed, double.current_speed, delta=0.6)

    # -- masks and collision reaction ---------------------------------------

    def test_can_move_to_allows_clear_road_and_blocks_wall(self):
        car = self._make_car()
        self.assertTrue(traffic.can_move_to(car, pygame.Vector2(2100, 2000),
                                            [], self.clear_mask))
        wall = pygame.Surface((4000, 4000))
        wall.fill((255, 255, 255))
        pygame.draw.rect(wall, (0, 0, 0), pygame.Rect(2100, 1900, 80, 200))
        traffic.prepare_collision_mask(wall)
        self.assertFalse(traffic.can_move_to(car, pygame.Vector2(2200, 2000),
                                             [], wall))

    def test_reaction_sets_recoil_and_reverses_speed(self):
        car = self._make_car()
        car.current_speed = 4.0
        car.register_collision(impact_speed=4.0, frame_scale=1.0)
        self.assertTrue(car.just_hit)
        self.assertGreater(car.collision_recoil, 0.0)
        self.assertLess(car.current_speed, 0.0)
        self.assertEqual(car.current_speed, car.speed)

    def test_full_wall_stops_car_without_crossing(self):
        wall = pygame.Surface((4000, 4000))
        wall.fill((255, 255, 255))
        pygame.draw.rect(wall, (0, 0, 0), pygame.Rect(2150, 1850, 60, 300))
        traffic.prepare_collision_mask(wall)
        car = self._make_car()
        speeds = []
        for _ in range(120):
            car.update(wall, None, [], 'RED', 1.0)
            speeds.append(car.current_speed)
        # The centre must stay in front of the wall; the silhouette test
        # tolerates a thin overlap (painted lane dashes), but never lets the
        # car drive through the solid part.
        self.assertLess(car.pos.x, 2140.0)
        self.assertFalse(traffic.can_move_to(car, pygame.Vector2(2200, 2000), [], wall))
        self.assertEqual(car.current_speed, 0.0)
        self.assertLess(min(speeds), car.max_speed * 0.5)
        # A stuck car must not slowly rotate away from its route.
        self.assertLess(abs(traffic._angle_delta(car.angle, 180.0)), 20.0)

    def test_police_car_does_not_cross_a_wall_during_patrol(self):
        wall = pygame.Surface((4000, 4000))
        wall.fill((255, 255, 255))
        pygame.draw.rect(wall, (0, 0, 0), pygame.Rect(2150, 1850, 60, 300))
        traffic.prepare_collision_mask(wall)
        patrol = self._make_car(police=True)
        for _ in range(180):
            patrol.update(wall, None, [], 'RED', 1.0)
            if 2150 <= patrol.pos.x <= 2210:
                self.assertTrue(patrol.pos.y < 1800 or patrol.pos.y > 2200)

    def test_partial_wall_is_rounded_and_speed_recovers(self):
        wall = pygame.Surface((4000, 4000))
        wall.fill((255, 255, 255))
        pygame.draw.rect(wall, (0, 0, 0), pygame.Rect(2150, 1850, 60, 140))
        traffic.prepare_collision_mask(wall)
        car = self._make_car()
        for _ in range(180):
            car.update(wall, None, [], 'RED', 1.0)
        self.assertGreater(car.pos.x, 2250.0)
        self.assertGreater(car.current_speed, car.max_speed * 0.7)

    # -- slippery road ------------------------------------------------------

    def test_low_grip_slows_acceleration_and_steering(self):
        dry = self._make_car()
        wet = self._make_car()
        for _ in range(12):
            dry.update(self.clear_mask, None, [], 'RED', 1.0, weather_grip=1.0)
            wet.update(self.clear_mask, None, [], 'RED', 1.0, weather_grip=0.5)
        self.assertGreater(dry.current_speed, wet.current_speed)
        self.assertGreater(traffic._effective_turn_rate(dry, 1.0),
                           traffic._effective_turn_rate(wet, 0.5))
        self.assertGreater(traffic._lookahead_distance(wet.current_speed, 0.5),
                           traffic._lookahead_distance(dry.current_speed, 1.0))
        self.assertTrue(math.isfinite(wet.current_speed))

    def test_weather_grip_api_and_mapping_state(self):
        traffic.set_weather_grip(0.4)
        self.assertAlmostEqual(traffic.get_weather_grip(), 0.4)
        traffic.set_weather_grip(-3)
        self.assertEqual(traffic.get_weather_grip(), traffic.MIN_GRIP)
        traffic.set_weather_grip(5)
        self.assertEqual(traffic.get_weather_grip(), 1.0)
        traffic.set_weather_grip(1.0)

        normal = self._make_car()
        rainy = self._make_car()
        for _ in range(12):
            normal.update(self.clear_mask, None, [], 'RED', 1.0)
            rainy.update(self.clear_mask, None, [], {'weather_grip': 0.35}, 1.0)
        self.assertGreater(normal.current_speed, rainy.current_speed)

    # -- police -------------------------------------------------------------

    def test_police_chase_accelerates_and_apprehends(self):
        patrol = traffic.PoliceTrafficCar('TEST', 2)
        patrol.pos = pygame.Vector2(2000, 2000)
        patrol.angle = 180
        patrol.target_node = 'TEST'
        patrol.image = traffic.get_rotated_police_resources(patrol.angle)
        target = self._make_car(pos=(2140, 2000))

        speeds = []
        for _ in range(120):
            patrol.update(self.clear_mask, None, [target], 'RED', 1.0)
            speeds.append(patrol.current_speed)
            if target.is_stopped_by_police:
                break
        self.assertEqual(patrol.state, 'patrol')
        self.assertTrue(target.is_stopped_by_police)
        self.assertGreater(max(speeds), 0.0)
        self.assertLessEqual(max(speeds), patrol.max_speed + 1e-9)
        self.assertEqual(patrol.current_speed, patrol.speed)


if __name__ == '__main__':
    unittest.main()
