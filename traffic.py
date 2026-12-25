"""Runtime road traffic and police behavior.

The traffic module keeps its own light-weight vehicle physics: every NPC car
accelerates, brakes and steers towards its next route node while respecting the
visible car silhouette and the world collision mask.  The module intentionally
depends only on pygame vectors so it can be exercised head-less in tests.
"""

import math
import os
import random
import time
from typing import Optional

import pygame
import constants as _constants


ROOT = os.path.dirname(os.path.abspath(__file__))
image_cache: dict[tuple[object, ...], pygame.Surface] = {}
mask_cache: dict[tuple[object, ...], pygame.Mask] = {}
world_collision_cache: dict[int, tuple[pygame.Surface, pygame.Mask]] = {}
base_traffic_img: Optional[pygame.Surface] = None
base_police_img: Optional[pygame.Surface] = None
beep_sound: Optional[pygame.mixer.Sound] = None
_npc_volume = 1.0
_vehicle_pair_damage_until: dict[tuple[int, int], float] = {}
_PAIR_DAMAGE_COOLDOWN_SECONDS = 0.7
_PAIR_DAMAGE_COOLDOWN_FRAMES = _PAIR_DAMAGE_COOLDOWN_SECONDS * 60.0

# The player HUD renders ``speed * 8`` as km/h, so use the same scale for the
# NPC speed limits.  Keeping one conversion factor makes traffic speeds
# comparable with the player's (max ~130 km/h) instead of being magic numbers.
KMH_PER_PX_PER_FRAME = 8.0

# Traction is shared by all traffic cars.  The game loop may lower it through
# ``set_weather_grip``; individual vehicles may also expose a ``grip``
# attribute.  The most restrictive value always wins.
_weather_grip = 1.0
MIN_GRIP = 0.15

# Acceleration bands, expressed in km/h gained per frame.  A loaded sedan
# accelerates briskly in town and keeps pulling, but noticeably less, at
# motorway speeds.  Police cars use the same bands with a higher top speed.
_ACCEL_BANDS = ((40.0, 0.90), (80.0, 0.45), (float("inf"), 0.22))
_BRAKE_KMH_PER_FRAME = 1.8
_EMERGENCY_BRAKE_KMH_PER_FRAME = 3.4

# Steering and obstacle-probe tuning.
_MIN_TURN_RATE = 0.8
_PROBE_STEP = 16.0
_AVOID_ANGLE = 28.0
_NODE_APPROACH_RADIUS = 140.0
_TURN_START_DEGREES = 22.0
SENSOR_LAYOUT = (
    (0.0, 110.0),
    (-22.0, 110.0),
    (22.0, 110.0),
    (-90.0, 45.0),
    (90.0, 45.0),
    (180.0, 65.0),
    (-155.0, 65.0),
    (155.0, 65.0),
)


TRAFFIC_NODES = _constants.TRAFFIC_NODES


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------


def _clamp(value, low, high):
    return max(low, min(high, value))


def _approach(current, target, max_delta):
    """Move ``current`` toward ``target`` by at most ``max_delta``."""
    if current < target:
        return min(current + max_delta, target)
    if current > target:
        return max(current - max_delta, target)
    return current


def _angle_delta(target_angle, angle):
    """Shortest signed rotation from ``angle`` to ``target_angle``."""
    return (target_angle - angle + 180) % 360 - 180


def _blend_angles(first, second, weight):
    return first + _angle_delta(second, first) * _clamp(weight, 0.0, 1.0)


def _kmh_to_speed(kmh):
    return float(kmh) / KMH_PER_PX_PER_FRAME


def _speed_to_kmh(speed):
    return abs(float(speed)) * KMH_PER_PX_PER_FRAME


def set_weather_grip(value):
    """Scale acceleration, braking and steering for rain/ice/snow (0..1)."""
    global _weather_grip
    _weather_grip = _clamp(float(value), MIN_GRIP, 1.0)


def get_weather_grip():
    return _weather_grip


def _resolve_grip(car, weather_grip=None, traffic_state=None):
    """Combine the global, per-frame and per-car grip limits."""
    grip = get_weather_grip()
    # ``traffic_state`` used to be a plain "RED"/"GREEN" string from the game;
    # accept a mapping too so callers can forward weather information directly.
    if isinstance(traffic_state, dict):
        candidate = traffic_state.get("weather_grip", traffic_state.get("grip"))
        if candidate is not None:
            grip = min(grip, float(candidate))
    if weather_grip is not None:
        grip = min(grip, float(weather_grip))
    car_grip = getattr(car, "grip", 1.0)
    try:
        grip = min(grip, float(car_grip))
    except (TypeError, ValueError):
        pass
    return _clamp(grip, MIN_GRIP, 1.0)


def _accel_rate(speed, grip, car=None):
    kmh = _speed_to_kmh(speed)
    for limit, rate in _ACCEL_BANDS:
        if kmh < limit:
            break
    traction = 0.30 + 0.70 * grip
    mass = max(500.0, float(getattr(car, "mass", 1700.0)))
    mass_factor = max(0.72, min(1.16, (1700.0 / mass) ** 0.38))
    traction_factor = float(getattr(car, "acceleration_factor", 1.0))
    if getattr(car, "drive_type", None) == "AWD":
        traction = min(1.0, traction * 1.12)
    elif getattr(car, "drive_type", None) == "RWD":
        traction *= 0.94
    return _kmh_to_speed(rate) * traction * mass_factor * traction_factor


def _brake_rate(speed, grip, emergency=False, car=None):
    rate = _EMERGENCY_BRAKE_KMH_PER_FRAME if emergency else _BRAKE_KMH_PER_FRAME
    traction = 0.35 + 0.65 * grip
    mass = max(500.0, float(getattr(car, "mass", 1700.0)))
    mass_factor = max(0.68, min(1.15, (1700.0 / mass) ** 0.24))
    brake_factor = float(getattr(car, "braking_factor", 1.0))
    return _kmh_to_speed(rate) * traction * mass_factor * brake_factor


def _control_speed(current, target, grip, frame_scale, emergency=False, car=None):
    """Smoothly accelerate/brake ``current`` toward ``target``.

    ``frame_scale`` is the number of simulated frames for this tick (the game
    passes ~1.0 normally).  Integrating with it keeps behaviour stable when the
    frame rate fluctuates.
    """
    target = max(0.0, float(target))
    if current < target:
        return min(target, current + _accel_rate(current, grip, car) * frame_scale)
    rate = _brake_rate(current, grip, emergency, car)
    return max(target, current - rate * frame_scale)


def _effective_turn_rate(car, grip, base=None):
    """Steering authority falls with speed and with low road grip."""
    if base is None:
        base = getattr(car, "rotation_speed", 4.0)
    speed_factor = 1.0 / (1.0 + _speed_to_kmh(getattr(car, "current_speed", 0.0)) / 90.0)
    return max(_MIN_TURN_RATE, float(base) * speed_factor * (0.45 + 0.55 * grip))


def _lookahead_distance(speed, grip):
    """How far ahead an NPC watches the road (longer when slippery)."""
    return _clamp(28.0 + _speed_to_kmh(speed) + (1.0 - grip) * 35.0, 34.0, 150.0)


# ---------------------------------------------------------------------------
# Assets and collision silhouettes
# ---------------------------------------------------------------------------


def _load_car_image(path, fallback_color):
    try:
        return pygame.transform.scale(
            pygame.image.load(os.path.join(ROOT, path)).convert_alpha(), (96, 39)
        )
    except (pygame.error, FileNotFoundError):
        surface = pygame.Surface((96, 39), pygame.SRCALPHA)
        surface.fill(fallback_color)
        return surface


def get_rotated_resources(angle: float) -> pygame.Surface:
    global base_traffic_img
    angle_int = int(angle % 360)
    key = ("traffic", angle_int)
    if key not in image_cache:
        if base_traffic_img is None:
            base_traffic_img = _load_car_image(
                os.path.join("cars", "ntk", "ntk-2107_classic.png"), (200, 50, 50)
            )
        image_cache[key] = pygame.transform.rotate(base_traffic_img, -angle_int)
    return image_cache[key]


def get_traffic_car_image() -> Optional[pygame.Surface]:
    global base_traffic_img
    if base_traffic_img is None:
        base_traffic_img = _load_car_image(
            os.path.join("cars", "ntk", "ntk-2107_classic.png"), (200, 50, 50)
        )
    return base_traffic_img


