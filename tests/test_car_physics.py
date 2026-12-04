"""Regression coverage for the player vehicle's driving physics."""

import inspect
import os
import unittest
from collections import defaultdict
from unittest.mock import patch

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

pygame.init()
pygame.display.set_mode((1, 1))

import engine


_KEY_ATTRIBUTES = {
    "w": "K_w",
    "s": "K_s",
    "a": "K_a",
    "d": "K_d",
    "space": "K_SPACE",
}


def _keys(**active):
    """Build a key-state mapping; anything not listed is simply not pressed."""
    keys = defaultdict(bool)
    for name, value in active.items():
        keys[getattr(pygame, _KEY_ATTRIBUTES[name])] = value
    return keys


def _wall_mask(wall_rect, size=(600, 600)):
    mask = pygame.Surface(size)
    mask.fill((255, 255, 255))
    pygame.draw.rect(mask, (0, 0, 0), wall_rect)
    return mask


class CarPhysicsTests(unittest.TestCase):
    def setUp(self):
        self.idle = _keys()

    def test_public_update_api_is_unchanged(self):
        parameters = list(inspect.signature(engine.Car.update).parameters)
        self.assertEqual(
            parameters,
            [
                "self",
                "keys",
                "col_mask",
                "active",
                "npc_cars",
                "frame_scale",
                "surface_map",
                "weather_grip",
                "pedestrians",
            ],
        )
        car = engine.Car(0, 0)
        self.assertEqual(car.steer_input, 0.0)
        self.assertEqual(car.motion_velocity.length(), 0.0)
        self.assertFalse(car.is_drifting)
        self.assertFalse(car.is_braking)

    def test_rotated_collision_bounds_stay_centered_on_the_car(self):
        import traffic

        car = engine.Car(100, 100)
        for angle in (0, 17, 33, 45, 91, 179, 271):
            with self.subTest(angle=angle):
                car.angle = angle
                image, _ = traffic._car_image(car)
                rect = traffic._rotated_car_rect(car, car.pos)
                self.assertEqual(rect.center, (100, 100))
                self.assertEqual(rect.size, image.get_size())

    def test_damaged_stolen_police_car_keeps_police_texture_and_lights(self):
        import traffic

        police_texture = pygame.Surface((96, 48), pygame.SRCALPHA)
        police_texture.fill((30, 80, 180))
        civilian_texture = pygame.Surface((96, 48), pygame.SRCALPHA)
        civilian_texture.fill((180, 30, 30))
        car = engine.Car(100, 100)
        car.is_police = True
        car.original_image = civilian_texture
        car.image = civilian_texture
        car.damage_visual_stage = 1
        car.damage_zones["front"] = 20.0
        screen = pygame.Surface((200, 200))

        traffic.image_cache.pop(("player", "police", "sport", 0), None)
        with (
            patch("traffic.get_police_car_image", return_value=police_texture),
            patch("pygame.time.get_ticks", return_value=0),
        ):
            image, key = traffic._car_image(car)
            self.assertEqual(key[1], "police")
            self.assertEqual(image.get_at((48, 24))[:3], (30, 80, 180))
            car.draw(screen, 0, 0)

        self.assertEqual(screen.get_at((105, 120))[:3], (30, 80, 180))
        self.assertEqual(screen.get_at((100, 99))[:3], (255, 45, 35))
        self.assertEqual(screen.get_at((100, 91))[:3], (40, 100, 255))

    def test_damaged_car_keeps_original_sprite_pixels_on_all_edges(self):
        import traffic

        image = pygame.Surface((96, 48), pygame.SRCALPHA)
        pygame.draw.rect(image, (180, 90, 40, 255), (12, 8, 72, 32))
        edge_pixels = {
            "front": (12, 24),
            "rear": (83, 24),
            "left": (48, 8),
            "right": (48, 39),
        }
        with patch("traffic._car_image", return_value=(image, ("test", 0))):
            for zone, edge_pixel in edge_pixels.items():
                with self.subTest(zone=zone):
                    car = engine.Car(100, 100)
                    car.damage_zones[zone] = 20.0
                    car.damage_visual_stage = 4
                    screen = pygame.Surface((200, 200), pygame.SRCALPHA)
                    car.draw(screen, 0, 0)
                    sprite_rect = image.get_rect(center=car.pos)
                    screen_pixel = (
                        sprite_rect.left + edge_pixel[0],
                        sprite_rect.top + edge_pixel[1],
                    )
                    self.assertEqual(
                        screen.get_at(screen_pixel), image.get_at(edge_pixel)
                    )

    def test_vehicle_profiles_and_mass_change_acceleration(self):
        self.assertTrue(engine.Car.PHYSICS_PROFILES)
        for profile in engine.Car.PHYSICS_PROFILES.values():
            self.assertGreater(profile["mass"], 0)
            self.assertIn(profile["drive_type"], ("FWD", "RWD", "AWD"))
            self.assertIsInstance(profile["has_abs"], bool)

        sport = engine.Car(0, 0)
        heavy = engine.Car(0, 0)
        heavy.apply_vehicle_profile("heavy")
        for _ in range(60):
            sport.update(_keys(w=True), None, True)
            heavy.update(_keys(w=True), None, True)
        self.assertGreater(sport.speed, heavy.speed)

    def test_automatic_shift_cuts_torque_and_sets_engine_gear(self):
        car = engine.Car(0, 0)
        car.speed = 3.6
        speed_before_shift = car.speed
        car.update(_keys(w=True), None, True)
        self.assertEqual(car.current_gear, 2)
        self.assertGreater(car._gear_shift_timer, 0.0)
        self.assertLessEqual(car.speed, speed_before_shift)

    def test_suspension_pitch_tracks_acceleration_and_braking(self):
        accelerating = engine.Car(0, 0)
        braking = engine.Car(0, 0)
        braking.speed = 8.0
        braking.motion_velocity.update(-8.0, 0.0)
        accelerating.update(_keys(w=True), None, True)
        braking.update(_keys(s=True), None, True)
        self.assertLess(accelerating.suspension_pitch, 0.0)
        self.assertGreater(braking.suspension_pitch, 0.0)

    def test_non_abs_braking_locks_wheels_and_emits_skids_and_smoke(self):
        car = engine.Car(0, 0)
        car.apply_vehicle_profile("heavy")
        car.speed = 10.0
        car.motion_velocity.update(-10.0, 0.0)
        with patch("engine.random.random", return_value=0.0):
            car.update(_keys(s=True), None, True)
        self.assertTrue(car.wheels_locked)
        self.assertTrue(car.skid_marks)
        self.assertTrue(car.smoke_particles)

    def test_awd_has_the_best_low_grip_launch(self):
        launch_speeds = {}
        for drive_type in ("FWD", "RWD", "AWD"):
            car = engine.Car(0, 0)
            car.drive_type = drive_type
            car.mass = 1500.0
            car.acceleration_factor = 1.0
            car._accelerate_forward(1.0, traction=0.32)
            launch_speeds[drive_type] = car.speed
        self.assertGreater(launch_speeds["AWD"], launch_speeds["FWD"])
        self.assertGreater(launch_speeds["FWD"], launch_speeds["RWD"])

    def test_side_collision_creates_a_persistent_steering_pull(self):
        car = engine.Car(0, 0)
        car.speed = 5.0
        car.motion_velocity.update(-5.0, 0.0)
        car._damage_vehicle(pygame.Vector2(0.0, -5.0))
        car.update(self.idle, None, True)
        self.assertNotEqual(car._damage_steer_bias, 0.0)
        self.assertNotEqual(car.angle, 0.0)

    def test_front_impact_breaks_a_headlight_and_places_smoke_at_the_hood(self):
        car = engine.Car(100, 100)
        car._damage_vehicle(pygame.Vector2(-10.0, 0.0))
        self.assertTrue(car.broken_headlights)
        car.create_smoke_particle("front")
        smoke = car.smoke_particles[-1]
        self.assertLess(smoke[0], car.pos.x - 30.0)

    def test_turn_signals_clear_after_steering_and_low_health_enables_hazards(self):
        car = engine.Car(100, 100)
        car.update(_keys(a=True), None, True)
        self.assertEqual(car.turn_signal_side, -1)
        for _ in range(30):
            car.update(self.idle, None, True)
        self.assertEqual(car.turn_signal_side, 0)

        car.health = car.max_health * 0.24
        screen = pygame.Surface((200, 200))
        with patch("pygame.time.get_ticks", return_value=0):
            car.draw(screen, 0, 0)
        self.assertEqual(screen.get_at((61, 87))[:3], (255, 155, 25))
        self.assertEqual(screen.get_at((61, 113))[:3], (255, 155, 25))

    def test_static_impact_damages_vehicle_but_has_no_fine_or_wanted_level(self):
        car = engine.Car(100, 100)
        car.angle = 180
        car.speed = 5.0
        car.motion_velocity.update(5.0, 0.0)
        health = car.health
        wall = _wall_mask((138, 50, 20, 100))
        car.update(self.idle, wall, True)

        self.assertEqual(car.collision_type, "static")
        self.assertLess(car.health, health)
        self.assertLess(car.damage_zones["front"], 100.0)
        wanted = engine.WantedLevel()
        self.assertFalse(engine._apply_collision_penalty(wanted, car))
        self.assertEqual((wanted.level, wanted.fines), (0, 0))

    def test_blood_decal_grows_tracks_drag_fades_and_uses_world_layer(self):
        source = engine.FleeingDriver((100, 100), (90, 100))
        source.take_damage(5.0, impact_vector=pygame.Vector2(1, 0))
        self.assertIsNotNone(source.blood_event)
        source.blood_event = None
        decal = engine.BloodDecal(
            source.pos, pygame.Vector2(1, 0), source=source
        )
        layer = pygame.Surface((240, 240), pygame.SRCALPHA)
        decal.draw(layer, 0, 0)
        initial_coverage = pygame.mask.from_surface(layer).count()

        source.pos.update(130, 100)
        decal.update(1.0)
        self.assertAlmostEqual(decal.drag_distance, 30.0)
        self.assertEqual(len(decal.drag_points), 2)

        layer.fill((0, 0, 0, 0))
        decal.age = decal.GROWTH_TIME
        decal.draw(layer, 0, 0)
        grown_coverage = pygame.mask.from_surface(layer).count()
        self.assertGreater(grown_coverage, initial_coverage)
        self.assertLess(engine.RenderLayer.DECALS, engine.RenderLayer.WORLD)

        decal.age = decal.LIFETIME - 1
        self.assertFalse(decal.update(1.0))

    def test_vehicle_and_pedestrian_impacts_trigger_penalties_once(self):
        import traffic
        from types import SimpleNamespace

        car = engine.Car(100, 100)
        car.angle = 180
        car.speed = 5.0
        car.motion_velocity.update(5.0, 0.0)
        vehicle = traffic.TrafficCar("A", 905)
        vehicle.pos.update(170, 100)
        vehicle.angle = 180
        vehicle.image = traffic.get_rotated_resources(vehicle.angle)
        wanted = engine.WantedLevel()

        car.update(self.idle, None, True, [vehicle])
        self.assertEqual(car.collision_type, "vehicle")
        with patch("engine.random.randint", return_value=225):
            self.assertTrue(engine._apply_collision_penalty(wanted, car, witnessed=True))
        self.assertEqual((wanted.level, wanted.fines), (0, 225))
        self.assertFalse(engine._apply_collision_penalty(wanted, car))

        pedestrian = SimpleNamespace(
            pos=pygame.Vector2(150, 100),
            is_alive=True,
            is_pedestrian=True,
            collision_radius=9,
        )
        car.pos.update(100, 100)
        car.speed = 5.0
        car.motion_velocity.update(5.0, 0.0)
        car._collision_entity = None
        car.update(self.idle, None, True, pedestrians=[pedestrian])
        self.assertEqual(car.collision_type, "pedestrian")
        self.assertTrue(engine._apply_collision_penalty(wanted, car))
        self.assertEqual((wanted.level, wanted.fines), (3, 225))

    def test_pair_collision_damage_has_a_point_seven_second_cooldown(self):
        import traffic

        car = engine.Car(100, 100)
        police = traffic.TrafficCar("A", 777)
        police.is_police = True
        pair_key = tuple(sorted((id(car), id(police))))
        getattr(traffic, "_vehicle_pair_damage_until", {}).pop(pair_key, None)
        now = [10.0]
        health_after_first = None

        with patch("traffic.time.monotonic", side_effect=lambda: now[0]):
            for elapsed in (0.0, 0.69, 0.71):
                now[0] = 10.0 + elapsed
                car.motion_velocity.update(-5.0, 0.0)
                police.motion_velocity.update(0.0, 0.0)
                traffic._apply_vehicle_impulse(
                    car, police, pygame.Vector2(1, 0), frame_scale=1.0
                )
                if health_after_first is None:
                    health_after_first = car.health
                elif elapsed < 0.7:
                    self.assertEqual(car.health, health_after_first)
                else:
                    self.assertLess(car.health, health_after_first)

    def test_rear_and_police_collision_damage_are_reduced(self):
        import traffic
        from types import SimpleNamespace

        front = engine.Car(0, 0)
        rear = engine.Car(0, 0)
        police_hit = engine.Car(0, 0)
        front._damage_vehicle(pygame.Vector2(-10, 0))
        rear._damage_vehicle(pygame.Vector2(10, 0))
        police_hit._damage_vehicle(
            pygame.Vector2(-10, 0), SimpleNamespace(mass=1950, is_police=True)
        )

        front_damage = front.max_health - front.health
        rear_damage = rear.max_health - rear.health
        police_damage = police_hit.max_health - police_hit.health
        self.assertLessEqual(rear_damage, front_damage * 0.5)
        self.assertLessEqual(police_damage, front_damage * 0.5)

    def test_unwitnessed_vehicle_collision_has_no_administrative_fine(self):
        from types import SimpleNamespace

        car = SimpleNamespace(
            collision_fine_pending=True,
            collision_type="vehicle",
            collision_entity=SimpleNamespace(is_police=False),
        )
        wanted = engine.WantedLevel()
        self.assertFalse(engine._apply_collision_penalty(wanted, car))
        self.assertEqual((wanted.level, wanted.fines), (0, 0))

    def test_police_vehicle_collision_starts_two_star_pursuit(self):
        import traffic
        from types import SimpleNamespace

        car = SimpleNamespace(
            collision_fine_pending=True,
            collision_type="vehicle",
            collision_entity=traffic.PoliceTrafficCar("A", 920),
        )
        wanted = engine.WantedLevel()
        self.assertTrue(engine._apply_collision_penalty(wanted, car))
        self.assertEqual((wanted.level, wanted.fines), (2, 0))

    def test_throttle_accelerates_up_to_max_speed(self):
        car = engine.Car(0, 0)
        for _ in range(600):
            car.update(_keys(w=True), None, True)
        self.assertGreater(car.speed, 0.0)
        self.assertLessEqual(car.speed, car.max_speed)
        self.assertGreater(car.pos.length(), 0.0)

    def test_rain_reduces_acceleration(self):
        dry = engine.Car(0, 0)
        wet = engine.Car(0, 0)
        for _ in range(60):
            dry.update(_keys(w=True), None, True, weather_grip=1.0)
            wet.update(_keys(w=True), None, True, weather_grip=0.68)
        self.assertGreater(wet.speed, 0.0)
        self.assertGreater(dry.speed, wet.speed)

    def test_brake_overrides_throttle(self):
        car = engine.Car(0, 0)
        car.speed = 5.0
        car.update(_keys(w=True, s=True), None, True)
        self.assertLess(car.speed, 5.0)
        self.assertTrue(car.is_braking)

        parked = engine.Car(0, 0)
        parked.update(_keys(w=True, s=True), None, True)
        self.assertEqual(parked.speed, 0.0)

    def test_handbrake_outbrakes_service_brake_and_throttle(self):
        handbrake = engine.Car(0, 0)
        service = engine.Car(0, 0)
        handbrake.speed = 6.0
        service.speed = 6.0
        handbrake.update(_keys(w=True, space=True), None, True)
        service.update(_keys(w=True, s=True), None, True)
        self.assertLess(handbrake.speed, service.speed)
        self.assertTrue(handbrake.is_braking)

    def test_reverse_is_capped_and_slippery_roads_slow_it(self):
        dry = engine.Car(0, 0)
        wet = engine.Car(0, 0)
        for _ in range(60):
            dry.update(_keys(s=True), None, True, weather_grip=1.0)
            wet.update(_keys(s=True), None, True, weather_grip=0.68)
        self.assertLess(dry.speed, 0.0)
        self.assertGreaterEqual(dry.speed, -dry.max_speed * 0.5 - 1e-9)
        self.assertLess(abs(wet.speed), abs(dry.speed))

    def test_steering_input_settles_gradually(self):
        car = engine.Car(0, 0)
        car.speed = 3.0
        turning = _keys(a=True)
        car.update(turning, None, True)
        first = car.steer_input
        self.assertGreater(first, 0.0)
        self.assertLess(first, 1.0)
        for _ in range(20):
            car.update(turning, None, True)
        self.assertGreater(car.steer_input, first)

        angle_before_release = car.angle
        for _ in range(3):
            car.update(self.idle, None, True)
        self.assertGreater(car.angle, angle_before_release)

    def test_high_speed_has_tighter_steering_lock_than_low_speed(self):
        slow = engine.Car(0, 0)
        fast = engine.Car(0, 0)
        turning = _keys(a=True)
        for _ in range(40):
            slow.speed = 1.0
            fast.speed = 10.0
            slow.update(turning, None, True)
            fast.update(turning, None, True)
        self.assertGreater(slow.angle, 0.0)
        self.assertGreater(fast.angle, 0.0)
        self.assertGreater(slow.angle, fast.angle)

    def test_handbrake_turn_at_speed_triggers_drift(self):
        car = engine.Car(0, 0)
        car.speed = 12.0
        car.motion_velocity = pygame.Vector2(-12.0, 0)
        seen = False
        for _ in range(10):
            car.update(_keys(w=True, a=True, space=True), None, True)
            seen = seen or car.is_drifting
        self.assertTrue(seen)

    def test_slow_cornering_is_not_a_drift(self):
        car = engine.Car(0, 0)
        car.speed = 2.0
        for _ in range(10):
            car.update(_keys(w=True, a=True), None, True)
            self.assertFalse(car.is_drifting)

    def test_rain_makes_breaking_traction_easier(self):
        results = []
        for grip in (1.0, 0.68):
            car = engine.Car(0, 0)
            car.speed = 7.0
            car.steer_input = 1.0
            car.motion_velocity = pygame.Vector2(-7.0, 0)
            car.update(_keys(w=True, a=True), None, True, weather_grip=grip)
            results.append(car.is_drifting)
        self.assertFalse(results[0])
        self.assertTrue(results[1])

    def test_low_grip_preserves_more_lateral_momentum(self):
        dry = engine.Car(0, 0)
        wet = engine.Car(0, 0)
        for car in (dry, wet):
            car.speed = 1.0
            car.motion_velocity = pygame.Vector2(-1.0, 3.0)
        dry.update(self.idle, None, True, weather_grip=1.0)
        wet.update(self.idle, None, True, weather_grip=0.3)
        self.assertGreater(abs(wet.motion_velocity.y), abs(dry.motion_velocity.y))

    def test_static_collision_damages_vehicle_without_tunneling_through_wall(self):
        col_mask = _wall_mask((60, 140, 90, 120))
        car = engine.Car(240, 200)
        car.speed = 6.0
        car.motion_velocity = pygame.Vector2(-6.0, 0)
        health = car.health
        for _ in range(60):
            car.update(_keys(w=True), col_mask, True)
        self.assertLess(car.health, health)
        self.assertGreater(car.pos.x, 150)
        self.assertLess(car.motion_velocity.length(), 2.0)

    def test_glancing_impact_slides_along_the_wall(self):
        # Wall occupies x in [60, 180]; the car at x=230 barely clears it.
        col_mask = _wall_mask((60, 0, 120, 600))
        car = engine.Car(230, 300)
        velocity = pygame.Vector2(-20.0, -3.0)
        car.motion_velocity = pygame.Vector2(velocity)
        car._resolve_collision(velocity, pygame.Vector2(-1, 0), None, col_mask)
        self.assertAlmostEqual(car.pos.x, 230.0)
        self.assertAlmostEqual(car.pos.y, 297.0)
        self.assertEqual(car.motion_velocity.x, 0.0)
        self.assertAlmostEqual(car.motion_velocity.y, -3.0)

    def test_hostile_officer_pursuit_routes_around_walls(self):
        wall = _wall_mask((140, 0, 20, 600))
        officer = engine.HostileOfficer((100, 300))
        for _ in range(90):
            officer.update(
                1.0, pygame.Vector2(220, 300), wall, pursue=True
            )
        self.assertLess(officer.pos.x, 140.0)
        self.assertTrue(engine._pedestrian_path_clear(
            (100, 300), (120, 300), wall, officer.collision_radius
        ))
        self.assertFalse(engine._pedestrian_path_clear(
            (100, 300), (160, 300), wall, officer.collision_radius
        ))

    def test_zero_frame_scale_is_stable(self):
        car = engine.Car(0, 0)
        car.speed = 5.0
        car.motion_velocity = pygame.Vector2(-5.0, 0)
        position = pygame.Vector2(car.pos)
        car.update(_keys(w=True), None, True, frame_scale=0)
        self.assertEqual(car.speed, 5.0)
        self.assertEqual(car.pos, position)

    def test_broken_car_ignores_controls(self):
        car = engine.Car(0, 0)
        car.is_broken = True
        car.speed = 5.0
        car.motion_velocity = pygame.Vector2(-5.0, 0)
        car.update(_keys(w=True, a=True), None, True)
        self.assertLess(car.speed, 5.0)

    def test_braking_leaves_skid_marks(self):
        car = engine.Car(0, 0)
        car.speed = 5.0
        car.motion_velocity = pygame.Vector2(-5.0, 0)
        car.update(_keys(s=True), None, True)
        self.assertTrue(car.skid_marks)


class CollisionObstacleTests(unittest.TestCase):
    def test_parked_cars_are_solid_obstacles(self):
        current = engine.Car(0, 0)
        parked = engine.Car(200, 0)
        npc = engine.Car(400, 0)
        obstacles = engine.collision_obstacles([npc], [parked], current)
        self.assertIn(parked, obstacles)
        self.assertIn(npc, obstacles)
        self.assertNotIn(current, obstacles)

    def test_dead_and_current_cars_are_excluded(self):
        current = engine.Car(0, 0)
        dead = engine.Car(100, 0)
        dead.is_alive = False
        parked = engine.Car(200, 0)
        obstacles = engine.collision_obstacles([dead], [current, parked], current)
        self.assertEqual(obstacles, [parked])


if __name__ == "__main__":
    unittest.main()