def get_rotated_police_resources(angle: float) -> pygame.Surface:
    global base_police_img
    angle_int = int(angle % 360)
    key = ("police", angle_int)
    if key not in image_cache:
        if base_police_img is None:
            base_police_img = _load_car_image(
                os.path.join("cars", "tornado", "tornado_2025_police.png"), (255, 140, 0)
            )
        image_cache[key] = pygame.transform.rotate(base_police_img, -angle_int)
    return image_cache[key]


def get_police_car_image() -> Optional[pygame.Surface]:
    global base_police_img
    if base_police_img is None:
        base_police_img = _load_car_image(
            os.path.join("cars", "tornado", "tornado_2025_police.png"),
            (255, 140, 0),
        )
    return base_police_img


def configure_audio(settings):
    global _npc_volume
    try:
        volume = int(settings.get("npc_volume", 100))
    except (TypeError, ValueError):
        volume = 100
    _npc_volume = max(0, min(100, volume)) / 100


def _car_image(car):
    if hasattr(car, "target_node") and getattr(car, "is_police", False):
        return get_rotated_police_resources(car.angle), ("police", int(car.angle % 360))
    elif hasattr(car, "target_node"):
        return get_rotated_resources(car.angle), ("traffic", int(car.angle % 360))
    else:
        is_police = bool(getattr(car, "is_police", False))
        image = (
            get_police_car_image()
            if is_police
            else getattr(car, "original_image", None)
        )
        if not isinstance(image, pygame.Surface):
            image = getattr(car, "image", None)
        if not isinstance(image, pygame.Surface):
            image = pygame.Surface((96, 48), pygame.SRCALPHA)
        angle = int(getattr(car, "angle", 0) % 360)
        vehicle_class = getattr(car, "vehicle_class", "sport")
        key = ("player", "police" if is_police else id(image), vehicle_class, angle)
        if key not in image_cache:
            # The player car's draw method rotates by +angle; use that exact
            # transform so the collision mask follows the visible texture.
            image_cache[key] = pygame.transform.rotate(image, angle)
        return image_cache[key], key


def _rotated_car_rect(car, center):
    image, _ = _car_image(car)
    return image.get_rect(center=(round(center.x), round(center.y)))


def _vehicle_mask(car):
    image, key = _car_image(car)
    mask = mask_cache.get(key)
    if mask is None:
        mask = pygame.mask.from_surface(image)
        mask_cache[key] = mask
    return mask


def _build_obstacle_mask(col_mask):
    # The collision map uses red for walls and near-black for solid blocks.
    dark_blocks = pygame.mask.from_threshold(
        col_mask, (0, 0, 0), (49, 49, 49, 255)
    )
    red_walls = pygame.mask.from_threshold(
        col_mask, (228, 24, 24), (28, 25, 25, 255)
    )
    dark_blocks.draw(red_walls, (0, 0))
    canonical_walls = pygame.mask.from_threshold(
        col_mask, _constants.C_WALL, (1, 1, 1, 255)
    )
    dark_blocks.draw(canonical_walls, (0, 0))
    # Ignore 1-pixel-thin road dashes/lines via 2x2 morphological opening.
    wide_h = dark_blocks.overlap_mask(dark_blocks, (-1, 0))
    wide_2x2 = wide_h.overlap_mask(wide_h, (0, -1))
    opened = pygame.mask.Mask(dark_blocks.get_size())
    opened.draw(wide_2x2, (0, 0))
    opened.draw(wide_2x2, (1, 0))
    opened.draw(wide_2x2, (0, 1))
    opened.draw(wide_2x2, (1, 1))
    return opened


def _world_obstacle_mask(col_mask):
    """Build a reusable obstacle mask from the map's red walls and dark blocks."""
    cache_key = id(col_mask)
    cached = world_collision_cache.get(cache_key)
    if cached is not None and cached[0] is col_mask:
        return cached[1]
    obstacle_mask = _build_obstacle_mask(col_mask)
    world_collision_cache[cache_key] = (col_mask, obstacle_mask)
    return obstacle_mask


def prepare_collision_mask(col_mask, source_mask=None):
    """Warm the world silhouette mask during asset loading."""
    cache_key = id(col_mask)
    source = source_mask if source_mask is not None else col_mask
    obstacle_mask = _build_obstacle_mask(source)
    if obstacle_mask.get_size() != col_mask.get_size():
        obstacle_mask = obstacle_mask.scale(col_mask.get_size())
    world_collision_cache[cache_key] = (col_mask, obstacle_mask)


def _base_vehicle_size(car):
    if getattr(car, "is_police", False) or hasattr(car, "target_node"):
        return 96, 39
    image = getattr(car, "original_image", None) or getattr(car, "image", None)
    return image.get_size() if isinstance(image, pygame.Surface) else (96, 48)


def _safe_stopping_distance(first_car, second_car):
    return _vehicle_extent(first_car, first_car.angle) + _vehicle_extent(
        second_car, first_car.angle
    )


def _vehicle_extent(car, heading, *, lateral=False):
    width, height = _base_vehicle_size(car)
    relative = math.radians(float(getattr(car, "angle", heading)) - heading)
    along = abs(math.cos(relative)) * width / 2 + abs(math.sin(relative)) * height / 2
    across = abs(math.sin(relative)) * width / 2 + abs(math.cos(relative)) * height / 2
    return across if lateral else along


def _pedestrian_overlap(car, car_mask, car_rect, pedestrian):
    position = getattr(pedestrian, "pos", None)
    if position is None:
        return False
    radius = max(1, int(getattr(pedestrian, "collision_radius", 9)))
    center = pygame.Vector2(position)
    samples = [(0, 0)]
    samples.extend(
        (round(math.cos(index * math.tau / 8) * radius),
         round(math.sin(index * math.tau / 8) * radius))
        for index in range(8)
    )
    for dx, dy in samples:
        x = round(center.x) + dx - car_rect.left
        y = round(center.y) + dy - car_rect.top
        if 0 <= x < car_mask.get_size()[0] and 0 <= y < car_mask.get_size()[1]:
            if car_mask.get_at((x, y)):
                return True
    return False


def _out_of_bounds_overlap(car_mask, rect, mask_w, mask_h):
    """Return True only if actual car silhouette pixels lie outside map bounds."""
    if rect.left >= 0 and rect.top >= 0 and rect.right <= mask_w and rect.bottom <= mask_h:
        return False
    w, h = car_mask.get_size()
    x0 = max(0, -rect.left)
    y0 = max(0, -rect.top)
    x1 = min(w, mask_w - rect.left)
    y1 = min(h, mask_h - rect.top)
    if x1 <= x0 or y1 <= y0:
        return car_mask.count() > 0
    in_bounds = pygame.Mask((x1 - x0, y1 - y0), fill=True)
    inside_count = car_mask.overlap_area(in_bounds, (x0, y0))
    return inside_count < car_mask.count()


def _collision_at_position(car, position, other_cars, col_mask, pedestrians=()):
    candidate_rect = _rotated_car_rect(car, position)
    candidate_mask = _vehicle_mask(car)

    for other in other_cars or ():
        if other is car or not getattr(other, "is_alive", True):
            continue
        other_pos = getattr(other, "pos", None)
        if other_pos is None:
            continue
        other_rect = _rotated_car_rect(other, other_pos)
        if not candidate_rect.colliderect(other_rect):
            continue
        offset = (other_rect.left - candidate_rect.left, other_rect.top - candidate_rect.top)
        if candidate_mask.overlap(_vehicle_mask(other), offset) is not None:
            return "vehicle", other

    for pedestrian in pedestrians or ():
        if (
            pedestrian is not None
            and getattr(pedestrian, "is_alive", True)
            and _pedestrian_overlap(car, candidate_mask, candidate_rect, pedestrian)
        ):
            return "pedestrian", pedestrian

    if col_mask is None:
        return None, None
    obstacle_mask = _world_obstacle_mask(col_mask)
    mask_w, mask_h = obstacle_mask.get_size()
    if _out_of_bounds_overlap(candidate_mask, candidate_rect, mask_w, mask_h):
        return "static", None
    overlap = candidate_mask.overlap_area(
        obstacle_mask, (-candidate_rect.left, -candidate_rect.top)
    )
    return ("static", None) if overlap > 0 else (None, None)


def _static_overlap_area(car, position, col_mask):
    if col_mask is None:
        return 0
    obstacle_mask = _world_obstacle_mask(col_mask)
    rect = _rotated_car_rect(car, position)
    car_mask = _vehicle_mask(car)
    mask_w, mask_h = obstacle_mask.get_size()
    if _out_of_bounds_overlap(car_mask, rect, mask_w, mask_h):
        return None
    return car_mask.overlap_area(
        obstacle_mask, (-rect.left, -rect.top)
    )


def collision_at(car, position, other_cars, col_mask=None, pedestrians=()):
    """Return the first collision type and entity along a proposed movement."""
    start = pygame.Vector2(car.pos)
    destination = pygame.Vector2(position)
    movement = destination - start
    steps = max(1, math.ceil(movement.length() / 6.0))
    for step in range(1, steps + 1):
        candidate = start + movement * (step / steps)
        collision_type, entity = _collision_at_position(
            car, candidate, other_cars, col_mask, pedestrians
        )
        if collision_type is not None:
            return collision_type, entity
    return None, None


def _car_velocity(car):
    velocity = getattr(car, "motion_velocity", None)
    if velocity is not None:
        return pygame.Vector2(velocity)
    return _forward(float(getattr(car, "angle", 0))) * float(
        getattr(car, "current_speed", getattr(car, "speed", 0.0))
    )


def _set_car_velocity(car, velocity):
    forward = _forward(float(getattr(car, "angle", 0)))
    if hasattr(car, "motion_velocity"):
        car.motion_velocity = pygame.Vector2(velocity)
    longitudinal = pygame.Vector2(velocity).dot(forward)
    if hasattr(car, "current_speed"):
        car.current_speed = longitudinal
    car.speed = longitudinal


def _apply_vehicle_impulse(first, second, normal, frame_scale=1.0):
    normal = pygame.Vector2(normal)
    if normal.length_squared() <= 1e-8:
        normal = _forward(float(getattr(first, "angle", 0)))
    normal.normalize_ip()
    first_velocity = _car_velocity(first)
    second_velocity = _car_velocity(second)
    relative_normal_speed = (first_velocity - second_velocity).dot(normal)
    if relative_normal_speed >= 0.0:
        return False
    first_mass = max(700.0, float(getattr(first, "mass", 1500.0)))
    second_mass = max(700.0, float(getattr(second, "mass", 1500.0)))
    impulse = -(1.0 + 0.28) * relative_normal_speed / (
        1.0 / first_mass + 1.0 / second_mass
    )
    _set_car_velocity(
        first, first_velocity + normal * (impulse / first_mass)
    )
    _set_car_velocity(
        second, second_velocity - normal * (impulse / second_mass)
    )
    impact_speed = -relative_normal_speed
    if impact_speed > 1.5:
        now = time.monotonic()
        expired_pairs = [
            pair for pair, deadline in _vehicle_pair_damage_until.items()
            if deadline <= now
        ]
        for pair in expired_pairs:
            del _vehicle_pair_damage_until[pair]
        pair_key = tuple(sorted((id(first), id(second))))
        if _vehicle_pair_damage_until.get(pair_key, 0.0) <= now:
            _vehicle_pair_damage_until[pair_key] = (
                now + _PAIR_DAMAGE_COOLDOWN_SECONDS
            )
            for car, other in ((first, second), (second, first)):
                car._collision_damage_cooldown = max(
                    getattr(car, "_collision_damage_cooldown", 0.0),
                    _PAIR_DAMAGE_COOLDOWN_FRAMES,
                )
                if hasattr(car, "collision_fine_pending"):
                    car.collision_type = "vehicle"
                    car.collision_entity = other
                    car.collision_fine_pending = True
                    car._pending_vehicle_contact = other
                    car.just_hit = True
                impact_vector = (
                    -normal if car is first else normal
                ) * impact_speed
                if hasattr(car, "_damage_vehicle"):
                    car._damage_vehicle(impact_vector, other)
                elif hasattr(car, "register_collision"):
                    car.register_collision(
                        impact_speed, frame_scale, apply_recoil=False
                    )
    return True


def resolve_vehicle_contacts(cars, col_mask=None, frame_scale=1.0):
    """Separate overlapping vehicle silhouettes and exchange collision impulses."""
    contacts = []
    vehicles = [
        car for car in cars
        if car is not None and getattr(car, "is_alive", True)
        and getattr(car, "pos", None) is not None
    ]
    for first_index, first in enumerate(vehicles):
        first_rect = _rotated_car_rect(first, first.pos)
        first_mask = _vehicle_mask(first)
        for second in vehicles[first_index + 1:]:
            if (pygame.Vector2(first.pos) - second.pos).length_squared() > 250 ** 2:
                continue
            second_rect = _rotated_car_rect(second, second.pos)
            if not first_rect.colliderect(second_rect):
                continue
            second_mask = _vehicle_mask(second)
            offset = (
                second_rect.left - first_rect.left,
                second_rect.top - first_rect.top,
            )
            if first_mask.overlap(second_mask, offset) is None:
                continue

            normal = pygame.Vector2(first.pos) - pygame.Vector2(second.pos)
            if normal.length_squared() <= 1e-8:
                normal = _car_velocity(first) - _car_velocity(second)
            if normal.length_squared() <= 1e-8:
                normal = _forward(float(getattr(first, "angle", 0)))
            normal.normalize_ip()
            overlap_depth = 2.0
            for distance in range(2, 122, 2):
                candidate = pygame.Vector2(first.pos) + normal * distance
                candidate_rect = _rotated_car_rect(first, candidate)
                if not candidate_rect.colliderect(second_rect):
                    overlap_depth = float(distance)
                    break
                candidate_offset = (
                    second_rect.left - candidate_rect.left,
                    second_rect.top - candidate_rect.top,
                )
                if first_mask.overlap(second_mask, candidate_offset) is None:
                    overlap_depth = float(distance)
                    break

            if getattr(first, "is_police", False) or getattr(
                second, "is_police", False
            ):
                overlap_depth = min(overlap_depth, 44.0)

            first_inverse = 1.0 / max(700.0, float(getattr(first, "mass", 1500.0)))
            second_inverse = 1.0 / max(700.0, float(getattr(second, "mass", 1500.0)))
            total_inverse = first_inverse + second_inverse
            first_shift = normal * (overlap_depth * first_inverse / total_inverse)
            second_shift = -normal * (overlap_depth * second_inverse / total_inverse)
            others_first = [car for car in vehicles if car is not first and car is not second]
            others_second = [car for car in vehicles if car is not first and car is not second]
            first_target = pygame.Vector2(first.pos) + first_shift
            second_target = pygame.Vector2(second.pos) + second_shift
            first_clear = can_move_to(first, first_target, others_first, col_mask)
            second_clear = can_move_to(second, second_target, others_second, col_mask)
            if first_clear:
                first.pos = first_target
            if second_clear:
                second.pos = second_target
            if not first_clear and second_clear:
                extra = -normal * (overlap_depth - second_shift.length())
                candidate = pygame.Vector2(second.pos) + second_shift + extra
                if can_move_to(second, candidate, others_second, col_mask):
                    second.pos = candidate
            elif first_clear and not second_clear:
                extra = normal * (overlap_depth - first_shift.length())
                candidate = pygame.Vector2(first.pos) + extra
                if can_move_to(first, candidate, others_first, col_mask):
                    first.pos = candidate
            impacted = _apply_vehicle_impulse(first, second, normal, frame_scale)
            contacts.append((first, second, impacted))
    return contacts


def can_move_to(car, position, other_cars, col_mask=None, pedestrians=()):
    """Move only when the visible vehicle silhouette clears cars and map walls."""
    start = pygame.Vector2(car.pos)
    destination = pygame.Vector2(position)
    movement = destination - start
    steps = max(1, math.ceil(movement.length() / 6.0))
    initial_static_overlap = _static_overlap_area(car, start, col_mask)
    if (
        movement.length_squared() == 0
        and (initial_static_overlap is None or initial_static_overlap > 0)
    ):
        return False
    for step in range(1, steps + 1):
        candidate_position = start + movement * (step / steps)
        collision_type, _entity = _collision_at_position(
            car, candidate_position, other_cars, col_mask, pedestrians
        )
        if collision_type == "static" and initial_static_overlap:
            candidate_overlap = _static_overlap_area(car, candidate_position, col_mask)
            if candidate_overlap is not None and candidate_overlap <= initial_static_overlap:
                continue
        if collision_type is not None:
            return False
    return True


def _forward(angle):
    return pygame.Vector2(1, 0).rotate(angle + 180)


def _route_heading(car):
    target = pygame.Vector2(TRAFFIC_NODES[car.target_node]["pos"])
    vector = target - car.pos
    desired_angle = math.degrees(math.atan2(vector.y, vector.x)) + 180
    diff = (desired_angle - car.angle + 180) % 360 - 180
    return vector.length(), diff


# ---------------------------------------------------------------------------
# Traffic physics helpers
# ---------------------------------------------------------------------------


def _collect_obstacles(player_car, other_traffic):
    obstacles = []
    for car in other_traffic or ():
        if car is not None:
            obstacles.append(car)
    if player_car is not None and player_car not in obstacles:
        obstacles.append(player_car)
    return obstacles


def _probe_wall_distance(car, angle, max_distance, col_mask):
    """Distance from ``car`` to the first wall in direction ``angle``.

    Only the world silhouette is tested here; nearby vehicles are handled by
    the (cheaper) forward-gap check, which keeps the per-frame cost bounded.
    """
    if col_mask is None or max_distance <= 0:
        return max_distance
    original_angle = car.angle
    origin = pygame.Vector2(car.pos)
    direction = _forward(angle)
    car.angle = angle
    try:
        distance = _PROBE_STEP
        while distance <= max_distance:
            if not can_move_to(car, origin + direction * distance, (), col_mask):
                return max(0.0, distance - _PROBE_STEP)
            distance += _PROBE_STEP
        return max_distance
    finally:
        car.angle = original_angle


def _vehicle_ahead_gap(car, obstacles, col_mask=None):
    sensors = _traffic_sensors(car, obstacles, col_mask)
    gap = sensors[0]
    return float("inf") if gap >= 110.0 else gap


def _probe_sensor_wall(car, angle, max_distance, col_mask):
    if col_mask is None:
        return max_distance
    obstacle_mask = _world_obstacle_mask(col_mask)
    origin = pygame.Vector2(car.pos)
    direction = _forward(angle)
    side = pygame.Vector2(-direction.y, direction.x)
    mask_width, mask_height = obstacle_mask.get_size()
    for distance in range(8, int(max_distance) + 1, 8):
        for offset in (-12.0, 0.0, 12.0):
            point = origin + direction * distance + side * offset
            x, y = round(point.x), round(point.y)
            if (
                x < 0 or y < 0 or x >= mask_width or y >= mask_height
                or obstacle_mask.get_at((x, y))
            ):
                return max(0.0, distance - 8.0)
    return max_distance


def _traffic_sensors(car, obstacles, col_mask):
    """Return eight nearest obstacle distances, indexed by SENSOR_LAYOUT."""
    origin = pygame.Vector2(car.pos)
    obstacles = [
        other for other in obstacles or ()
        if other is not car and getattr(other, "is_alive", True)
        and getattr(other, "pos", None) is not None
        and (pygame.Vector2(other.pos) - origin).length_squared() <= 250 ** 2
    ]
    cached = getattr(car, "_wall_sensor_cache", None)
    if (cached is None or cached[0] is not col_mask or cached[1] >= 3
            or cached[2].distance_squared_to(origin) > 36
            or abs((car.angle - cached[3] + 180) % 360 - 180) > 2):
        wall_distances = tuple(_probe_sensor_wall(car, car.angle + offset, maximum, col_mask)
                               for offset, maximum in SENSOR_LAYOUT)
        cached = (col_mask, 0, origin, car.angle, wall_distances)
    car._wall_sensor_cache = (cached[0], cached[1] + 1, *cached[2:])
    results = []
    for index, (angle_offset, maximum) in enumerate(SENSOR_LAYOUT):
        angle = car.angle + angle_offset
        direction = _forward(angle)
        side = pygame.Vector2(-direction.y, direction.x)
        distance = cached[4][index]
        for other in obstacles or ():
            if other is car or not getattr(other, "is_alive", True):
                continue
            other_pos = getattr(other, "pos", None)
            if other_pos is None:
                continue
            delta = pygame.Vector2(other_pos) - origin
            along = delta.dot(direction)
            lateral = abs(delta.dot(side))
            own_extent = _vehicle_extent(car, angle)
            other_extent = _vehicle_extent(other, angle, lateral=True)
            if along <= 0 or lateral > own_extent * 0.35 + other_extent:
                continue
            distance = min(distance, max(0.0, along - own_extent - _vehicle_extent(other, angle)))
        results.append(max(0.0, min(maximum, distance)))
    return tuple(results)


def _intersection_nodes():
    incoming = {node: 0 for node in TRAFFIC_NODES}
    for data in TRAFFIC_NODES.values():
        for nxt in data["next"]:
            if nxt in incoming:
                incoming[nxt] += 1
    return {
        node for node, data in TRAFFIC_NODES.items()
        if len(data["next"]) > 1 or incoming.get(node, 0) > 1
    }


_INTERSECTION_NODES = _intersection_nodes()


def _civilian_junction_yield(car, obstacles):
    """Let an occupied junction clear before another civilian enters."""
    if car.target_node not in _INTERSECTION_NODES:
        return False
    center = pygame.Vector2(TRAFFIC_NODES[car.target_node]["pos"])
    distance = car.pos.distance_to(center)
    if distance <= 65 or distance > _constants.NPC_JUNCTION_YIELD_DISTANCE:
        return False
    for other in obstacles:
        if other is car or not getattr(other, "is_alive", True):
            continue
        offset = center - other.pos
        other_distance = offset.length()
        if other_distance <= 80:
            return True
        if other_distance > _constants.NPC_JUNCTION_YIELD_DISTANCE:
            continue
        if getattr(other, "target_node", None) != car.target_node or not other_distance:
            continue
        if _forward(getattr(other, "angle", 0)).dot(offset / other_distance) <= 0.5:
            continue
        if other_distance < distance - 8:
            return True
        if abs(other_distance - distance) <= 8 and getattr(other, "id", -1) < car.id:
            return True
    return False


def _civilian_deadlock_peer(car, obstacles):
    """Find a stationary civilian directly blocking this car."""
    forward = _forward(car.angle)
    candidates = []
    for other in obstacles:
        if (other is car or not isinstance(other, TrafficCar)
                or getattr(other, "is_police", False) or not other.is_alive):
            continue
        offset = other.pos - car.pos
        distance = offset.length()
        if distance > 160 or abs(other.current_speed) > _kmh_to_speed(4):
            continue
        if distance and forward.dot(offset / distance) < 0.55:
            continue
        candidates.append((distance, other.id, other))
    return min(candidates, key=lambda item: (item[0], item[1]))[2] if candidates else None


def _junction_blocked(car, obstacles):
    if car.target_node not in _INTERSECTION_NODES:
        return False
    center = pygame.Vector2(TRAFFIC_NODES[car.target_node]["pos"])
    distance = car.pos.distance_to(center)
    if distance > 150.0:
        return False
    for other in obstacles:
        if other is car or not getattr(other, "is_alive", True):
            continue
        if other.pos.distance_to(center) > 105.0:
            continue
        if getattr(other, "is_police", False) and getattr(other, "siren_active", False):
            if not getattr(car, "is_police", False):
                continue
        if getattr(car, "is_police", False) and getattr(car, "siren_active", False):
            continue
        return True
    return False


def _siren_yielding_police(car, obstacles):
    for other in obstacles:
        if (
            other is car
            or not getattr(other, "is_alive", True)
            or not getattr(other, "is_police", False)
            or not getattr(other, "siren_active", False)
        ):
            continue
        delta = pygame.Vector2(other.pos) - car.pos
        if delta.length() <= 180.0:
            return True
    return False


def _wall_avoidance_angle(car, route_angle, wall_clear, lookahead, col_mask):
    """Bias steering toward the side of a wall that offers more room.

    Both the probes and the resulting side angle are anchored to the *route*
    heading rather than the current orientation, so a car pinned against a
    wall can never ratchet itself sideways frame after frame.
    """
    probe_distance = min(max(60.0, lookahead), 110.0)
    candidates = []
    for offset in (-35.0, 35.0, -55.0, 55.0):
        candidate_angle = (route_angle + offset) % 360.0
        destination = car.pos + _forward(candidate_angle) * probe_distance
        original_angle = car.angle
        car.angle = candidate_angle
        try:
            path_is_clear = can_move_to(car, destination, (), col_mask)
        finally:
            car.angle = original_angle
        if path_is_clear:
            clearance = _probe_wall_distance(
                car, candidate_angle, probe_distance, col_mask
            )
            candidates.append((clearance, -abs(offset), candidate_angle))
    if not candidates:
        return route_angle
    return max(candidates)[2]


class TrafficCar:
    def __init__(self, start_node_id, bot_id):
        self.id = bot_id
        self.is_police = False
        self.siren_active = False
        self.player_target = False
        self.vehicle_class = "sedan"
        profile = _constants.VEHICLE_CONFIGS[self.vehicle_class]
        self.is_alive = True
        self.health = 300.0
        self.max_health = 300.0
        self.mass = profile["mass"]
        self.drive_type = profile["drive_type"]
        self.has_abs = profile["has_abs"]
        self.acceleration_factor = profile["acceleration"]
        self.braking_factor = profile["braking"]
        self.tire_grip = profile["tire_grip"]
        self.motion_velocity = pygame.Vector2()
        self.lateral_friction = 0.075
        self.turn_signal_side = 0
        self.turn_signal_timer = 0.0
        self.last_known_pos = None
        self.has_visual_contact = False
        self.search_timer = 0.0
        self.search_expired = False
        self.damage_zones = {"front": 100.0, "rear": 100.0, "left": 100.0, "right": 100.0}
        self.death_timer = 0.0
        self.pos = pygame.Vector2(TRAFFIC_NODES[start_node_id]["pos"])
        self.target_node = random.choice(TRAFFIC_NODES[start_node_id]["next"])
        target = pygame.Vector2(TRAFFIC_NODES[self.target_node]["pos"])
        direction = target - self.pos
        self.angle = math.degrees(math.atan2(direction.y, direction.x)) + 180
        # 42-58 km/h inside the city, noticeably below the player's top speed.
        self.max_speed = _kmh_to_speed(random.uniform(42.0, 58.0))
        self.current_speed = 0.0
        self.speed = 0.0  # Kept in sync for compatibility with the copied police logic.
        self.rotation_speed = 4.0
        self.grip = 1.0
        self.cruise_factor = random.uniform(0.92, 1.0)
        self.collision_recoil = 0.0
        self.just_hit = False
        self.stuck_timer = 0
        self.blocked_timer = 0.0
        self.reverse_timer = 0.0
        self.reverse_steer = 0.0
        self.offscreen_stuck_timer = 0.0
        self.deadlock_cooldown = 0.0
        self.detour_angle = None
        self.detour_timer = 0.0
        self.sensor_distances = tuple(length for _, length in SENSOR_LAYOUT)
        self.horn_pause_timer = 0.0
        self.fire_cooldown = 0.0
        self.is_arrested = False
        self.arrest_timer = 0
        self.is_stopped_by_police = False
        self.image = get_rotated_resources(self.angle)
        _load_horn()

    # -- reaction helpers ---------------------------------------------------

    def register_collision(
        self, impact_speed=0.0, frame_scale=1.0, *, apply_recoil=True
    ):
        """Apply a recoil impulse after hitting a car or a wall.

        Public so the engine (or tests) can notify a car about an external
        impact without having to reimplement the damage reaction.
        """
        if not self.is_alive:
            return
        impact = max(0.0, float(impact_speed))
        self.just_hit = True
        self.health = max(0.0, self.health - min(45.0, impact * 2.0))
        self.damage_zones["front"] = max(
            0.0, self.damage_zones["front"] - min(45.0, impact * 2.0)
        )
        if self.health <= 0.0:
            self.is_alive = False
            self.death_timer = 600.0
            self.current_speed = self.speed = 0.0
            return
        self.collision_recoil = max(self.collision_recoil, 8.0 * max(frame_scale, 1.0))
        if apply_recoil:
            self.current_speed = -min(impact * 0.18, _kmh_to_speed(10.0))
            self.speed = self.current_speed
            self.motion_velocity *= -0.15
            self.stuck_timer += frame_scale * 1.5
        # A tiny jitter breaks symmetrical stand-offs; keep it small and only
        # apply it to genuinely new impacts so a car pinned against a wall does
        # not slowly spin in place.
        self.angle = (self.angle + random.uniform(-1.0, 1.0)) % 360
        self.image = get_rotated_resources(self.angle)

    def _clear_collision_state(self, frame_scale):
        self.just_hit = False
        self.collision_recoil = max(0.0, self.collision_recoil - frame_scale)

    def _advance(
        self, obstacles, col_mask, frame_scale, heading=None, pedestrians=()
    ):
        """Integrate the current speed, probing sideways when blocked.

        ``heading`` is the preferred steering direction; detour angles are
        measured from it so repeated contact with a wall cannot ratchet the
        car's orientation away from its route.
        """
        speed = self.current_speed
        if abs(speed) <= 0.01:
            self._clear_collision_state(frame_scale)
            return False

        forward = _forward(self.angle)
        if self.motion_velocity.length_squared() <= 1e-8:
            self.motion_velocity = forward * speed
        side = pygame.Vector2(-forward.y, forward.x)
        longitudinal = self.motion_velocity.dot(forward)
        lateral = self.motion_velocity.dot(side)
        speed_ratio = min(1.0, _speed_to_kmh(speed) / 130.0)
        lateral_blend = self.lateral_friction * (1.0 - 0.35 * speed_ratio)
        longitudinal_blend = 0.24 * (1700.0 / max(self.mass, 500.0))
        longitudinal = _approach(
            longitudinal,
            speed,
            longitudinal_blend * max(1.0, frame_scale),
        )
        lateral *= max(0.0, 1.0 - lateral_blend * frame_scale)
        self.motion_velocity = forward * longitudinal + side * lateral
        candidate = self.pos + self.motion_velocity * frame_scale
        if can_move_to(
            self, candidate, obstacles, col_mask, pedestrians=pedestrians
        ):
            self.pos = candidate
            self._clear_collision_state(frame_scale)
            return True

        # Blocked: absorb the impact, then try a shallow detour using the same
        # silhouette test.  Only small heading changes are attempted so cars
        # never teleport across walls.  While still recoiling from a recent
        # impact we merely bleed off speed instead of re-triggering the whole
        # reaction (and its steering jitter) every frame.
        collision_type, collision_entity = collision_at(
            self, candidate, obstacles, col_mask, pedestrians=pedestrians
        )
        if collision_type == "vehicle" and collision_entity is not None:
            normal = pygame.Vector2(self.pos) - pygame.Vector2(collision_entity.pos)
            if normal.length_squared() <= 1e-8:
                normal = -self.motion_velocity
            _apply_vehicle_impulse(self, collision_entity, normal, frame_scale)
            self.collision_recoil = max(self.collision_recoil, 4.0)
            self._clear_collision_state(frame_scale)
            return False
        if collision_type == "pedestrian" and collision_entity is not None:
            if (
                hasattr(collision_entity, "motion_velocity")
                and self.motion_velocity.length_squared() > 1e-8
            ):
                collision_entity.motion_velocity += (
                    self.motion_velocity.normalize()
                    * min(6.0, abs(speed) * 0.7)
                )
            if hasattr(collision_entity, "take_damage") and abs(speed) > 0.15:
                collision_entity.take_damage(
                    abs(speed) * 8.0, impact_vector=self.motion_velocity
                )
        if self.collision_recoil <= 0.0:
            self.register_collision(speed, frame_scale)
        else:
            self.current_speed *= 0.45 ** frame_scale
            self.speed = self.current_speed
            self.collision_recoil = max(0.0, self.collision_recoil - frame_scale)
        original_angle = self.angle
        base_heading = original_angle if heading is None else heading
        for offset, scale in ((10.0, 0.60), (-10.0, 0.60), (20.0, 0.35), (-20.0, 0.35)):
            self.angle = (base_heading + offset) % 360
            alt_forward = _forward(self.angle)
            alt = self.pos + alt_forward * max(abs(speed) * scale, 0.4) * frame_scale
            if can_move_to(
                self, alt, obstacles, col_mask, pedestrians=pedestrians
            ):
                self.pos = alt
                self.current_speed = max(0.4, abs(speed) * scale)
                self.speed = self.current_speed
                self._clear_collision_state(frame_scale)
                return True
        self.angle = original_angle
        self.current_speed *= 0.5 ** frame_scale
        self.speed = self.current_speed
        return False

    def _recover_from_stall(self, obstacles, col_mask):
        sensors = _traffic_sensors(self, obstacles, col_mask)
        if min(sensors[5:]) <= 25.0:
            self.stuck_timer = 0.0
            return False
        left_clearance, right_clearance = sensors[3], sensors[4]
        self.reverse_steer = -1.0 if left_clearance >= right_clearance else 1.0
        self.reverse_timer = 72.0
        self.current_speed = self.speed = -_kmh_to_speed(8.0)
        self.stuck_timer = 0.0
        return True

    def _update_stall_state(self, obstacles, col_mask, frame_scale, blocked, player_car=None):
        if blocked and abs(self.current_speed) * 60.0 < 5.0:
            self.stuck_timer += frame_scale
        else:
            self.stuck_timer = 0.0
        if blocked:
            self.blocked_timer += frame_scale
            if self.blocked_timer > 40 and random.random() < 1 - (1 - 0.02) ** frame_scale:
                self.play_horn(player_car)
        else:
            self.blocked_timer = 0.0
        threshold = 2.5 if self.is_police else _constants.NPC_DEADLOCK_SECONDS
        if self.stuck_timer >= threshold * 60.0 and self.reverse_timer <= 0.0:
            if not self.is_police:
                peer = _civilian_deadlock_peer(self, obstacles)
                opposing = peer is not None and (
                    _forward(self.angle).dot(_forward(peer.angle)) < -0.35
                )
                if opposing and self.id < peer.id:
                    self.stuck_timer = 0.0
                    return
                if peer is None and self._has_vehicle_ahead(obstacles, None):
                    self.stuck_timer = 0.0
                    return
                if self.deadlock_cooldown > 0:
                    self.stuck_timer = 0.0
                    return
                if self._recover_from_stall(obstacles, col_mask):
                    self.deadlock_cooldown = 5 * 60.0
            else:
                self._recover_from_stall(obstacles, col_mask)

    # -- main update --------------------------------------------------------

    def _has_vehicle_ahead(self, other_traffic, player_car):
        forward = _forward(self.angle)
        for other in [*other_traffic, player_car]:
            if other is None or other is self or not getattr(other, "is_alive", True):
                continue
            distance = self.pos.distance_to(other.pos)
            if distance < 165 and (distance == 0 or forward.dot((other.pos - self.pos).normalize()) > 0.8):
                return True
        return False

    def update(
        self, col_mask, player_car, other_traffic, _traffic_state, frame_scale=1.0,
        weather_grip=None, pedestrians=(),
    ):
        if not self.is_alive:
            self.death_timer = max(0.0, self.death_timer - frame_scale)
            return
        if self.is_arrested:
            self.current_speed = self.speed = 0
            self.horn_pause_timer = 0
            self.arrest_timer -= frame_scale
            if self.arrest_timer <= 0:
                self.is_arrested = False
            return
        if self._pause_for_horn(frame_scale):
            return

        frame_scale = max(0.0, float(frame_scale))
        if frame_scale <= 0:
            return
        if not self.is_police:
            self.deadlock_cooldown = max(0.0, self.deadlock_cooldown - frame_scale)
        self._collision_damage_cooldown = max(
            0.0, getattr(self, "_collision_damage_cooldown", 0.0) - frame_scale
        )
        grip = _resolve_grip(self, weather_grip, _traffic_state)
        obstacles = _collect_obstacles(player_car, other_traffic)
        self.sensor_distances = _traffic_sensors(self, obstacles, col_mask)

        distance_to_node, angle_diff = _route_heading(self)
        route_angle = self.angle + angle_diff
        lookahead = _lookahead_distance(self.current_speed, grip)
        wall_clear = _probe_wall_distance(self, route_angle, lookahead, col_mask)
        wall_detour_angle = route_angle
        if wall_clear < lookahead:
            wall_detour_angle = _wall_avoidance_angle(
                self, route_angle, wall_clear, lookahead, col_mask
            )
        sensor_min_gap = min(self.sensor_distances[:3])
        vehicle_gap = self.sensor_distances[0]
        if vehicle_gap >= 110.0:
            vehicle_gap = float("inf")

        # Cruise, then yield to the vehicle in front and to walls.
        target_speed = self.max_speed * self.cruise_factor
        if math.isfinite(vehicle_gap) or sensor_min_gap < 110.0:
            if math.isfinite(vehicle_gap):
                safety_buffer = 28.0 + min(18.0, abs(self.current_speed) * 2.0)
                available_distance = max(0.0, vehicle_gap - safety_buffer)
            else:
                available_distance = max(0.0, sensor_min_gap - 15.0)
            braking_rate = _brake_rate(
                self.current_speed, grip, emergency=True, car=self
            )
            target_speed = min(
                target_speed,
                math.sqrt(2.0 * braking_rate * available_distance),
            )
        if wall_clear < lookahead:
            target_speed = min(target_speed, _clamp((wall_clear - 12.0) * 0.22, 0.0, self.max_speed))
            if abs(_angle_delta(wall_detour_angle, route_angle)) > 1.0:
                target_speed = max(target_speed, _kmh_to_speed(8.0))
        # Slow down before a junction so the car can actually make the turn.
        if abs(angle_diff) > _TURN_START_DEGREES:
            target_speed = min(
                target_speed,
                self.max_speed * _clamp(1.0 - abs(angle_diff) / 120.0, 0.22, 1.0),
            )
        if distance_to_node < _NODE_APPROACH_RADIUS and abs(angle_diff) > 40.0:
            target_speed = min(target_speed, max(_kmh_to_speed(14.0), distance_to_node * 0.05))
        junction_hold = (
            _civilian_junction_yield(self, obstacles)
            if not self.is_police else _junction_blocked(self, obstacles)
        )
        siren_yield = (
            not self.is_police
            and _siren_yielding_police(self, obstacles)
        )
        if junction_hold or siren_yield:
            target_speed = 0.0
        if self.collision_recoil > 0:
            target_speed = min(target_speed, _kmh_to_speed(18.0))

        normal_stop_distance = (
            self.current_speed * self.current_speed
            / max(2.0 * _brake_rate(self.current_speed, grip, car=self), 1e-6)
        )
        emergency = (
            (wall_clear < 30.0 and _speed_to_kmh(self.current_speed) > 30.0)
            or sensor_min_gap <= normal_stop_distance + 20.0
        )
        reversing = self.reverse_timer > 0.0
        if reversing:
            rear_clear = min(self.sensor_distances[5:])
            if rear_clear > 25.0:
                self.reverse_timer = max(0.0, self.reverse_timer - frame_scale)
                self.angle = (
                    self.angle + self.reverse_steer * 1.8 * frame_scale
                ) % 360
                self.current_speed = _approach(
                    self.current_speed,
                    -_kmh_to_speed(8.0),
                    _brake_rate(
                        self.current_speed, grip, emergency=True, car=self
                    ) * frame_scale,
                )
            else:
                self.reverse_timer = 0.0
                self.current_speed = self.speed = 0.0
        else:
            self.current_speed = _control_speed(
                self.current_speed, target_speed, grip, frame_scale, emergency,
                car=self,
            )

        # Steer toward the route, avoiding a wall when one side is clearly open.
        desired_angle = wall_detour_angle
        desired_turn = _angle_delta(desired_angle, self.angle)
        if wall_clear >= lookahead and desired_turn > 0 and self.sensor_distances[4] < 18.0:
            desired_angle = self.angle - _AVOID_ANGLE
        elif wall_clear >= lookahead and desired_turn < 0 and self.sensor_distances[3] < 18.0:
            desired_angle = self.angle + _AVOID_ANGLE
        if not reversing:
            turn_rate = _effective_turn_rate(self, grip) * frame_scale
            self.angle = (self.angle + _clamp(_angle_delta(desired_angle, self.angle),
                                              -turn_rate, turn_rate)) % 360

        if self.detour_timer > 0:
            desired_angle = self.detour_angle
            self.detour_timer = max(0.0, self.detour_timer - frame_scale)
        self._advance(
            obstacles, col_mask, frame_scale, heading=desired_angle,
            pedestrians=pedestrians,
        )

        blocked = (
            (vehicle_gap < 48.0)
            or sensor_min_gap < 30.0
            or wall_clear < 26.0
            or (junction_hold and self.is_police)
            or siren_yield
        )
        self._update_stall_state(obstacles, col_mask, frame_scale, blocked, player_car)

        self.speed = self.current_speed
        self.image = get_rotated_resources(self.angle)
        if distance_to_node < 45:
            self.target_node = random.choice(TRAFFIC_NODES[self.target_node]["next"])

    def _pause_for_horn(self, frame_scale):
        if self.horn_pause_timer <= 0:
            return False
        self.horn_pause_timer = max(0.0, self.horn_pause_timer - frame_scale)
        self.current_speed = self.speed = 0
        return True

    def play_horn(self, player_car):
        if beep_sound is None or player_car is None:
            return
        distance = self.pos.distance_to(player_car.pos)
        if distance < 1500 and _npc_volume > 0:
            volume = (1.0 - distance / 1500) ** 2 * 0.4 * _npc_volume
            beep_sound.set_volume(volume)
            beep_sound.play()

    def draw(self, screen, off_x, off_y):
        if not self.is_alive and self.death_timer <= 0:
            return
        draw_pos = (self.pos.x + off_x, self.pos.y + off_y)
        if not self.is_alive:
            pygame.draw.ellipse(
                screen,
                (105, 18, 22),
                pygame.Rect(round(draw_pos[0] - 22), round(draw_pos[1] - 10), 44, 20),
            )
            screen.blit(self.image, self.image.get_rect(center=draw_pos))
            return
        screen.blit(self.image, self.image.get_rect(center=draw_pos))
        distance, turn = _route_heading(self)
        if distance < 170.0 and abs(turn) > 24.0 and (
            pygame.time.get_ticks() // 350
        ) % 2:
            forward = _forward(self.angle)
            side = pygame.Vector2(-forward.y, forward.x)
            turn_side = side * (13.0 if turn > 0 else -13.0)
            center = pygame.Vector2(draw_pos)
            for lamp in (center + forward * 39 + turn_side, center - forward * 39 + turn_side):
                pygame.draw.circle(
                    screen, (255, 165, 35),
                    (round(lamp.x), round(lamp.y)), 4,
                )

    def take_damage(self, amount: float) -> None:
        if not self.is_alive:
            return
        self.health = max(0.0, self.health - max(0.0, amount))
        if self.health <= 0:
            self.is_alive = False
            self.death_timer = 600.0
            self.current_speed = self.speed = 0.0
            self.just_hit = False


def _load_horn():
    global beep_sound
    if beep_sound is None:
        try:
            beep_sound = pygame.mixer.Sound(os.path.join(ROOT, "sounds", "beep.wav"))
        except (pygame.error, FileNotFoundError):
            beep_sound = None


class PoliceTrafficCar(TrafficCar):
    def __init__(self, start_node_id, bot_id):
        super().__init__(start_node_id, bot_id)
        self.is_police = True
        self.siren_active = False
        self.player_target = False
        self.fine_response = False
        self.vehicle_class = "pursuit"
        profile = _constants.VEHICLE_CONFIGS[self.vehicle_class]
        self.mass = profile["mass"]
        self.drive_type = profile["drive_type"]
        self.has_abs = profile["has_abs"]
        self.acceleration_factor = profile["acceleration"]
        self.braking_factor = profile["braking"]
        self.tire_grip = profile["tire_grip"]
        self.target_car = None
        self.state = "patrol"
        # Keep standard patrols just below the player's 130 km/h sport profile.
        self.max_speed = _kmh_to_speed(random.uniform(120.0, 123.0))
        self.rotation_speed = 5.0
        self.image = get_rotated_police_resources(self.angle)

    def _find_target(self, other_traffic):
        candidates = [
            car for car in other_traffic
            if car is not None
            and car is not self
            and not getattr(car, "is_police", False)
            and getattr(car, "is_alive", True)
            and not getattr(car, "is_arrested", False)
        ]
        if not candidates:
            return None
        target = min(candidates, key=lambda car: self.pos.distance_squared_to(car.pos))
        return target if self.pos.distance_to(target.pos) < 260 else None

    def _move_toward(
        self, target_pos, speed, obstacles, col_mask, turn_rate,
        frame_scale=1.0, weather_grip=None, pedestrians=(),
    ):
        vector = target_pos - self.pos
        if vector.length_squared() == 0:
            return False
        grip = _resolve_grip(self, weather_grip)
        desired_angle = math.degrees(math.atan2(vector.y, vector.x)) + 180
        route_angle = desired_angle
        lookahead = max(80.0, _lookahead_distance(self.current_speed, grip))
        wall_clear = _probe_wall_distance(self, desired_angle, lookahead, col_mask)
        sensor_obstacles = [
            obstacle for obstacle in obstacles
            if not (self.state == "chasing" and obstacle is self.target_car)
        ]
        self.sensor_distances = _traffic_sensors(self, sensor_obstacles, col_mask)
        if wall_clear < lookahead:
            desired_angle = _wall_avoidance_angle(
                self, desired_angle, wall_clear, lookahead, col_mask
            )
        wall_detour_active = (
            wall_clear < lookahead
            and abs(_angle_delta(desired_angle, route_angle)) > 1.0
        )
        sensor_min_gap = min(self.sensor_distances[:3])
        front_gap = self.sensor_distances[0]
        target_speed = max(0.0, speed)
        if front_gap < 24.0:
            target_speed = 0.0
        elif front_gap < 110.0 or sensor_min_gap < 110.0:
            braking_rate = _brake_rate(
                self.current_speed, grip, emergency=True, car=self
            )
            safety_buffer = 28.0 + min(18.0, abs(self.current_speed) * 2.0)
            target_speed = min(
                target_speed,
                math.sqrt(
                    2.0 * braking_rate
                    * max(0.0, min(front_gap - safety_buffer, sensor_min_gap - 15.0))
                ),
            )
        if wall_detour_active:
            target_speed = max(target_speed, _kmh_to_speed(8.0))
        desired_turn = _angle_delta(desired_angle, self.angle)
        if wall_clear >= lookahead and desired_turn > 0 and self.sensor_distances[4] < 18.0:
            desired_angle = self.angle - _AVOID_ANGLE
        elif wall_clear >= lookahead and desired_turn < 0 and self.sensor_distances[3] < 18.0:
            desired_angle = self.angle + _AVOID_ANGLE
        if self.detour_timer > 0:
            desired_angle = self.detour_angle
            self.detour_timer = max(0.0, self.detour_timer - frame_scale)
        difference = _angle_delta(desired_angle, self.angle)
        speed_ratio = min(1.0, _speed_to_kmh(self.current_speed) / 130.0)
        turn = max(
            _MIN_TURN_RATE,
            turn_rate * (0.45 + 0.55 * grip) * (1.0 - 0.55 * speed_ratio),
        ) * frame_scale
        self.angle = (self.angle + _clamp(difference, -turn, turn)) % 360
        if self.reverse_timer > 0.0 and min(self.sensor_distances[5:]) > 25.0:
            self.reverse_timer = max(0.0, self.reverse_timer - frame_scale)
            self.angle = (self.angle + self.reverse_steer * 1.8 * frame_scale) % 360
            self.current_speed = _approach(
                self.current_speed,
                -_kmh_to_speed(8.0),
                _brake_rate(
                    self.current_speed, grip, emergency=True, car=self
                ) * frame_scale,
            )
        else:
            self.reverse_timer = 0.0
            self.current_speed = _control_speed(
                self.current_speed, target_speed, grip, frame_scale, car=self
            )
        self.speed = self.current_speed
        advanced = self._advance(
            obstacles, col_mask, frame_scale, heading=desired_angle,
            pedestrians=pedestrians,
        )
        self._update_stall_state(
            obstacles,
            col_mask,
            frame_scale,
            self.collision_recoil > 0
            or wall_clear < 26.0
            or front_gap < 24.0
            or sensor_min_gap < 15.0,
        )
        return advanced

    def update(
        self, col_mask, player_car, other_traffic, _traffic_state, frame_scale=1.0,
        weather_grip=None, pedestrians=(),
    ):
        frame_scale = max(0.0, min(float(frame_scale), 1.0))
        if not self.is_alive:
            # Match TrafficCar: run the wreck's death animation down so the
            # respawn sweep can retire it at the right time.
            self.death_timer = max(0.0, self.death_timer - frame_scale)
            return
        if getattr(self, "deployment_stopped", False):
            self.current_speed = self.speed = 0.0
            self.motion_velocity.update(0, 0)
            return
        if self.is_arrested:
            self.current_speed = self.speed = 0
            self.horn_pause_timer = 0
            self.arrest_timer -= frame_scale
            if self.arrest_timer <= 0:
                self.is_arrested = False
            return
        self._collision_damage_cooldown = max(
            0.0, getattr(self, "_collision_damage_cooldown", 0.0) - frame_scale
        )
        if self.state != "stopping" and self._pause_for_horn(frame_scale):
            return

        grip = _resolve_grip(self, weather_grip, _traffic_state)
        obstacles = _collect_obstacles(player_car, other_traffic)

        if self.state == "patrol":
            distance, _ = _route_heading(self)
            if distance < 45:
                self.target_node = random.choice(TRAFFIC_NODES[self.target_node]["next"])
            else:
                self._move_toward(
                    pygame.Vector2(TRAFFIC_NODES[self.target_node]["pos"]),
                    self.max_speed,
                    obstacles,
                    col_mask,
                    3.0,
                    frame_scale,
                    weather_grip=grip,
                    pedestrians=pedestrians,
                )
            self.target_car = self._find_target(other_traffic or ())
            if self.target_car is not None:
                self.state = "chasing"

        elif self.state == "chasing":
            self.siren_active = True
            target = self.target_car
            if target is None or not getattr(target, "is_alive", True) or getattr(target, "is_arrested", False):
                self.target_car = None
                self.state = "patrol"
                self.siren_active = False
            else:
                target_pos = target.pos
                if self.player_target and not self.has_visual_contact:
                    if self.last_known_pos is None:
                        self.last_known_pos = pygame.Vector2(target.pos)
                    target_pos = self.last_known_pos
                distance = self.pos.distance_to(target_pos)
                # Stop just before the visible vehicle sprites can touch.
                if (
                    (not self.player_target or self.has_visual_contact)
                    and distance <= _safe_stopping_distance(self, target)
                ):
                    self.state = "stopping"
                elif self.player_target and not self.has_visual_contact and distance < 45.0:
                    self.current_speed = 0.0
                    self.speed = 0.0
                else:
                    self._move_toward(
                        target_pos, self.max_speed, obstacles, col_mask,
                        4.5, frame_scale, weather_grip=grip,
                        pedestrians=pedestrians,
                    )

        elif self.state == "stopping":
            target = self.target_car
            if target is not None and getattr(target, "is_alive", True):
                target.current_speed = 0
                if hasattr(target, "speed"):
                    target.speed = 0
                if self.fine_response and self.player_target:
                    target.is_stopped_by_police = True
                    self.current_speed = 0.0
                    self.state = "fine_stop"
                    self.siren_active = False
                elif not self.player_target:
                    target.is_stopped_by_police = True
                    if random.random() < 0.5:
                        target.is_arrested = True
                        target.arrest_timer = 300
            if self.state != "fine_stop":
                self.current_speed = 0.0
                self.target_car = None
                self.state = "patrol"
                self.siren_active = False
                self.player_target = False

        elif self.state == "fine_stop":
            target = self.target_car
            if target is None or not getattr(target, "is_alive", True):
                self.target_car = None
                self.player_target = False
                self.fine_response = False
                self.state = "patrol"
            else:
                target.current_speed = 0.0
                if hasattr(target, "speed"):
                    target.speed = 0.0
                target.is_stopped_by_police = True
            self.current_speed = 0.0

        self.speed = self.current_speed
        self.image = get_rotated_police_resources(self.angle)


def analyze_traffic_jams(_cars):
    return []


def respond_to_horn(cars, position, radius=500, pause_frames=45):
    """Briefly yield nearby traffic without changing its route or police state."""
    position = pygame.Vector2(position)
    radius_squared = radius * radius
    for car in cars:
        if (
            not getattr(car, "is_alive", True)
            or getattr(car, "is_arrested", False)
            or getattr(car, "state", None) == "stopping"
            or car.pos.distance_squared_to(position) > radius_squared
        ):
            continue
        car.horn_pause_timer = max(car.horn_pause_timer, pause_frames)


def init_traffic(count, police_chance=0):
    """Create normal traffic and cops at game start, including outside training mode."""
    if count <= 0:
        return []
    node_ids = list(TRAFFIC_NODES)
    starts = random.sample(node_ids, min(count, len(node_ids)))
    while len(starts) < count:
        starts.append(random.choice(node_ids))

    chance = min(0.13, max(0.10, police_chance))
    police_count = 0 if police_chance <= 0 else max(
        1, min(count, round(count * random.uniform(chance - 0.02, chance + 0.02)))
    )
    police_indices = set(random.sample(range(count), police_count))

    cars = []
    for car_id, start_node in enumerate(starts):
        is_police = car_id in police_indices
        car_type = PoliceTrafficCar if is_police else TrafficCar
        car = car_type(start_node, car_id)
        cars.append(car)
    return cars


def can_spawn_traffic_car(car, cars, player_positions=(), col_mask=None):
    """Check spawn clearance against the player, world and vehicle silhouettes."""
    if any(pos is not None and (pygame.Vector2(car.pos) - pos).length_squared() < 300 ** 2
           for pos in player_positions):
        return False
    rect = _rotated_car_rect(car, car.pos)
    mask = _vehicle_mask(car)
    for other in cars:
        if other is car or getattr(other, "pos", None) is None:
            continue
        other_rect = _rotated_car_rect(other, other.pos)
        if rect.colliderect(other_rect):
            offset = (other_rect.left - rect.left, other_rect.top - rect.top)
            if mask.overlap(_vehicle_mask(other), offset) is not None:
                return False
    return can_move_to(car, car.pos, (), col_mask)


def spawn_local_traffic(count, focus, cars=(), player_positions=(), col_mask=None, *,
                        police=False, is_visible=None, mix_patrols=False,
                        patrol_chance=None):
    """Place traffic on road segments in the active area, with bounded attempts."""
    if count <= 0:
        return []
    if patrol_chance is None:
        patrol_chance = _constants.NPC_TRAFFIC_PATROL_CHANCE
    focus = pygame.Vector2(focus)
    segments = []
    for node, data in TRAFFIC_NODES.items():
        start = pygame.Vector2(data["pos"])
        for next_node in data["next"]:
            end = pygame.Vector2(TRAFFIC_NODES[next_node]["pos"])
            direction = end - start
            if not direction.length_squared():
                continue
            t = max(0.0, min(1.0, (focus - start).dot(direction) / direction.length_squared()))
            nearest = start + direction * t
            if nearest.distance_squared_to(focus) <= 1700 ** 2:
                segments.append((node, next_node, start, direction, t))
    if not segments:
        return []
    spawned = []
    next_id = max((getattr(car, "id", -1) for car in cars), default=-1) + 1
    for _ in range(count * 20):
        if len(spawned) >= count:
            break
        node, next_node, start, direction, t = random.choice(segments)
        spread = 1700 / direction.length()
        fraction = random.uniform(max(0.0, t - spread), min(1.0, t + spread))
        patrol_vehicle = police or (
            mix_patrols and random.random() < patrol_chance
        )
        car_type = PoliceTrafficCar if patrol_vehicle else TrafficCar
        car = car_type(node, next_id + len(spawned))
        car.pos = start + direction * fraction
        car.angle = math.degrees(math.atan2(direction.y, direction.x)) + 180
        car.target_node = next_node
        car.image = (
            get_rotated_police_resources(car.angle)
            if patrol_vehicle else get_rotated_resources(car.angle)
        )
        if car.pos.distance_squared_to(focus) > 1700 ** 2:
            continue
        if not police:
            if is_visible is not None and is_visible(car):
                continue
            if car.pos.distance_to(TRAFFIC_NODES[next_node]["pos"]) < 60:
                continue
            spacing = _constants.NPC_TRAFFIC_MIN_SPACING
            if any(
                getattr(other, "pos", None) is not None
                and car.pos.distance_squared_to(other.pos) < spacing ** 2
                for other in (*cars, *spawned)
            ) or any(
                pos is not None and car.pos.distance_squared_to(pos) < spacing ** 2
                for pos in player_positions
            ):
                continue
            car.current_speed = car.speed = min(car.max_speed, _kmh_to_speed(32))
            car.motion_velocity = _forward(car.angle) * car.current_speed
            car.traffic_age_frames = 0.0
            car.ambient_traffic = True
        if can_spawn_traffic_car(car, (*cars, *spawned), player_positions, col_mask):
            spawned.append(car)
    return spawned


def spawn_local_patrol(count, focus, cars=(), player_positions=(), col_mask=None):
    """Place UWST patrol cars on road segments near an active wanted target."""
    return spawn_local_traffic(
        count, focus, cars, player_positions, col_mask, police=True
    )
