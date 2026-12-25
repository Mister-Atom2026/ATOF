import collections
import heapq
import json
import logging
import math
import random
import time
from array import array
from datetime import date
from dataclasses import dataclass
from enum import IntEnum
from functools import lru_cache
from pathlib import Path
import sys
from typing import Callable, Mapping, Optional

import pygame

import constants as _constants
from settings_manager import (
    load_game_save,
    load_statistics,
    save_game_save,
    save_settings,
    save_statistics,
)
import traffic
from city_web import CityBrowser, CityNews, tr as city_web_text
from traffic_patrol_policy import TrafficPatrolPolicy

import engine_interactions as _engine_interactions
import engine_quest_hooks as _engine_quest_hooks
import engine_tutorial as _engine_tutorial
import engine_ui as _engine_ui
import engine_ui_polish as _ui_polish
import night_delivery as _night_delivery
import vehicle_preservation as _vehicle_preservation
from wanted_system import WantedState

_log = logging.getLogger(__name__)


def _reload_sound_length(sound, fallback: float) -> float:
    if sound is None:
        return fallback
    try:
        length = float(sound.get_length())
    except (pygame.error, AttributeError, TypeError, ValueError):
        return fallback
    return length if math.isfinite(length) and length > 0 else fallback


def collision_obstacles(npc_cars, parked_cars=None, current_car=None):
    """All solid cars the player can hit: live traffic plus parked vehicles."""
    obstacles = [car for car in (npc_cars or []) if getattr(car, "is_alive", True)]
    obstacles.extend(
        car for car in (parked_cars or [])
        if car is not current_car and getattr(car, "is_alive", True)
    )
    return obstacles


# NPC body collision radius (for hard collision between all NPCs and player)
NPC_BODY_RADIUS = 18.0
NPC_BODY_DIAMETER = NPC_BODY_RADIUS * 2  # 36px


def resolve_npc_collisions(
    player,
    npcs: list,
    col_mask,
    dt: float,
    *,
    push_strength: float = 0.5,
    vehicles=(),
) -> None:
    """Resolve hard collisions between player and all NPCs, and between NPCs themselves.
    
    For all pairs (player, NPC) and (NPC, NPC) with body radius 18px:
    - If distance < 36px, push them apart along normal by (36 - dist) * 0.5
    - Check walls so nobody clips through geometry
    
    Args:
        player: Player object with .pos (Vector2)
        npcs: List of NPC objects with .pos (Vector2) and .is_alive attribute
        col_mask: Collision mask for wall checking
        dt: Delta time for frame-rate independent push
        push_strength: Multiplier for push force (default 0.5)
    """
    if not npcs:
        return
    
    # Collect all entities with positions
    entities = []
    seen = set()
    if player and hasattr(player, 'pos'):
        entities.append(('player', player))
        seen.add(id(player))
    for npc in npcs:
        if id(npc) not in seen and getattr(npc, 'is_alive', True) and hasattr(npc, 'pos'):
            entities.append(('npc', npc))
            seen.add(id(npc))
    
    # Check all pairs
    for i in range(len(entities)):
        type_a, ent_a = entities[i]
        for j in range(i + 1, len(entities)):
            type_b, ent_b = entities[j]
            
            # Skip if either is dead/inactive
            if not getattr(ent_a, 'is_alive', True) or not getattr(ent_b, 'is_alive', True):
                continue
            
            pos_a = pygame.Vector2(ent_a.pos)
            pos_b = pygame.Vector2(ent_b.pos)
            delta = pos_a - pos_b
            dist = delta.length()
            
            if dist < 1e-6:
                # Entities on top of each other - pick a clear separation direction
                delta = pygame.Vector2(1, 0)
                for candidate_dir in (
                    pygame.Vector2(1, 0),
                    pygame.Vector2(-1, 0),
                    pygame.Vector2(0, 1),
                    pygame.Vector2(0, -1),
                ):
                    rad_a = getattr(ent_a, 'collision_radius', NPC_BODY_RADIUS)
                    rad_b = getattr(ent_b, 'collision_radius', NPC_BODY_RADIUS)
                    if (
                        _npc_segment_clear(
                            pos_a, pos_a + candidate_dir * (NPC_BODY_DIAMETER * 0.5),
                            col_mask, vehicles if type_a == 'npc' else (), rad_a,
                        )
                        or _npc_segment_clear(
                            pos_b, pos_b - candidate_dir * (NPC_BODY_DIAMETER * 0.5),
                            col_mask, vehicles if type_b == 'npc' else (), rad_b,
                        )
                    ):
                        delta = candidate_dir
                        break
                dist = 1e-6
            
            if dist < NPC_BODY_DIAMETER:
                # Calculate push vector
                push_dist = (NPC_BODY_DIAMETER - dist) * push_strength
                normal = delta.normalize()
                push_vec = normal * push_dist
                
                # Push both entities apart (half each)
                half_push = push_vec * 0.5
                
                # Try to move entity A
                new_pos_a = pos_a + half_push
                if _npc_segment_clear(pos_a, new_pos_a, col_mask, vehicles if type_a == 'npc' else (),
                                      getattr(ent_a, 'collision_radius', NPC_BODY_RADIUS)):
                    ent_a.pos.update(new_pos_a)
                
                # Try to move entity B
                new_pos_b = pos_b - half_push
                if _npc_segment_clear(pos_b, new_pos_b, col_mask, vehicles if type_b == 'npc' else (),
                                      getattr(ent_b, 'collision_radius', NPC_BODY_RADIUS)):
                    ent_b.pos.update(new_pos_b)


def _can_stand_at_pos(pos: pygame.Vector2, col_mask, radius: int = NPC_BODY_RADIUS) -> bool:
    """Check if position is free from walls (using collision radius)."""
    if col_mask is None:
        return True
    try:
        x, y = int(pos.x), int(pos.y)
        if not col_mask.get_rect().collidepoint(x, y):
            return False
        if _is_solid_pixel(col_mask.get_at((x, y))):
            return False
        # Check center and 8 points around circumference
        for angle_idx in range(8):
            angle = angle_idx * math.tau / 8
            check_x = int(pos.x + math.cos(angle) * radius)
            check_y = int(pos.y + math.sin(angle) * radius)
            if not col_mask.get_rect().collidepoint(check_x, check_y):
                return False
            pixel = col_mask.get_at((check_x, check_y))
            if _is_solid_pixel(pixel):
                return False
        return True
    except Exception:
        return True


def _npc_position_clear(pos, col_mask, vehicles=(), radius=4):
    if not _can_stand_at_pos(pos, col_mask, radius):
        return False
    for vehicle in vehicles or ():
        if vehicle is None or not getattr(vehicle, "is_alive", True):
            continue
        if getattr(vehicle, "is_pedestrian", False) or not hasattr(vehicle, "pos"):
            continue
        width, height = traffic._base_vehicle_size(vehicle)
        local = (pygame.Vector2(pos) - pygame.Vector2(vehicle.pos)).rotate(
            -float(getattr(vehicle, "angle", 0))
        )
        dx = max(abs(local.x) - width / 2, 0)
        dy = max(abs(local.y) - height / 2, 0)
        if dx * dx + dy * dy <= radius * radius:
            return False
    return True


def _npc_segment_clear(start, end, col_mask, vehicles=(), radius=4):
    start, end = pygame.Vector2(start), pygame.Vector2(end)
    steps = max(1, math.ceil(start.distance_to(end)))
    return all(_npc_position_clear(start.lerp(end, i / steps), col_mask, vehicles, radius)
               for i in range(1, steps + 1))


def _has_clear_line_of_sight(start, end, col_mask):
    if col_mask is None:
        return True
    return not projectile_hits_wall(start, end, col_mask)


VISION_ANGLE = 80.0
VISION_RADIUS = 350.0
_VISION_HALF_COS = math.cos(math.radians(VISION_ANGLE / 2))
_VISION_FRAME = 0
_VISION_FOCUS = None


def _begin_vision_frame(focus):
    global _VISION_FRAME, _VISION_FOCUS
    _VISION_FRAME += 1
    _VISION_FOCUS = pygame.Vector2(focus)


def _vision_ray_end(start, end, obstacle_mask):
    """Trace every pixel along a sensor ray, stopping at the first wall."""
    x, y = round(start[0]), round(start[1])
    end_x, end_y = round(end[0]), round(end[1])
    if obstacle_mask is None:
        return pygame.Vector2(end)
    width, height = obstacle_mask.get_size()
    dx, dy = abs(end_x - x), -abs(end_y - y)
    sx, sy = (1 if x < end_x else -1), (1 if y < end_y else -1)
    error = dx + dy
    last = pygame.Vector2(x, y)
    while 0 <= x < width and 0 <= y < height and not obstacle_mask.get_at((x, y)):
        last.update(x, y)
        if x == end_x and y == end_y:
            break
        twice = 2 * error
        move_x, move_y = twice >= dy, twice <= dx
        if move_x and move_y:
            # Do not allow a ray through the corner of two touching walls.
            nx, ny = x + sx, y + sy
            if not (0 <= nx < width and 0 <= ny < height):
                break
            if obstacle_mask.get_at((nx, y)) or obstacle_mask.get_at((x, ny)):
                break
        if move_x:
            error += dy
            x += sx
        if move_y:
            error += dx
            y += sy
    return last


def line_of_sight(start, end, col_mask):
    """Check a straight sensor line against the static city collision mask."""
    if col_mask is None:
        return True
    obstacle_mask = traffic._world_obstacle_mask(col_mask)
    return _vision_ray_end(start, end, obstacle_mask).distance_squared_to(
        pygame.Vector2(round(end[0]), round(end[1]))
    ) == 0 and (
        0 <= round(end[0]) < obstacle_mask.get_size()[0]
        and 0 <= round(end[1]) < obstacle_mask.get_size()[1]
        and not obstacle_mask.get_at((round(end[0]), round(end[1])))
    )


def _sensor_forward(unit):
    # Traffic and patrol drones share the angle convention used by traffic._forward.
    if isinstance(unit, HostileOfficer):
        return pygame.Vector2(1, 0).rotate(float(unit.angle))
    return traffic._forward(float(unit.angle))


def vision_cone_contains(unit, position, col_mask):
    """Test range, facing and wall visibility for one patrol sensor."""
    delta = pygame.Vector2(position) - unit.pos
    distance_squared = delta.length_squared()
    if distance_squared > VISION_RADIUS ** 2:
        return False
    if distance_squared and delta.dot(_sensor_forward(unit)) < math.sqrt(distance_squared) * _VISION_HALF_COS - 1e-9:
        return False
    position = pygame.Vector2(position)
    if (_VISION_FOCUS is not None and position.distance_squared_to(_VISION_FOCUS) <= 1
            and pygame.Vector2(unit.pos).distance_squared_to(_VISION_FOCUS) > 800 ** 2):
        return False
    if not _VISION_FRAME or col_mask is None:
        return line_of_sight(unit.pos, position, col_mask)
    cached = getattr(unit, "_vision_visibility_cache", None)
    origin = pygame.Vector2(unit.pos)
    if (cached is not None and cached[0] is col_mask and _VISION_FRAME - cached[1] < 3
            and origin.distance_squared_to(cached[2]) <= 16
            and position.distance_squared_to(cached[3]) <= 16):
        return cached[4]
    visible = line_of_sight(origin, position, col_mask)
    unit._vision_visibility_cache = (col_mask, _VISION_FRAME, origin, position, visible)
    return visible


def _vision_cone_polygon(unit, col_mask):
    """Sample the visible sector, clipping each ray at static walls."""
    cached = getattr(unit, "_vision_polygon_cache", None)
    origin = pygame.Vector2(unit.pos)
    angle = float(unit.angle)
    if (cached is not None and _VISION_FRAME and cached[0] is col_mask
            and _VISION_FRAME - cached[1] < 3
            and origin.distance_squared_to(cached[2]) <= 4
            and abs((angle - cached[3] + 180) % 360 - 180) <= 1):
        return cached[4]
    obstacles = traffic._world_obstacle_mask(col_mask) if col_mask is not None else None
    forward = _sensor_forward(unit)
    points = [pygame.Vector2(unit.pos)]
    for index in range(41):
        direction = forward.rotate(-VISION_ANGLE / 2 + VISION_ANGLE * index / 40)
        points.append(_vision_ray_end(unit.pos, unit.pos + direction * VISION_RADIUS, obstacles))
    if _VISION_FRAME:
        unit._vision_polygon_cache = (col_mask, _VISION_FRAME, origin, angle, points)
    return points


class PatrolDrone:
    """A small autonomous city patrol unit following a collision-checked loop."""

    def __init__(self, waypoints):
        self.waypoints = [pygame.Vector2(point) for point in waypoints]
        self.pos = self.waypoints[0].copy()
        self.next_waypoint = 1 % len(self.waypoints)
        direction = self.waypoints[self.next_waypoint] - self.pos
        self.angle = math.degrees(math.atan2(direction.y, direction.x)) + 180
        self.is_alive = True

    def update(self, frame_scale):
        distance = max(0.0, frame_scale) * 45.0 / 60.0
        # Modulo avoids excessive work if a caller supplies a very large step.
        loop_length = sum(a.distance_to(b) for a, b in zip(
            self.waypoints, self.waypoints[1:] + self.waypoints[:1]
        ))
        if not loop_length:
            return
        distance %= loop_length
        while distance > 0:
            delta = self.waypoints[self.next_waypoint] - self.pos
            length = delta.length()
            if length:
                self.angle = math.degrees(math.atan2(delta.y, delta.x)) + 180
            if length > distance:
                self.pos += delta * (distance / length)
                break
            self.pos.update(self.waypoints[self.next_waypoint])
            distance -= length
            self.next_waypoint = (self.next_waypoint + 1) % len(self.waypoints)

    def draw(self, screen, off_x, off_y):
        center = self.pos + (off_x, off_y)
        if not screen.get_rect().inflate(32, 32).collidepoint(center):
            return
        forward = _sensor_forward(self)
        side = forward.rotate(90)
        body = [center + forward * 10, center + side * 7,
                center - forward * 9, center - side * 7]
        pygame.draw.polygon(screen, (45, 66, 90), body)
        pygame.draw.polygon(screen, (130, 185, 220), body, 2)
        pygame.draw.circle(screen, (255, 65, 65), center + forward * 4, 3)


def _create_patrol_drones(col_mask):
    """Find short, wall-free patrol loops near city landmarks."""
    if col_mask is None:
        return []
    drones = []
    for anchor in (_constants.GARAGE_POS, _constants.GUNSHOP_POS,
                   _constants.NIGHT_DELIVERY_COPPER_POS):
        found = False
        for radius in range(0, 321, 40):
            offsets = [(0, 0)] if radius == 0 else [
                (dx, dy) for dx in range(-radius, radius + 1, 40)
                for dy in range(-radius, radius + 1, 40)
                if max(abs(dx), abs(dy)) == radius
            ]
            for dx, dy in offsets:
                x, y = anchor[0] + dx, anchor[1] + dy
                points = [(x - 40, y - 40), (x + 40, y - 40),
                          (x + 40, y + 40), (x - 40, y + 40)]
                if all(line_of_sight(a, b, col_mask) for a, b in
                       zip(points, points[1:] + points[:1])):
                    drones.append(PatrolDrone(points))
                    found = True
                    break
            if found:
                break
    return drones


def _draw_radar_patrols(surface, patrols, col_mask, ratio_x, ratio_y, offset):
    """Draw wall-clipped sensor sectors and blue/red patrol markers."""
    markers = []
    for index, unit in enumerate(patrols):
        if not getattr(unit, "is_alive", True):
            continue
        center = pygame.Vector2(unit.pos.x * ratio_x + offset[0],
                                unit.pos.y * ratio_y + offset[1])
        if not surface.get_rect().inflate(
            2 * VISION_RADIUS * ratio_x, 2 * VISION_RADIUS * ratio_y
        ).collidepoint(center):
            continue
        color = (55, 145, 255) if index % 2 == 0 else (255, 65, 75)
        points = _vision_cone_polygon(unit, col_mask)
        mapped = [(round(p.x * ratio_x + offset[0]), round(p.y * ratio_y + offset[1]))
                  for p in points]
        pygame.draw.polygon(surface, (*color, 65), mapped)
        markers.append((center, color))
    for center, color in markers:
        pygame.draw.circle(surface, (45, 135, 255), center, 5)
        pygame.draw.circle(surface, (255, 65, 75), center, 3)
        pygame.draw.circle(surface, color, center, 5, 1)


def _is_solid_pixel(pixel) -> bool:
    """Collision-map convention: red walls and near-black solid blocks are solid."""
    if pixel.r > 200 and pixel.g < 50 and pixel.b < 50:  # red wall
        return True
    if pixel.r < 50 and pixel.g < 50 and pixel.b < 50:  # near-black solid block
        return True
    return False


class WorldNavigator:
    """Reusable collision-aware navigation for world actors.

    A direct step is used whenever the line to the goal is clear. When walls
    block it, a small local A* window plans a detour, which is then string
    pulled into a few natural waypoints. The runtime collision mask is used
    directly: red pixels are solid walls. Instances are stateless; per-actor
    plan state lives in the ``state`` dict passed to :meth:`smart_step`.
    """

    NAV_STEP = 32.0
    NAV_MARGIN = 200.0
    NAV_CLEARANCE = 10
    NAV_REPLAN_SECONDS = 0.3
    NAV_MAX_CELLS = 12000
    # Cost multipliers for different terrain types (higher = less preferred)
    COST_ROAD = 2.5      # Yellow road pixels - NPCs prefer sidewalks
    COST_DIRT = 1.5      # Brown dirt paths
    COST_WALKABLE = 1.0  # Default walkable ground
    COST_VEHICLE = 6.0   # High penalty for cells occupied by vehicles

    @staticmethod
    def _point_in_vehicle(point, vehicle, inflate: float = 0.0) -> bool:
        """True when ``point`` is inside the vehicle's rotated 96x48 bounds."""
        try:
            rel = pygame.Vector2(point) - pygame.Vector2(vehicle.pos)
            angle_rad = math.radians(-getattr(vehicle, "angle", 0.0))
            local_x = rel.x * math.cos(angle_rad) - rel.y * math.sin(angle_rad)
            local_y = rel.x * math.sin(angle_rad) + rel.y * math.cos(angle_rad)
            half_w = 48.0 + inflate
            half_h = 24.0 + inflate
            return abs(local_x) < half_w and abs(local_y) < half_h
        except Exception:
            return False

    @staticmethod
    def _segment_blocked_by_vehicles(start, end, vehicles, inflate: float = 12.0) -> bool:
        """Sample the segment; True when it passes through a vehicle."""
        start = pygame.Vector2(start)
        end = pygame.Vector2(end)
        steps = max(1, int(start.distance_to(end) / 24.0))
        for index in range(steps + 1):
            point = start.lerp(end, index / steps)
            for vehicle in vehicles or ():
                if not getattr(vehicle, "is_alive", True):
                    continue
                if WorldNavigator._point_in_vehicle(point, vehicle, inflate):
                    return True
        return False

    def position_walkable(self, pos, col_mask) -> bool:
        """Check whether a world position is on walkable ground."""
        if col_mask is None:
            return True
        try:
            x, y = int(pos.x), int(pos.y)
            if not col_mask.get_rect().collidepoint(x, y):
                return False
            pixel = col_mask.get_at((x, y))
            # Red pixels are solid walls in the collision map.
            return not _is_solid_pixel(pixel)
        except Exception:
            return True

    def can_stand(self, pos, col_mask, radius: int = 8) -> bool:
        if col_mask is None:
            return True
        pos = pygame.Vector2(pos)
        if not self.position_walkable(pos, col_mask):
            return False
        for index in range(8):
            angle = index * math.tau / 8
            if not self.position_walkable(
                pygame.Vector2(
                    pos.x + math.cos(angle) * radius,
                    pos.y + math.sin(angle) * radius,
                ),
                col_mask,
            ):
                return False
        return True

    def line_clear(self, start, end, col_mask, step: float = 10.0) -> bool:
        """Sample the straight line to check that bullets would not hit a wall."""
        if col_mask is None:
            return True
        start = pygame.Vector2(start)
        end = pygame.Vector2(end)
        steps = max(1, int(start.distance_to(end) / step))
        for index in range(steps + 1):
            if not self.position_walkable(
                start.lerp(end, index / steps), col_mask
            ):
                return False
        return True

    def _path_clear(self, start, end, col_mask, radius: int = NAV_CLEARANCE, step: float = 8.0) -> bool:
        """Like :meth:`line_clear` but keeps ``radius`` clearance from walls."""
        if col_mask is None:
            return True
        start = pygame.Vector2(start)
        end = pygame.Vector2(end)
        distance = start.distance_to(end)
        steps = max(1, int(distance / step))
        for index in range(steps + 1):
            if not self.can_stand(start.lerp(end, index / steps), col_mask, radius):
                return False
        return True

    def move_point(self, start, delta, col_mask) -> pygame.Vector2:
        """Move with wall sliding: full step, then each axis separately.

        The delta is subdivided so even huge time steps cannot tunnel through
        thin walls.
        """
        start = pygame.Vector2(start)
        delta = pygame.Vector2(delta)
        distance = delta.length()
        if distance <= 1e-9:
            return start
        steps = max(1, math.ceil(distance / 8.0))
        chunk = delta / steps
        current = start
        for _ in range(steps):
            candidate = current + chunk
            if self.can_stand(candidate, col_mask):
                current = candidate
                continue
            moved = False
            for axis in (pygame.Vector2(chunk.x, 0), pygame.Vector2(0, chunk.y)):
                if axis.length_squared() and self.can_stand(current + axis, col_mask):
                    current = current + axis
                    moved = True
                    break
            if not moved:
                break
        return current

    def move_actor(self, actor, delta, col_mask) -> None:
        actor.pos = self.move_point(pygame.Vector2(actor.pos), delta, col_mask)

    def find_walkable_position(self, pos, col_mask) -> pygame.Vector2:
        """Return pos if free, otherwise the nearest free point around it."""
        pos = pygame.Vector2(pos)
        if self.can_stand(pos, col_mask):
            return pos
        for dist in (12, 22, 34, 48, 64, 84, 110, 140):
            for angle in range(0, 360, 30):
                test_pos = pygame.Vector2(
                    pos.x + math.cos(math.radians(angle)) * dist,
                    pos.y + math.sin(math.radians(angle)) * dist,
                )
                if self.can_stand(test_pos, col_mask):
                    return test_pos
        return pos

    def visible_approach_point(
        self,
        target,
        from_pos,
        col_mask,
        *,
        distances=(110.0, 140.0, 180.0, 220.0),
        clearance: int = NAV_CLEARANCE,
    ) -> pygame.Vector2:
        """Pick a walkable point near ``target`` with a clear line to it.

        Prefers the side the approaching actor is already on, then fans out
        around the target. This lets an NPC behind a wall choose a detour goal
        that restores line of sight instead of stopping just short of it.
        """
        target = pygame.Vector2(target)
        from_pos = pygame.Vector2(from_pos)
        base = from_pos - target
        base_angle = (
            math.atan2(base.y, base.x)
            if base.length_squared() > 1e-6
            else 0.0
        )
        for distance in distances:
            for offset_deg in (
                0, 20, -20, 40, -40, 60, -60, 90, -90,
                120, -120, 150, -150, 180,
            ):
                angle = base_angle + math.radians(offset_deg)
                candidate = target + pygame.Vector2(
                    math.cos(angle), math.sin(angle)
                ) * distance
                if not self.can_stand(candidate, col_mask, clearance):
                    continue
                if self.line_clear(candidate, target, col_mask):
                    return candidate
        return target

    def smart_step(
        self,
        pos,
        goal,
        speed: float,
        dt: float,
        col_mask,
        state: dict,
        *,
        tolerance: float = 18.0,
        vehicles=None,
    ) -> pygame.Vector2:
        """Advance one step toward ``goal``, routing around walls when needed."""
        pos = pygame.Vector2(pos)
        goal = pygame.Vector2(goal)
        delta = goal - pos
        if delta.length_squared() < 1e-6:
            state["path"] = []
            return pos
        direct = (
            self.line_clear(pos, goal, col_mask)
            and self.can_stand(goal, col_mask, self.NAV_CLEARANCE)
            and not self._segment_blocked_by_vehicles(pos, goal, vehicles)
        )
        if direct:
            state["path"] = []
            state["goal"] = goal
            state["timer"] = 0.0
            direction = delta
        else:
            state["timer"] = max(0.0, float(state.get("timer", 0.0)) - dt)
            goal_moved = (
                state.get("goal") is None
                or state["goal"].distance_to(goal) > 48.0
            )
            if goal_moved or not state.get("path") or state["timer"] <= 0.0:
                state["path"] = self.plan_path(pos, goal, col_mask, vehicles=vehicles)
                state["goal"] = goal
                state["timer"] = self.NAV_REPLAN_SECONDS
            path = state.get("path") or []
            while path and pos.distance_to(path[0]) <= tolerance:
                path.pop(0)
            direction = (path[0] - pos) if path else delta
        if direction.length_squared() < 1e-6:
            return pos
        step = direction.normalize() * min(speed * dt, direction.length())
        new_pos = self.move_point(pos, step, col_mask)
        if new_pos.distance_squared_to(pos) < 1e-6 and state.get("path"):
            stall = int(state.get("stall", 0)) + 1
            if stall >= 20:
                # Wedged: drop the route and force a fresh A* next frame.
                state["path"] = []
                state["timer"] = 0.0
                state["stall"] = 0
            else:
                state["stall"] = stall
        else:
            state["stall"] = 0
        return new_pos

    def _terrain_cost(self, pos, col_mask) -> float:
        """Return movement cost multiplier for terrain at position.
        
        Higher cost = less preferred. Roads (yellow) get penalty so NPCs prefer sidewalks.
        """
        if col_mask is None:
            return self.COST_WALKABLE
        try:
            x, y = int(pos.x), int(pos.y)
            if not col_mask.get_rect().collidepoint(x, y):
                return self.COST_WALKABLE
            pixel = col_mask.get_at((x, y))
            r, g, b = pixel.r, pixel.g, pixel.b
            # Yellow road (255, 242, 0) - main roads
            if r > 240 and g > 230 and b < 30:
                return self.COST_ROAD
            # Brown dirt (185, 122, 87) - dirt paths
            if 160 < r < 210 and 100 < g < 145 and 70 < b < 110:
                return self.COST_DIRT
            # Red walls are checked by can_stand, not here
        except Exception:
            pass
        return self.COST_WALKABLE

    def plan_path(self, start, goal, col_mask, vehicles=None) -> list[pygame.Vector2]:
        """Plan a short local route with A* using terrain costs; empty list means no route found.

        Cells occupied by a vehicle get a heavy (but not infinite) extra cost
        so the route prefers going around cars while still reaching the goal
        when a gap is unavailable.
        """
        start = pygame.Vector2(start)
        goal = pygame.Vector2(goal)
        vehicles = [v for v in (vehicles or ()) if getattr(v, "is_alive", True)]
        if col_mask is None:
            return [goal]
        if (
            self.line_clear(start, goal, col_mask)
            and self.can_stand(goal, col_mask, self.NAV_CLEARANCE)
            and not self._segment_blocked_by_vehicles(start, goal, vehicles)
        ):
            return [goal]
        if not self.can_stand(goal, col_mask, self.NAV_CLEARANCE):
            goal = self.find_walkable_position(goal, col_mask)
        try:
            map_w, map_h = col_mask.get_size()
        except Exception:
            return [goal]
        step = self.NAV_STEP
        margin = self.NAV_MARGIN
        min_x = max(0.0, min(start.x, goal.x) - margin)
        max_x = min(float(map_w - 1), max(start.x, goal.x) + margin)
        min_y = max(0.0, min(start.y, goal.y) - margin)
        max_y = min(float(map_h - 1), max(start.y, goal.y) + margin)
        cols = int((max_x - min_x) / step) + 1
        rows = int((max_y - min_y) / step) + 1
        while cols * rows > self.NAV_MAX_CELLS:
            step *= 1.5
            cols = int((max_x - min_x) / step) + 1
            rows = int((max_y - min_y) / step) + 1
        origin_x, origin_y = min_x, min_y

        def cell_center(cell):
            return pygame.Vector2(
                origin_x + cell[0] * step,
                origin_y + cell[1] * step,
            )

        walkable: dict[tuple[int, int], bool] = {}
        cell_cost: dict[tuple[int, int], float] = {}

        def is_walkable(cx, cy):
            if cx < 0 or cy < 0 or cx >= cols or cy >= rows:
                return False
            key = (cx, cy)
            value = walkable.get(key)
            if value is None:
                value = self.can_stand(
                    cell_center(key), col_mask, self.NAV_CLEARANCE
                )
                walkable[key] = value
            return value

        def get_cell_cost(cx, cy):
            key = (cx, cy)
            value = cell_cost.get(key)
            if value is None:
                value = self._terrain_cost(cell_center(key), col_mask)
                if vehicles:
                    center = cell_center(key)
                    inflate = max(6.0, step * 0.5)
                    if any(
                        self._point_in_vehicle(center, vehicle, inflate)
                        for vehicle in vehicles
                    ):
                        value += self.COST_VEHICLE
                cell_cost[key] = value
            return value

        start_cell = self.nearest_walkable_cell(
            start, origin_x, origin_y, cols, rows, step, is_walkable
        )
        goal_cell = self.nearest_walkable_cell(
            goal, origin_x, origin_y, cols, rows, step, is_walkable
        )
        if start_cell is None or goal_cell is None:
            return (
                [goal]
                if self.can_stand(goal, col_mask, self.NAV_CLEARANCE)
                else []
            )

        def heuristic(cell):
            dx = abs(cell[0] - goal_cell[0])
            dy = abs(cell[1] - goal_cell[1])
            return (dx + dy) + (math.sqrt(2.0) - 2.0) * min(dx, dy)

        open_heap = [(heuristic(start_cell), 0, start_cell)]
        counter = 1
        came_from: dict[tuple[int, int], tuple[int, int]] = {}
        cost = {start_cell: 0.0}
        closed: set[tuple[int, int]] = set()
        neighbours = (
            (-1, 0), (1, 0), (0, -1), (0, 1),
            (-1, -1), (-1, 1), (1, -1), (1, 1),
        )
        found = False
        while open_heap:
            _, _, current = heapq.heappop(open_heap)
            if current in closed:
                continue
            if current == goal_cell:
                found = True
                break
            closed.add(current)
            for dx, dy in neighbours:
                nx, ny = current[0] + dx, current[1] + dy
                if not is_walkable(nx, ny):
                    continue
                if dx and dy:
                    # Do not squeeze diagonally between two wall cells.
                    if not is_walkable(current[0] + dx, current[1]):
                        continue
                    if not is_walkable(current[0], current[1] + dy):
                        continue
                step_cost = (math.sqrt(2.0) if dx and dy else 1.0) * get_cell_cost(nx, ny)
                neighbour = (nx, ny)
                tentative = cost[current] + step_cost
                if tentative < cost.get(neighbour, float("inf")):
                    cost[neighbour] = tentative
                    came_from[neighbour] = current
                    heapq.heappush(
                        open_heap,
                        (
                            tentative + heuristic(neighbour),
                            counter,
                            neighbour,
                        ),
                    )
                    counter += 1
        if not found:
            return (
                [goal]
                if self.can_stand(goal, col_mask, self.NAV_CLEARANCE)
                else []
            )
        cells = [goal_cell]
        while cells[-1] != start_cell:
            cells.append(came_from[cells[-1]])
        cells.reverse()
        points = [cell_center(cell) for cell in cells]
        points.append(goal)
        return self.simplify_path(points, col_mask)

    def nearest_walkable_cell(
        self, point, origin_x, origin_y, cols, rows, step, is_walkable
    ):
        """Map a world point to the nearest nav-grid cell that can be stood on."""
        gx = int(round((point.x - origin_x) / step))
        gy = int(round((point.y - origin_y) / step))
        gx = max(0, min(cols - 1, gx))
        gy = max(0, min(rows - 1, gy))
        for radius in range(0, 13):
            for dx in range(-radius, radius + 1):
                for dy in range(-radius, radius + 1):
                    if max(abs(dx), abs(dy)) != radius:
                        continue
                    cx, cy = gx + dx, gy + dy
                    if is_walkable(cx, cy):
                        return (cx, cy)
        return None

    def simplify_path(self, points, col_mask) -> list[pygame.Vector2]:
        """Drop waypoints that are visible from a farther point (string pull)."""
        if len(points) <= 2:
            return points
        result = [points[0]]
        index = 0
        last = len(points) - 1
        while index < last:
            furthest = index + 1
            for probe in range(last, index, -1):
                if self._path_clear(points[index], points[probe], col_mask):
                    furthest = probe
                    break
            result.append(points[furthest])
            index = furthest
        return result


def _actor_velocity_step(velocity, direction, speed, dt):
    """Shared acceleration and braking for on-foot actors, in pixels per second."""
    desired = pygame.Vector2(direction)
    if desired.length_squared():
        desired = desired.normalize() * speed
    change = desired - velocity
    limit = (600.0 if desired.length_squared() else 480.0) * max(0.0, dt)
    if change.length_squared() > limit * limit:
        change.scale_to_length(limit) if limit else change.update(0, 0)
    return pygame.Vector2(velocity) + change


def _actor_turn(angle, target, dt, rate=720.0):
    """Turn along the shortest arc at the same rate for all on-foot actors."""
    difference = (target - angle + 180.0) % 360.0 - 180.0
    limit = rate * max(0.0, dt)
    return (angle + max(-limit, min(limit, difference))) % 360.0


def _point_hits_vehicle(pos, vehicle, radius: float = 0.0) -> bool:
    """Check whether a point/circle overlaps a vehicle's rotated sprite mask."""
    vpos = getattr(vehicle, "pos", None)
    if vpos is None:
        return False
    pos = pygame.Vector2(pos)
    mask = traffic._vehicle_mask(vehicle)
    if mask.count() > 0:
        rect = traffic._rotated_car_rect(vehicle, vpos)
        r = max(0, int(round(radius)))
        if not rect.inflate(r * 2 + 2, r * 2 + 2).collidepoint(round(pos.x), round(pos.y)):
            return False
        if r == 0:
            lx = round(pos.x) - rect.left
            ly = round(pos.y) - rect.top
            w, h = mask.get_size()
            return 0 <= lx < w and 0 <= ly < h and bool(mask.get_at((lx, ly)))
        circle_mask = _circle_mask_for_radius(r)
        offset = (round(pos.x) - r - rect.left, round(pos.y) - r - rect.top)
        return mask.overlap(circle_mask, offset) is not None

    # Fallback to OBB with the correct rotation sign for player vs NPC vehicles.
    angle = float(getattr(vehicle, "angle", 0))
    sign = -1.0 if hasattr(vehicle, "target_node") else 1.0
    local = (pos - pygame.Vector2(vpos)).rotate(sign * angle)
    dx = max(abs(local.x) - 46.0, 0.0)
    dy = max(abs(local.y) - 22.0, 0.0)
    return dx * dx + dy * dy < max(1.0, radius) ** 2


def _actor_can_stand(pos, col_mask, vehicles):
    if col_mask is not None:
        x, y = int(pos.x), int(pos.y)
        if not col_mask.get_rect().collidepoint(x, y) or _is_solid_pixel(col_mask.get_at((x, y))):
            return False
    for vehicle in vehicles or ():
        if not getattr(vehicle, "is_alive", True):
            continue
        if _point_hits_vehicle(pos, vehicle, radius=0.0):
            return False
    return True


def _vehicle_exit_position(vehicle, col_mask, vehicles):
    """Find a pedestrian-sized space beside a vehicle."""
    forward = traffic._forward(float(vehicle.angle))
    side = pygame.Vector2(-forward.y, forward.x)
    for distance in (50, 65, 80, 100):
        for sign in (1, -1):
            pos = pygame.Vector2(vehicle.pos) + side * distance * sign
            if _pedestrian_path_clear(pos, pos, col_mask, 9, vehicles):
                return pos
    return None


@lru_cache(maxsize=32)
def _circle_mask_for_radius(radius: int) -> pygame.Mask:
    """Return a cached filled-circle mask for accurate actor-vs-sprite collision."""
    r = max(1, int(radius))
    diameter = r * 2 + 1
    surf = pygame.Surface((diameter, diameter), pygame.SRCALPHA)
    pygame.draw.circle(surf, (255, 255, 255, 255), (r, r), r)
    return pygame.mask.from_surface(surf)


def _push_actors_on_contact(start_pos, desired_pos, col_mask, vehicles, actors) -> None:
    """Nudge pushable actors (e.g. Copper) when the player walks into their hitbox."""
    if not actors:
        return
    start = pygame.Vector2(start_pos)
    move_delta = pygame.Vector2(desired_pos) - start
    if move_delta.length_squared() < 1e-8:
        return
    for actor in actors:
        if not (hasattr(actor, "overlaps_circle") and hasattr(actor, "push_from_player")):
            continue
        actor_radius = 12.0 if getattr(actor, "_scene", "CITY") == "HOUSE" else 5.0
        if (
            move_delta.dot(pygame.Vector2(actor.pos) - start) > 0
            and actor.overlaps_circle(desired_pos, actor_radius)
        ):
            actor.push_from_player(move_delta, col_mask, vehicles)


def _actor_slide(start, destination, col_mask, vehicles, *, actors=(), separation=18.0):
    """Move in short steps, sliding along walls and keeping space between actors."""
    current = pygame.Vector2(start)
    delta = pygame.Vector2(destination) - current
    steps = max(1, math.ceil(delta.length() / 4.0))
    step = delta / steps
    point_actors = []
    mask_actors = []
    for actor in actors:
        if hasattr(actor, "overlaps_circle"):
            mask_actors.append(actor)
        else:
            point_actors.append(pygame.Vector2(actor))

    def can_step(candidate):
        if not _actor_can_stand(candidate, col_mask, vehicles):
            return False
        for pos in point_actors:
            distance = candidate.distance_squared_to(pos)
            if distance < separation ** 2 and distance < current.distance_squared_to(pos) - 1e-6:
                return False
            if distance < separation ** 2 and current.distance_squared_to(pos) >= separation ** 2:
                return False
        for actor in mask_actors:
            actor_radius = 12.0 if getattr(actor, "_scene", "CITY") == "HOUSE" else 5.0
            if actor.overlaps_circle(candidate, actor_radius):
                if not actor.overlaps_circle(current, actor_radius):
                    return False
                if candidate.distance_squared_to(actor.pos) < current.distance_squared_to(actor.pos) - 1e-6:
                    return False
        return True

    for _ in range(steps):
        if can_step(current + step):
            current += step
            continue
        for axis in (pygame.Vector2(step.x, 0), pygame.Vector2(0, step.y)):
            if axis.length_squared() and can_step(current + axis):
                current += axis
    return current


_HOUSE_ACTOR_SPRITE_SIZE = 48


def _draw_interior_actor_sprite(screen, sprite, center, angle, zoom):
    """Draw indoor actors using Atom's original rotation and scaling."""
    rotated = pygame.transform.rotate(sprite, -angle)
    if zoom != 1.0:
        rotated = pygame.transform.smoothscale(
            rotated, (max(1, int(rotated.get_width() * zoom)),
                      max(1, int(rotated.get_height() * zoom)))
        )
    screen.blit(rotated, rotated.get_rect(center=center))


class CompanionAI:
    """Reusable follow-the-player companion brain with hysteresis state machine + breadcrumbs.

    State machine (hysteresis):
    - IDLE: dist < 55px, trail cleared, companion waits near player
    - FOLLOW: dist > 85px, follows breadcrumbs trail (recorded every 40px, max 25 points)
    - WAIT_FAR: dist > 500px, stops and waits, shows "Return to Copper" prompt,
      GPS marker points to companion
    - IN_CAR: riding as passenger

    Breadcrumbs: player records (x,y) every 40px into deque(maxlen=25).
    Midi moves to freshest trail point with LOS via _slide_move (separate X/Y).
    Combat assist: when < 380px to living enemies, Midi fires from base pistol
    with smooth rotation toward target.
    """

    SPRITE_SIZE = 16
    COLLISION_RADIUS = 4
    BASE_SPEED = 170.0  # px/s
    SPRINT_MULTIPLIER = 1.65
    TURN_RATE = 720.0  # deg/s
    AIM_TURN_RATE = 540.0  # deg/s for combat aiming
    
    # Breadcrumbs trail settings
    TRAIL_MAX_POINTS = 25
    TRAIL_RECORD_DIST = 40.0  # record player position every 40px
    
    # Hysteresis distance thresholds (pixels)
    IDLE_TO_FOLLOW_DIST = 85.0   # IDLE -> FOLLOW when player gets this far
    FOLLOW_TO_IDLE_DIST = 55.0   # FOLLOW -> IDLE when player comes this close (trail cleared)
    MAX_FOLLOW_DIST = 500.0      # FOLLOW -> WAIT_FAR when beyond this
    RESUME_FOLLOW_DIST = 450.0   # WAIT_FAR -> FOLLOW when within this
    
    # Car entry
    CAR_ENTRY_DIST = 220.0  # run to car when player in car within this distance
    CAR_ENTER_DIST = 25.0   # enter car when this close to passenger door
    
    # Combat assist
    COMBAT_ASSIST_RANGE = 380.0  # help shoot enemies within this range

    # Step-aside reaction when player approaches closely while idle
    STEP_ASIDE_CHANCE = 0.18
    STEP_ASIDE_COOLDOWN = 2.5
    STEP_ASIDE_DISTANCE = 5.0
    STEP_ASIDE_SPEED = 40.0
    PUSH_FACTOR = 0.65
    
    # Companion name for "Return to..." prompt (localized)
    COMPANION_NAME_KEY = "name_copper"  # translation key for companion name
    COMPANION_ACCENT_COLOR = (255, 140, 50)  # #FF8C32 - orange/copper color
    
    # State enum
    STATE_IDLE = "idle"
    STATE_FOLLOW = "follow"
    STATE_WAIT_FAR = "wait_far"
    STATE_IN_CAR = "in_car"
    STATE_CAR_ENTRY = "car_entry"

    def __init__(
        self,
        position=None,
        *,
        speed: float = 120.0,
        follow_distance: float = 65.0,
        side_offset: float = 22.0,
        personal_space: float = 52.0,
        catch_up_distance: float = 450.0,
    ):
        self.pos = pygame.Vector2(position if position is not None else (0, 0))
        self.in_car = False
        self._prev_in_car = False
        self._scene = "CITY"
        self._avoid_position = None
        self._actor_clearance = 18.0
        self.speed = float(speed)
        self.follow_distance = float(follow_distance)
        self.side_offset = float(side_offset)
        self.personal_space = float(personal_space)
        self.catch_up_distance = float(catch_up_distance)
        self.nav: dict[str, object] = {"path": [], "goal": None, "timer": 0.0}
        
        # Physics state
        self.velocity = pygame.Vector2(0, 0)
        self.angle = 0.0          # body angle (movement direction)
        self.move_angle = 0.0
        self.render_angle = self.angle - 90.0
        self.turn_rate = self.TURN_RATE
        self.aim_angle = 0.0      # separate aim angle for combat

        # Breadcrumbs trail (deque for O(1) append/pop)
        self._player_trail: collections.deque[pygame.Vector2] = collections.deque(maxlen=self.TRAIL_MAX_POINTS)
        self._last_trail_pos: pygame.Vector2 | None = None

        # Car entry state
        self._player_entered_car = False
        self._target_car = None

        # State machine
        self._state = self.STATE_IDLE
        self._prev_state = self.STATE_IDLE

        # Distance warning / GPS override state
        self._is_waiting_for_player = False
        self._gps_override_active = False

        # Combat assist state
        self._combat_target: pygame.Vector2 | None = None
        self._combat_cooldown = 0.0
        self._last_shot_time = 0.0

        # Load sprite
        self.original_image: pygame.Surface | None = None
        self.image: pygame.Surface | None = None
        self._interior_sprite_source = None
        self._interior_sprite = None
        try:
            raw = load_image("characters/copper.png", alpha=True)
            self.original_image = pygame.transform.scale(raw, (self.SPRITE_SIZE, self.SPRITE_SIZE))
            self.image = self.original_image
        except (pygame.error, OSError):
            pass

        # Pixel-accurate sprite hitbox (cropped to non-transparent bounds) + step-aside state
        self._base_hitbox_surface: pygame.Surface | None = None
        self._hitbox_source_id: int | None = None
        self._hitbox_cache_key: tuple[int | None, str, float] | None = None
        self._cached_hitbox_mask: pygame.Mask | None = None
        self._build_base_hitbox_surface()
        self._step_aside_cooldown: float = 0.0
        self._step_aside_remaining = pygame.Vector2(0, 0)
        self._player_was_close: bool = False
        self._rng = random.Random()

    def eject_from_car(self, exit_pos) -> None:
        """Force the companion out of a parked/stored car at exit_pos."""
        if not self.in_car:
            return
        self.in_car = False
        self._prev_in_car = False
        self._state = self.STATE_IDLE
        self._prev_state = self.STATE_IDLE
        self.velocity.update(0, 0)
        self.pos.update(exit_pos)
        self._player_trail.clear()
        self._last_trail_pos = None
        self._is_waiting_for_player = False
        self._gps_override_active = False
        self._combat_target = None
        self._combat_cooldown = 0.0
        self._player_entered_car = False
        self._target_car = None

    def _build_base_hitbox_surface(self) -> None:
        """Crop Copper's sprite to its opaque silhouette (or narrow oval fallback)."""
        source = self.original_image
        self._hitbox_source_id = id(source) if source is not None else None
        self._hitbox_cache_key = None
        self._cached_hitbox_mask = None
        if source is not None:
            bbox = source.get_bounding_rect()
            if bbox.width > 0 and bbox.height > 0:
                self._base_hitbox_surface = source.subsurface(bbox).copy()
                return
        fallback = pygame.Surface((12, 8), pygame.SRCALPHA)
        pygame.draw.ellipse(fallback, (255, 255, 255, 255), fallback.get_rect())
        self._base_hitbox_surface = fallback

    def get_collision_mask(self) -> tuple[pygame.Mask, pygame.Rect]:
        """Return pixel-accurate hitbox mask and world-space rect for Copper's silhouette."""
        source_id = id(self.original_image) if self.original_image is not None else None
        if source_id != self._hitbox_source_id or self._base_hitbox_surface is None:
            self._build_base_hitbox_surface()

        cache_key = (self._hitbox_source_id, self._scene, round(self.render_angle, 1))
        if cache_key != self._hitbox_cache_key or self._cached_hitbox_mask is None:
            surf = self._base_hitbox_surface
            if self._scene == "HOUSE":
                scale = _HOUSE_ACTOR_SPRITE_SIZE / self.SPRITE_SIZE
                surf = pygame.transform.scale(
                    surf,
                    (max(1, round(surf.get_width() * scale)), max(1, round(surf.get_height() * scale))),
                )
            rotated = pygame.transform.rotate(surf, -self.render_angle)
            bbox = rotated.get_bounding_rect()
            if bbox.width > 0 and bbox.height > 0:
                rotated = rotated.subsurface(bbox)
            self._cached_hitbox_mask = pygame.mask.from_surface(rotated)
            self._hitbox_cache_key = cache_key

        mask = self._cached_hitbox_mask
        rect = mask.get_rect(center=(round(self.pos.x), round(self.pos.y)))
        return mask, rect

    def get_hitbox_rect(self) -> pygame.Rect:
        """Return tight bounding rect of Copper's silhouette hitbox."""
        _, rect = self.get_collision_mask()
        return rect

    def overlaps_circle(self, center, radius: float = 5.0) -> bool:
        """Check pixel-accurate overlap between Copper's mask and a circular actor body."""
        if self.in_car:
            return False
        mask, rect = self.get_collision_mask()
        r = max(1, int(round(radius)))
        cx, cy = round(center[0]), round(center[1])
        if not rect.inflate(r * 2 + 2, r * 2 + 2).collidepoint(cx, cy):
            return False
        circle_mask = _circle_mask_for_radius(r)
        offset = (cx - r - rect.left, cy - r - rect.top)
        return mask.overlap(circle_mask, offset) is not None

    def push_from_player(self, push_delta, col_mask, vehicles=()) -> pygame.Vector2:
        """Gently nudge Copper in the player's movement direction without entering walls."""
        if self.in_car:
            return pygame.Vector2(0, 0)
        delta = pygame.Vector2(push_delta)
        if delta.length_squared() < 1e-9:
            return pygame.Vector2(0, 0)
        desired = self.pos + delta * self.PUSH_FACTOR
        new_pos = _actor_slide(self.pos, desired, col_mask, vehicles)
        moved = new_pos - self.pos
        self.pos.update(new_pos)
        return moved

    def _start_step_aside(self, player_pos: pygame.Vector2, col_mask, vehicles) -> bool:
        """Pick a valid ~5px side/back step clear of walls."""
        away = self.pos - player_pos
        base_dir = away.normalize() if away.length_squared() > 1e-6 else pygame.Vector2(1, 0)
        side_angles = [60, -60, 90, -90]
        if self._rng.random() < 0.5:
            side_angles = [-60, 60, -90, 90]
        for angle in (*side_angles, 0, 120, -120):
            candidate_dir = base_dir.rotate(angle)
            target = self.pos + candidate_dir * self.STEP_ASIDE_DISTANCE
            slid = _actor_slide(self.pos, target, col_mask, vehicles)
            if slid.distance_to(self.pos) >= 1.5:
                self._step_aside_remaining.update(candidate_dir * self.STEP_ASIDE_DISTANCE)
                return True
        return False

    def change_scene(self, scene, player_pos, col_mask):
        """Move the companion to a walkable position beside the player on a scene change."""
        if scene == self._scene:
            return
        origin = pygame.Vector2(player_pos)
        spacing = 48 if scene == "HOUSE" else 32
        offsets = (
            pygame.Vector2(spacing, 0), pygame.Vector2(-spacing, 0),
            pygame.Vector2(0, 32), pygame.Vector2(0, -32),
            pygame.Vector2(20, 20), pygame.Vector2(-20, 20),
            pygame.Vector2(20, -20), pygame.Vector2(-20, -20),
            pygame.Vector2(),
        )
        destination = next(
            (origin + offset for offset in offsets
             if _actor_can_stand(origin + offset, col_mask, ())
             and _actor_slide(origin, origin + offset, col_mask, ()).distance_squared_to(origin + offset) < 1e-6), origin
        )
        self.pos.update(destination)
        self.velocity.update(0, 0)
        self._clear_trail()
        self.in_car = self._prev_in_car = self._player_entered_car = False
        self._target_car = None
        self._state = self._prev_state = self.STATE_IDLE
        self._is_waiting_for_player = self._gps_override_active = False
        self._scene = scene

    def keep_clear_of_player(self, player_pos, col_mask, dt, minimum=42.0):
        """Step aside when the player walks into the companion indoors."""
        player_pos = pygame.Vector2(player_pos)
        delta = self.pos - player_pos
        distance = delta.length()
        if distance >= minimum or dt <= 0:
            return
        direction = delta / distance if distance > 1e-6 else pygame.Vector2(1, 0)
        step = min(minimum - distance, 300.0 * dt)
        best = self.pos.copy()
        best_distance = distance
        for angle in (0, 45, -45, 90, -90, 135, -135, 180):
            candidate = _actor_slide(self.pos, self.pos + direction.rotate(angle) * step, col_mask, ())
            candidate_distance = candidate.distance_to(player_pos)
            if candidate_distance > best_distance + 1e-6:
                best, best_distance = candidate, candidate_distance
        self.pos.update(best)

    def _can_stand_at(self, pos, col_mask, vehicles) -> bool:
        return _actor_can_stand(pos, col_mask, vehicles)

    def _is_wall_pixel(self, col_mask, x, y) -> bool:
        try:
            pixel = col_mask.get_at((x, y))
            return _is_solid_pixel(pixel)
        except Exception:
            return False

    def _check_vehicle_collision(self, pos, vehicle) -> bool:
        """Match the player's car-collision mask accurately at any rotation."""
        try:
            return _point_hits_vehicle(pos, vehicle, radius=0.0)
        except Exception:
            return False

    def _slide_move(self, desired_pos, col_mask, vehicles) -> pygame.Vector2:
        actors = () if self._avoid_position is None else (self._avoid_position,)
        return _actor_slide(self.pos, desired_pos, col_mask, vehicles,
                            actors=actors, separation=self._actor_clearance)

    def _smooth_rotate(self, target_angle: float, dt: float, turn_rate: float | None = None) -> None:
        """Smoothly rotate toward target angle using shortest arc."""
        rate = turn_rate if turn_rate is not None else self.turn_rate
        self.angle = _actor_turn(self.angle, target_angle, dt, rate)
        # Convert the movement heading to Atom's sprite rotation convention.
        self.render_angle = self.angle - 90.0

    def _smooth_rotate_aim(self, target_angle: float, dt: float) -> None:
        """Smoothly rotate aim angle toward target (for combat)."""
        diff = (target_angle - self.aim_angle + 180) % 360 - 180
        max_turn = self.AIM_TURN_RATE * dt
        if abs(diff) <= max_turn:
            self.aim_angle = target_angle
        else:
            self.aim_angle += math.copysign(max_turn, diff)
        self.aim_angle %= 360

    def _update_player_trail(self, player_pos: pygame.Vector2) -> None:
        """Record player position every TRAIL_RECORD_DIST pixels (40px) into deque."""
        if self._last_trail_pos is None:
            self._player_trail.append(pygame.Vector2(player_pos))
            self._last_trail_pos = pygame.Vector2(player_pos)
        else:
            dist = player_pos.distance_to(self._last_trail_pos)
            if dist >= self.TRAIL_RECORD_DIST:
                self._player_trail.append(pygame.Vector2(player_pos))
                self._last_trail_pos = pygame.Vector2(player_pos)

    def _clear_trail(self) -> None:
        """Clear the breadcrumbs trail (used when transitioning to IDLE)."""
        self._player_trail.clear()
        self._last_trail_pos = None

    def _has_line_of_sight(self, start: pygame.Vector2, end: pygame.Vector2, col_mask) -> bool:
        """Check clear line of sight between two points (no walls)."""
        if col_mask is None:
            return True
        direction = end - start
        distance = direction.length()
        if distance <= 1e-6:
            return True
        direction = direction.normalize()
        steps = max(1, int(distance / 8.0))
        for i in range(steps + 1):
            t = i / steps if steps > 0 else 0
            check_pos = start + direction * distance * t
            x, y = int(check_pos.x), int(check_pos.y)
            if not col_mask.get_rect().collidepoint(x, y):
                return False
            if self._is_wall_pixel(col_mask, x, y):
                return False
        return True

    def _find_trail_target(self, player_pos: pygame.Vector2, col_mask, vehicles) -> pygame.Vector2 | None:
        """Find the freshest trail point with clear LOS from companion.
        No fixed follow distance - just the freshest reachable point."""
        if not self._player_trail:
            return None
        
        best_target = None
        best_score = -1.0
        
        # Search from freshest to oldest
        for i in range(len(self._player_trail) - 1, -1, -1):
            trail_point = self._player_trail[i]
            
            # Must have line of sight from companion
            if not self._has_line_of_sight(self.pos, trail_point, col_mask):
                continue
            
            # Must be walkable
            if not self._can_stand_at(trail_point, col_mask, vehicles):
                continue
            
            # Score: prefer fresher points (higher index = fresher)
            freshness_score = i / len(self._player_trail)
            score = freshness_score
            
            if score > best_score:
                best_score = score
                best_target = trail_point
        
        return best_target

    def _find_passenger_door_pos(self, car, col_mask, vehicles):
        """Return a clear position beside the passenger door, if one exists."""
        return _safe_car_exit_position(None, car, col_mask, vehicles)

    def exit_position(self, car, navigator, col_mask, vehicles=(), avoid_positions=()):
        return _safe_car_exit_position(None, car, col_mask, vehicles, avoid_positions)

    def _check_vehicle_collision_on_segment(self, start_pos, end_pos, vehicles) -> bool:
        """Check if segment intersects any vehicle collision box."""
        return WorldNavigator._segment_blocked_by_vehicles(start_pos, end_pos, vehicles)

    def _transition_state(self, new_state: str) -> None:
        """Handle state transitions with side effects."""
        if new_state == self._state:
            return
        self._prev_state = self._state
        self._state = new_state
        
        # Side effects on state entry
        if new_state == self.STATE_IDLE:
            self._clear_trail()  # Clear trail when entering IDLE
            self._is_waiting_for_player = False
            self._gps_override_active = False
        elif new_state == self.STATE_WAIT_FAR:
            self._is_waiting_for_player = True
            self._gps_override_active = True
        elif new_state == self.STATE_FOLLOW:
            self._is_waiting_for_player = False
            self._gps_override_active = False
        elif new_state == self.STATE_IN_CAR:
            self._is_waiting_for_player = False
            self._gps_override_active = False
        elif new_state == self.STATE_CAR_ENTRY:
            self._is_waiting_for_player = False
            self._gps_override_active = False

    def update(self, dt, atom, car, in_car, navigator, col_mask, vehicles=(), enemies=()) -> None:
        """Advance the companion for one frame with hysteresis state machine.
        
        Breadcrumbs system (after mission activation):
        - Every 40px Atom records his position into deque(maxlen=25)
        - Midi follows trail at player's speed, sliding to nearest point with LOS
        - Like "Zhiguli" - line of sight check to trail points
        - When reaching point, continues to next trail point (repeats player's path)
        - Minimum distance to player: 20px (won't crowd closer)
        - Hysteresis states: IDLE (<55px), FOLLOW (>85px), WAIT_FAR (>500px)
        - Combat assist: <380px to enemies, fires base pistol with smooth aim
        """
        vehicles = vehicles or []
        enemies = enemies or []
        player_pos = pygame.Vector2(atom.pos)
        self._avoid_position = player_pos
        self._actor_clearance = 42.0 if self._scene == "HOUSE" else 18.0
        dist_to_player = self.pos.distance_to(player_pos)
        if self._step_aside_cooldown > 0.0 and dt > 0.0:
            self._step_aside_cooldown = max(0.0, self._step_aside_cooldown - dt)
        
        # Update breadcrumbs trail (only after mission started, i.e., not in IDLE before activation)
        # The trail is recorded when in FOLLOW or WAIT_FAR states
        if self._state in (self.STATE_FOLLOW, self.STATE_WAIT_FAR, self.STATE_CAR_ENTRY):
            self._update_player_trail(player_pos)
        
        # Handle car entry/exit transitions (edge detection) - highest priority
        if in_car and not self._prev_in_car:
            # Player just entered the car: companion runs to passenger door
            self._player_entered_car = True
            self._target_car = car
            self.in_car = False
            self._prev_in_car = True
            self._transition_state(self.STATE_CAR_ENTRY)
            return
        
        if not in_car and self._prev_in_car:
            # Player just exited the car: companion steps out
            if self.in_car:
                exit_pos = self.exit_position(car, navigator, col_mask, vehicles, (player_pos,))
                if exit_pos is None:
                    # Stay seated until there is room to step out.
                    self.pos.update(car.pos)
                    return
                self.pos.update(exit_pos)
            self.in_car = False
            self._player_entered_car = False
            self._target_car = None
            self._transition_state(self.STATE_FOLLOW)
            self._prev_in_car = False
            return
        
        self._prev_in_car = in_car
        
        # Combat assist: find nearest living enemy within range
        combat_target = None
        min_enemy_dist = float('inf')
        for enemy in enemies:
            if not getattr(enemy, "is_alive", False):
                continue
            edist = self.pos.distance_to(enemy.pos)
            if edist < self.COMBAT_ASSIST_RANGE and edist < min_enemy_dist:
                min_enemy_dist = edist
                combat_target = pygame.Vector2(enemy.pos)
        
        # State transitions based on distance (hysteresis)
        if self._state == self.STATE_IDLE:
            if dist_to_player > self.IDLE_TO_FOLLOW_DIST:
                self._transition_state(self.STATE_FOLLOW)
        elif self._state == self.STATE_FOLLOW:
            if dist_to_player > self.MAX_FOLLOW_DIST:
                self._transition_state(self.STATE_WAIT_FAR)
            elif dist_to_player < self.FOLLOW_TO_IDLE_DIST:
                self._transition_state(self.STATE_IDLE)
        elif self._state == self.STATE_WAIT_FAR:
            if dist_to_player <= self.RESUME_FOLLOW_DIST:
                self._transition_state(self.STATE_FOLLOW)
        elif self._state == self.STATE_CAR_ENTRY:
            if dist_to_player > self.CAR_ENTRY_DIST + 50:  # Player drove away
                self._player_entered_car = False
                self._target_car = None
                self._transition_state(self.STATE_FOLLOW)
        
        # Car entry check (when not already in car entry mode)
        if in_car and self._state not in (self.STATE_CAR_ENTRY, self.STATE_IN_CAR):
            if dist_to_player <= self.CAR_ENTRY_DIST:
                self._player_entered_car = True
                self._target_car = car
                self._transition_state(self.STATE_CAR_ENTRY)
        
        # Execute state behavior
        if self._state == self.STATE_IDLE:
            self.velocity.update(0, 0)
            # Smooth ~5px step-aside with 15-20% chance and 2.5s cooldown when player approaches closely
            close_threshold = 44.0 if self._scene == "HOUSE" else 16.0
            is_close = dist_to_player <= close_threshold
            if (
                is_close
                and not self._player_was_close
                and self._step_aside_cooldown <= 0.0
                and self._step_aside_remaining.length_squared() < 1e-6
                and not self.in_car
            ):
                if self._rng.random() < self.STEP_ASIDE_CHANCE:
                    if self._start_step_aside(player_pos, col_mask, vehicles):
                        self._step_aside_cooldown = self.STEP_ASIDE_COOLDOWN
            self._player_was_close = is_close

            if self._step_aside_remaining.length_squared() > 1e-6 and dt > 0.0:
                step_len = min(self._step_aside_remaining.length(), self.STEP_ASIDE_SPEED * dt)
                step_vec = self._step_aside_remaining.normalize() * step_len
                new_pos = _actor_slide(self.pos, self.pos + step_vec, col_mask, vehicles)
                if new_pos.distance_to(self.pos) < 0.05:
                    self._step_aside_remaining.update(0, 0)
                else:
                    self.pos.update(new_pos)
                    self._step_aside_remaining -= step_vec

            # Wait at garage/start position - don't follow, don't record trail
            # Face player direction if they're nearby
            if dist_to_player > 1.0:
                to_player = (player_pos - self.pos).normalize()
                target_angle = math.degrees(math.atan2(to_player.y, to_player.x))
                self._smooth_rotate(target_angle, dt)
                self.move_angle = target_angle
                self.render_angle = self.angle - 90.0
            return
        
        elif self._state == self.STATE_WAIT_FAR:
            self.velocity.update(0, 0)
            # Stop and wait, face player
            if dist_to_player > 1.0:
                to_player = (player_pos - self.pos).normalize()
                target_angle = math.degrees(math.atan2(to_player.y, to_player.x))
                self._smooth_rotate(target_angle, dt)
                self.move_angle = target_angle
                self.render_angle = self.angle - 90.0
            # Combat assist even while waiting
            if combat_target:
                self._handle_combat_assist(combat_target, dt)
            return
        
        elif self._state == self.STATE_CAR_ENTRY:
            # Run to passenger door
            if self._target_car is not None:
                target_pos = self._find_passenger_door_pos(self._target_car, col_mask, vehicles)
                if target_pos is None:
                    self.velocity.update(0, 0)
                    return
                dist_to_target = self.pos.distance_to(target_pos)
                
                if dist_to_target < self.CAR_ENTER_DIST:
                    # Close enough to passenger door - enter car
                    car_pos = pygame.Vector2(self._target_car.pos)
                    self.in_car = True
                    self._player_entered_car = False
                    self._target_car = None
                    self._transition_state(self.STATE_IN_CAR)
                    self.pos.update(car_pos)
                    return
                
                # Sprint to passenger door
                move_speed = self.speed * self.SPRINT_MULTIPLIER
                to_target = target_pos - self.pos
                if to_target.length() > 2.0:
                    move_dir = to_target.normalize()
                    target_move_angle = math.degrees(math.atan2(move_dir.y, move_dir.x))
                    self._smooth_rotate(target_move_angle, dt)
                    self.move_angle = target_move_angle
                    self.render_angle = self.angle - 90.0
                    
                    self.velocity = _actor_velocity_step(self.velocity, move_dir, move_speed, dt)
                    desired_pos = self.pos + self.velocity * dt
                    self.pos.update(self._slide_move(desired_pos, col_mask, vehicles))
            return
        
        elif self._state == self.STATE_IN_CAR:
            # Already in the car - ride along with it
            self.pos.update(car.pos)
            self.in_car = True
            # Face forward (car direction)
            self.move_angle = getattr(car, "angle", 0)
            self.render_angle = self.move_angle - 90.0
            return
        
        elif self._state == self.STATE_FOLLOW:
            target = self._find_trail_target(player_pos, col_mask, vehicles)
            if target is None or dt <= 0:
                self.velocity.update(0, 0)
                return
            delta = target - self.pos
            distance = delta.length()
            if distance < 1e-6:
                self.velocity.update(0, 0)
                return
            speed = self.speed
            self.velocity = _actor_velocity_step(self.velocity, delta, speed, dt)
            step = self.velocity * dt
            self.pos.update(self._slide_move(self.pos + step, col_mask, vehicles))
            if step.length_squared() > 1e-8:
                target_angle = math.degrees(math.atan2(step.y, step.x))
                self._smooth_rotate(target_angle, dt)
                self.move_angle = self.angle
                self.render_angle = self.angle - 90.0
            if combat_target:
                self._handle_combat_assist(combat_target, dt)
            
            # Never crowd/push the player (minimum 20px)
            if 0.0 < dist_to_player < 20.0:
                away_dir = (self.pos - player_pos).normalize()
                step = away_dir * min(120.0 * dt, 20.0 - dist_to_player)
                self.pos.update(navigator.move_point(self.pos, step, col_mask))
                self.pos = self._slide_move(self.pos, col_mask, vehicles)
            return

    def _handle_combat_assist(self, target_pos: pygame.Vector2, dt: float) -> None:
        """Handle combat assist: aim and shoot at target with base pistol."""
        to_target = target_pos - self.pos
        if to_target.length() < 1.0:
            return
        
        # Smooth aim rotation (separate from body rotation)
        target_aim_angle = math.degrees(math.atan2(to_target.y, to_target.x))
        self._smooth_rotate_aim(target_aim_angle, dt)
        
        # Fire rate: base pistol fire_delay = 1.0s
        import time
        now = time.monotonic()
        if now - self._last_shot_time >= 1.0:  # pistol fire_delay
            self._last_shot_time = now
            self._combat_target = target_pos
            # Actual projectile creation is handled by the mission/caller
            # This just tracks that we're ready to fire

    def draw(self, screen, offset_x: float, offset_y: float, zoom=1.0) -> None:
        """Draw companion sprite with rotation."""
        if self.in_car:
            return  # Not visible when in car
        
        center = (round(self.pos.x + offset_x), round(self.pos.y + offset_y))
        
        if self.image is not None and self.original_image is not None:
            if zoom == 1.0:
                draw_atom_character(
                    screen, center[0], center[1], self.original_image, self.render_angle
                )
            else:
                if self._interior_sprite_source is not self.original_image:
                    self._interior_sprite = pygame.transform.scale(
                        self.original_image, (_HOUSE_ACTOR_SPRITE_SIZE, _HOUSE_ACTOR_SPRITE_SIZE)
                    )
                    self._interior_sprite_source = self.original_image
                _draw_interior_actor_sprite(
                    screen, self._interior_sprite, center, self.render_angle, zoom
                )
        else:
            # Fallback when the sprite failed to load (non-orange marker)
            pygame.draw.circle(screen, (120, 190, 255), center, self.COLLISION_RADIUS)
            pygame.draw.circle(screen, (220, 235, 245), center, 6)


def _has_witness(position, npc_cars, pedestrians, col_mask, exclude=None):
    position = pygame.Vector2(position)
    if any(
        police is not exclude
        and getattr(police, "is_police", False)
        and getattr(police, "is_alive", True)
        and police.pos.distance_to(position) <= 700.0
        and _has_clear_line_of_sight(position, police.pos, col_mask)
        for police in npc_cars
    ):
        return True
    for witness in (*npc_cars, *pedestrians):
        if (
            witness is None
            or witness is exclude
            or not getattr(witness, "is_alive", True)
            or getattr(witness, "is_police", False)
        ):
            continue
        witness_pos = getattr(witness, "pos", None)
        if witness_pos is not None and witness_pos.distance_to(position) <= 260.0:
            if (
                _has_clear_line_of_sight(position, witness_pos, col_mask)
                and random.random() < 0.5
            ):
                return True
    return False


def _apply_collision_penalty(wanted, car, *, witnessed=False):
    """Apply a witnessed traffic fine or escalate an assault on police."""
    if not getattr(car, "collision_fine_pending", False):
        return False
    car.collision_fine_pending = False
    if getattr(car, "collision_type", None) not in ("vehicle", "pedestrian"):
        return False
    entity = getattr(car, "collision_entity", None)
    if getattr(entity, "is_police", False) and car.collision_type == "vehicle":
        wanted.raise_level(2, reason="assault")
        return True
    if getattr(entity, "is_police", False):
        wanted.raise_level(3, reason="assault")
        return True
    if getattr(car, "collision_type", None) == "pedestrian":
        wanted.raise_level(3, reason="assault")
        return True
    return bool(
        wanted.report_administrative_fine(
            random.randint(150, 300), "damage", witnessed=witnessed
        )
    )


def _traffic_car_visible(car, camera, viewport_size, zoom, focus_position):
    width, height = viewport_size
    zoomed_width = max(width, int(width * zoom))
    zoomed_height = max(height, int(height * zoom))
    focus = camera.world_to_screen(focus_position)
    focus_x = max(0, min(int(focus.x * zoom - width / 2), zoomed_width - width))
    focus_y = max(0, min(int(focus.y * zoom - height / 2), zoomed_height - height))
    screen_pos = camera.world_to_screen(car.pos)
    screen_x = screen_pos.x * zoom - focus_x
    screen_y = screen_pos.y * zoom - focus_y
    return -100 <= screen_x <= width + 100 and -100 <= screen_y <= height + 100


def _despawn_stalled_traffic(
    npc_cars, camera, viewport_size, zoom, focus_position, frame_scale=1.0
):
    despawned = []
    for npc in npc_cars:
        if not getattr(npc, "is_alive", True) or getattr(npc, "is_police", False):
            continue
        visible = _traffic_car_visible(npc, camera, viewport_size, zoom, focus_position)
        stalled = (
            abs(getattr(npc, "current_speed", 0.0)) * 60.0 < 5.0
            or getattr(npc, "reverse_timer", 0.0) > 0.0
        )
        if visible or not stalled:
            npc.offscreen_stuck_timer = 0.0
        else:
            npc.offscreen_stuck_timer = (
                getattr(npc, "offscreen_stuck_timer", 0.0) + max(0.0, frame_scale)
            )
        if npc.offscreen_stuck_timer >= 4.0 * 60:
            despawned.append(npc)
    for npc in despawned:
        npc.is_alive = False
        npc.death_timer = 0.0
    if despawned:
        npc_cars[:] = [npc for npc in npc_cars if npc not in despawned]
    return len(despawned)


def _retire_distant_civilians(cars, camera, viewport_size, zoom, focus):
    """Retire mature ambient vehicles only when distant and offscreen."""
    cars[:] = [
        car for car in cars
        if (getattr(car, "is_police", False) and not getattr(car, "ambient_traffic", False))
        or not getattr(car, "is_alive", True)
        or getattr(car, "traffic_age_frames", 0.0) < 8 * 60
        or car.pos.distance_squared_to(focus) <= 2200 ** 2
        or _traffic_car_visible(car, camera, viewport_size, zoom, focus)
    ]


def _uwst_sensors(cars):
    patrols = [car for car in cars if getattr(car, "is_uwst", False)
               and getattr(car, "is_alive", True)]
    return (*patrols, *(officer for car in patrols
                        for officer in getattr(car, "deployed_officers", ())
                        if officer.is_alive))


def _update_uwst_patrols(cars, wanted, target, col_mask, frame_scale, officers=None):
    """Maintain the city's active patrols and their deployed units."""
    level = max(0, min(7, wanted.level))
    patrols = [car for car in cars if getattr(car, "is_uwst", False)]
    for car in patrols[:]:
        if (not car.is_alive or len(patrols) > level
                or (col_mask is not None and car.pos.distance_squared_to(target.pos) > 2200 ** 2)):
            cars.remove(car)
            patrols.remove(car)
    if level and wanted.last_known_pos is None:
        wanted.last_known_pos = pygame.Vector2(target.pos)
    while len(patrols) < level:
        nodes = sorted(traffic.TRAFFIC_NODES, key=lambda node:
                       abs(pygame.Vector2(traffic.TRAFFIC_NODES[node]["pos"]).distance_to(target.pos) - 650))
        car = None
        for node in nodes:
            if (col_mask is not None and
                    pygame.Vector2(traffic.TRAFFIC_NODES[node]["pos"]).distance_squared_to(target.pos) > 1700 ** 2):
                continue
            candidate = traffic.PoliceTrafficCar(node, max((c.id for c in cars), default=0) + 1)
            if traffic.can_spawn_traffic_car(candidate, cars, (target.pos,), col_mask):
                car = candidate
                break
        if car is None and col_mask is not None:
            # Long road segments can place the player more than 1700px away
            # from every intersection; spawn a patrol on the road itself.
            patrol = traffic.spawn_local_patrol(
                1, target.pos, cars, (target.pos,), col_mask
            )
            car = patrol[0] if patrol else None
        if car is None:
            break
        car.is_uwst = True
        car.mass = _constants.VEHICLE_CONFIGS["sedan"]["mass"]
        car.deployed_officers = []
        cars.append(car)
        patrols.append(car)
    for car in patrols:
        visible = vision_cone_contains(car, target.pos, col_mask)
        car.has_visual_contact = visible
        car.last_known_pos = (pygame.Vector2(target.pos) if visible
                              else pygame.Vector2(wanted.last_known_pos))
        car.target_car = target
        car.player_target = True
        car.fine_response = False
        car.state = "chasing"
        car.siren_active = True
        close_to_target = min(car.pos.distance_to(car.last_known_pos),
                              car.pos.distance_to(target.pos)) <= 260
        car.deployment_stopped = bool(level >= 2 and (car.deployed_officers or close_to_target))
        if level >= 2 and not car.deployed_officers and close_to_target:
            forward = traffic._forward(car.angle)
            side = pygame.Vector2(-forward.y, forward.x)
            spots = []
            for sign in (1, -1):
                spot = next((
                    car.pos + side * distance * sign
                    for distance in (55, 65, 75, 90, 110)
                    if _pedestrian_path_clear(
                        car.pos + side * distance * sign,
                        car.pos + side * distance * sign, col_mask, 9, cars
                    )
                ), None)
                if spot is None:
                    break
                spots.append(spot)
            if len(spots) == 2:
                car.deployed_officers = [HostileOfficer(pos) for pos in spots]
                car.deployment_stopped = True
                for officer in car.deployed_officers:
                    officer.angle = (car.angle + 180) % 360
                    if officers is not None:
                        officer.activate_combat()
                        officers.append(officer)
        if car.deployment_stopped:
            car.current_speed = car.speed = 0.0
            car.motion_velocity.update(0, 0)
        for officer in (() if officers is not None else getattr(car, "deployed_officers", ())):
            if not officer.is_alive:
                continue
            dt = max(0, frame_scale) / 60
            delta = car.last_known_pos - officer.pos
            velocity = getattr(officer, "_patrol_velocity", pygame.Vector2())
            direction = delta if delta.length() > 25 else pygame.Vector2()
            officer._patrol_velocity = _actor_velocity_step(velocity, direction, 170, dt)
            officer.pos = _actor_slide(officer.pos, officer.pos + officer._patrol_velocity * dt,
                                       col_mask, cars)
            if direction.length_squared():
                officer.angle = _actor_turn(officer.angle,
                    math.degrees(math.atan2(direction.y, direction.x)), dt)


def _assign_police_pursuit(
    npc_cars, player_target, wanted_level, outstanding_fine=0,
    col_mask=None, frame_scale=1.0, use_vision_cones=False,
):
    patrols = [
        npc for npc in npc_cars
        if getattr(npc, "is_police", False)
        and getattr(npc, "is_alive", True)
    ]
    patrols.sort(key=lambda npc: npc.pos.distance_squared_to(player_target.pos))
    response_range = 1200.0 if wanted_level else 700.0
    visible_patrols = []
    searching_patrols = []
    for police in patrols:
        if use_vision_cones:
            visible = vision_cone_contains(police, player_target.pos, col_mask)
        else:
            visible = (
                police.pos.distance_to(player_target.pos) <= response_range
                and _has_clear_line_of_sight(player_target.pos, police.pos, col_mask)
            )
        police.has_visual_contact = visible
        if visible:
            police.last_known_pos = pygame.Vector2(player_target.pos)
            police.search_timer = 0.0
            police.search_expired = False
            visible_patrols.append(police)
        elif (
            wanted_level
            and getattr(police, "player_target", False)
            and not getattr(police, "search_expired", False)
        ):
            searching_patrols.append(police)
            last_known = getattr(police, "last_known_pos", None)
            if (
                last_known is not None
                and police.pos.distance_to(last_known) <= 45.0
            ):
                police.search_timer += max(0.0, frame_scale)
                if police.search_timer >= 4.0 * FPS:
                    police.search_expired = True
            else:
                police.search_timer = 0.0

    patrol_limit = 3 if wanted_level else 1 if outstanding_fine else 0
    active_ids = {id(npc) for npc in visible_patrols[:patrol_limit]}
    if wanted_level:
        active_ids.update(
            id(npc) for npc in searching_patrols
            if not getattr(npc, "search_expired", False)
        )
    for police in patrols:
        if id(police) in active_ids:
            if (
                not wanted_level
                and getattr(police, "fine_response", False)
                and police.state == "fine_stop"
                and police.target_car is player_target
            ):
                continue
            police.target_car = player_target
            police.player_target = True
            police.fine_response = not bool(wanted_level)
            police.state = "chasing"
            police.siren_active = bool(wanted_level)
        elif getattr(police, "player_target", False):
            police.target_car = None
            police.player_target = False
            police.fine_response = False
            police.state = "patrol"
            police.siren_active = False
            police.has_visual_contact = False


def _player_arrested_by_police(npc_cars, player_target, wanted, col_mask=None):
    if not wanted.level:
        return False
    for police in npc_cars:
        if (
            getattr(police, "is_police", False)
            and getattr(police, "is_alive", True)
            and getattr(police, "player_target", False)
            and police.pos.distance_to(player_target.pos)
            <= traffic._safe_stopping_distance(police, player_target) + 10.0
            and _has_clear_line_of_sight(player_target.pos, police.pos, col_mask)
        ):
            wanted.level = 0
            wanted.escape_timer = 0.0
            wanted.vehicle_switch_decay = False
            wanted.add_fine(300, "arrest")
            if hasattr(player_target, "current_speed"):
                player_target.current_speed = 0.0
            if hasattr(player_target, "speed"):
                player_target.speed = 0.0
            if hasattr(player_target, "is_stopped_by_police"):
                player_target.is_stopped_by_police = True
            return True
    return False


WIDTH = _constants.WIDTH
HEIGHT = _constants.HEIGHT
FPS = _constants.FPS
WORLD_WIDTH = _constants.WORLD_WIDTH
WORLD_HEIGHT = _constants.WORLD_HEIGHT
HOUSE_SLEEP_SPOT = _constants.HOUSE_SLEEP_SPOT
HOUSE_ENTRY_SPOT = _constants.HOUSE_ENTRY_SPOT
HOUSE_UZI_TABLE_SCALE = 2.5
HOUSE_UZI_TABLE_OFFSET = (-20, -20)
GUNSHOP_POS = pygame.Vector2(_constants.GUNSHOP_POS)
HOUSE_POS = _constants.HOUSE_CITY_ENTRY_POS
CITY_START_POSITION = _constants.HOUSE_CITY_EXIT_POS
GUNSHOP_RADIUS = _constants.GUNSHOP_RADIUS
GUNSHOP_EXIT_SPOT = pygame.Vector2(352, 0)
GUNSHOP_EXIT_RADIUS = 40
GUNSHOP_ENTRY_SPOT = (352, 40)
GUNSHOP_COUNTER_POS = pygame.Vector2(145, 224)
GUNSHOP_COUNTER_RADIUS = 36
SUPPORTED_LANGUAGES = (
    "English",
    "Українська",
    "Русский",
    "Español",
    "Deutsch",
    "Français",
)

MINIMAP_SIZE = 200
MINIMAP_MARGIN = 30
MINIMAP_RIM_OUTSET = 10
SPEEDOMETER_RADAR_GAP = 12


@lru_cache(maxsize=128)
def _cached_ui_font(name: str | None = None, size: int = 24, bold: bool = False, weight: str | None = None):
    """Reuse UI fonts instead of constructing system fonts during each frame."""
    if weight is None:
        weight = "semibold" if bold else "regular"
    # allow legacy callers that pass name as size-like in some cases? no, keep signature stable
    font_path = _resolve_font_path(weight)
    try:
        font = pygame.font.Font(str(font_path), int(size))
    except (pygame.error, OSError):
        try:
            font = pygame.font.Font(str(_FONT_PATH), int(size))
        except (pygame.error, OSError):
            font = pygame.font.Font(None, int(size))
        if bold and weight in ("regular", "medium"):
            font.set_bold(True)
    return font



_GARAGE_TEXTS = {
    "English": {
        "title": "Garage",
        "empty": "Garage empty",
        "no_vehicles": "No vehicles stored.",
        "leave_hint": "Press Esc to leave the garage.",
        "vehicle": "Vehicle",
        "engine": "Engine",
        "wheels": "Wheels",
        "weight": "Weight",
        "max_speed": "Max speed",
        "handling": "Handling",
        "health": "Health",
        "money": "Money",
        "take": "Take vehicle",
        "leave": "Leave garage",
        "controls": "A/D or ←/→: car | W/↑: engine | S/↓: wheels | E: take | Esc: exit",
        "max": "MAX",
        "kg": "kg",
        "uah": "₭",
        "current_vehicle": "Current vehicle",
        "engine_tiers": ["Factory", "Street Torque", "Sport Cam", "Turbo V6", "Twin Turbo", "Racing Spec"],
        "wheel_tiers": ["Factory", "Rain Grip", "Road Sport", "Track Soft", "Semi Slick", "All Weather"],
    },
    "Українська": {
        "title": "Гараж",
        "empty": "Гараж порожній",
        "no_vehicles": "У гаражі немає машин.",
        "leave_hint": "Натисніть Esc, щоб вийти з гаража.",
        "vehicle": "Машина",
        "engine": "Двигун",
        "wheels": "Колеса",
        "weight": "Вага",
        "max_speed": "Макс. швидкість",
        "handling": "Керованість",
        "health": "Міцність",
        "money": "Гроші",
        "take": "Забрати машину",
        "leave": "Вийти з гаража",
        "controls": "A/D, ←/→: авто | W/↑: двигун | S/↓: колеса | E: забрати | Esc: вихід",
        "max": "МАКС",
        "kg": "кг",
        "uah": "₭",
        "current_vehicle": "Поточна машина",
        "engine_tiers": ["Заводський", "Вуличний", "Спорт-вал", "Турбо V6", "Подвійне турбо", "Гоночний"],
        "wheel_tiers": ["Заводські", "Дощовий хват", "Дорожні спорт", "Трекові м’які", "Напівслік", "Всепогодні"],
    },
    "Русский": {
        "title": "Гараж",
        "empty": "Гараж пуст",
        "no_vehicles": "В гараже нет машин.",
        "leave_hint": "Нажмите Esc, чтобы выйти из гаража.",
        "vehicle": "Машина",
        "engine": "Двигатель",
        "wheels": "Колёса",
        "weight": "Вес",
        "max_speed": "Макс. скорость",
        "handling": "Управляемость",
        "health": "Прочность",
        "money": "Деньги",
        "take": "Забрать машину",
        "leave": "Выйти из гаража",
        "controls": "A/D, ←/→: авто | W/↑: двигатель | S/↓: колёса | E: взять | Esc: выход",
        "max": "МАКС",
        "kg": "кг",
        "uah": "₭",
        "current_vehicle": "Текущая машина",
        "engine_tiers": ["Заводской", "Уличный", "Спорт-вал", "Турбо V6", "Двойное турбо", "Гоночный"],
        "wheel_tiers": ["Заводские", "Дождевой хват", "Дорожные спорт", "Трековые мягкие", "Полуслик", "Всепогодные"],
    },
    "Español": {
        "title": "Garaje",
        "empty": "Garaje vacío",
        "no_vehicles": "No hay vehículos guardados.",
        "leave_hint": "Pulsa Esc para salir del garaje.",
        "vehicle": "Vehículo",
        "engine": "Motor",
        "wheels": "Ruedas",
        "weight": "Peso",
        "max_speed": "Vel. máx.",
        "handling": "Manejo",
        "health": "Salud",
        "money": "Dinero",
        "take": "Tomar vehículo",
        "leave": "Salir del garaje",
        "controls": "A/D, ←/→: coche | W/↑: motor | S/↓: ruedas | E: tomar | Esc: salir",
        "max": "MÁX",
        "kg": "kg",
        "uah": "₭",
        "current_vehicle": "Vehículo actual",
        "engine_tiers": ["Fábrica", "Calle", "Leva sport", "Turbo V6", "Biturbo", "Competición"],
        "wheel_tiers": ["Fábrica", "Agarre lluvia", "Sport ruta", "Pista blanda", "Semislick", "Todo clima"],
    },
    "Deutsch": {
        "title": "Garage",
        "empty": "Garage leer",
        "no_vehicles": "Keine Fahrzeuge abgestellt.",
        "leave_hint": "Esc drücken, um die Garage zu verlassen.",
        "vehicle": "Fahrzeug",
        "engine": "Motor",
        "wheels": "Reifen",
        "weight": "Gewicht",
        "max_speed": "Höchstgeschw.",
        "handling": "Handling",
        "health": "Zustand",
        "money": "Geld",
        "take": "Fahrzeug nehmen",
        "leave": "Garage verlassen",
        "controls": "A/D, ←/→: Auto | W/↑: Motor | S/↓: Reifen | E: nehmen | Esc: raus",
        "max": "MAX",
        "kg": "kg",
        "uah": "₭",
        "current_vehicle": "Aktuelles Fahrzeug",
        "engine_tiers": ["Serie", "Straße", "Sportnocken", "Turbo V6", "Biturbo", "Rennspec"],
        "wheel_tiers": ["Serie", "Regen-Grip", "Straßen-Sport", "Track weich", "Semi-Slick", "Allwetter"],
    },
    "Français": {
        "title": "Garage",
        "empty": "Garage vide",
        "no_vehicles": "Aucun véhicule rangé.",
        "leave_hint": "Appuyez sur Échap pour quitter le garage.",
        "vehicle": "Véhicule",
        "engine": "Moteur",
        "wheels": "Roues",
        "weight": "Poids",
        "max_speed": "Vitesse max",
        "handling": "Maniabilité",
        "health": "État",
        "money": "Argent",
        "take": "Prendre le véhicule",
        "leave": "Quitter le garage",
        "controls": "A/D, ←/→ : auto | W/↑ : moteur | S/↓ : roues | E : prendre | Échap : sortir",
        "max": "MAX",
        "kg": "kg",
        "uah": "₭",
        "current_vehicle": "Véhicule actuel",
        "engine_tiers": ["Usine", "Rue", "Arbre sport", "Turbo V6", "Biturbo", "Spéc. course"],
        "wheel_tiers": ["Usine", "Adhérence pluie", "Route sport", "Piste tendre", "Semi-slick", "Toutes saisons"],
    },
}

_MINIMAP_BACKGROUND_CACHE: dict[
    tuple[int, tuple[int, int]], tuple[pygame.Surface, pygame.Surface]
] = {}

HOUSE_FRIDGE_POS = pygame.Vector2(675, 248)
HOUSE_FRIDGE_RADIUS = 46
HOUSE_NIGHTSTAND_POS = pygame.Vector2(208, 192)
HOUSE_NIGHTSTAND_RADIUS = 46
FRIDGE_FOODS = (
    ("fridge_apple", 15),
    ("fridge_sandwich", 30),
    ("fridge_meal", 50),
)
FRIDGE_STARTING_STOCK = (3, 2, 1)

_INTERACTION_TEXTS = {
    "English": {
        "enter_car": "Sit in car", "steal_car": "Steal vehicle",
        "exit_car": "Leave vehicle", "enter_house": "Enter house",
        "exit_house": "Leave house", "repair_car": "Repair vehicle",
        "enter_garage": "Use garage",
        "store_car": "Store vehicle",
        "sleep": "Sleep and save", "fridge": "Open fridge",
        "fridge_title": "Fridge", "fridge_satiety": "Satiety: {value}%",
        "fridge_apple": "Apple", "fridge_sandwich": "Sandwich",
        "fridge_meal": "Hot meal", "fridge_item_detail": "+{value}%  ·  {stock} left",
        "fridge_full": "Already full", "fridge_close": "Esc  Close",
        "enter_gunshop": "Enter shop", "exit_gunshop": "Leave shop",
        "gunshop_browse": "Browse assortment",
        "pick_up_uzi": "Pick up Uzi", "start_night_delivery": "Start mission",
        "open_nightstand": "Open nightstand", "open_trunk": "Open trunk",
    },
    "Українська": {
        "enter_car": "Сісти в машину", "steal_car": "Викрасти машину",
        "exit_car": "Вийти з машини", "enter_house": "Увійти в дім",
        "exit_house": "Вийти з дому", "repair_car": "Відремонтувати",
        "enter_garage": "Скористатися гаражем",
        "store_car": "Заховати машину в гараж",
        "sleep": "Заснути й зберегтися", "fridge": "Відкрити холодильник",
        "fridge_title": "Холодильник", "fridge_satiety": "Ситість: {value}%",
        "fridge_apple": "Яблуко", "fridge_sandwich": "Бутерброд",
        "fridge_meal": "Гаряча страва", "fridge_item_detail": "+{value}%  ·  лишилося {stock}",
        "fridge_full": "Ти вже ситий", "fridge_close": "Esc  Закрити",
        "enter_gunshop": "Увійти в магазин", "exit_gunshop": "Вийти з магазину",
        "gunshop_browse": "Переглянути асортимент",
        "pick_up_uzi": "Підібрати Узі", "start_night_delivery": "Почати місію",
        "open_nightstand": "Відкрити тумбочку", "open_trunk": "Відкрити багажник",
    },
    "Русский": {
        "enter_car": "Сесть в машину", "steal_car": "Угнать машину",
        "exit_car": "Выйти из машины", "enter_house": "Войти в дом",
        "exit_house": "Выйти из дома", "repair_car": "Починить машину",
        "enter_garage": "Использовать гараж",
        "store_car": "Убрать машину в гараж",
        "sleep": "Спать и сохранить игру", "fridge": "Открыть холодильник",
        "fridge_title": "Холодильник", "fridge_satiety": "Сытость: {value}%",
        "fridge_apple": "Яблоко", "fridge_sandwich": "Бутерброд",
        "fridge_meal": "Горячее блюдо", "fridge_item_detail": "+{value}%  ·  осталось {stock}",
        "fridge_full": "Ты уже сыт", "fridge_close": "Esc  Закрыть",
        "enter_gunshop": "Войти в магазин", "exit_gunshop": "Выйти из магазина",
        "gunshop_browse": "Посмотреть ассортимент",
        "pick_up_uzi": "Подобрать Узи", "start_night_delivery": "Начать миссию",
        "open_nightstand": "Открыть тумбочку", "open_trunk": "Открыть багажник",
    },
    "Español": {
        "enter_car": "Subir al coche", "steal_car": "Robar vehículo",
        "exit_car": "Salir del coche", "enter_house": "Entrar en casa",
        "exit_house": "Salir de casa", "repair_car": "Reparar vehículo",
        "enter_garage": "Usar el garaje",
        "store_car": "Guardar vehículo",
        "sleep": "Dormir y guardar", "fridge": "Abrir nevera",
        "fridge_title": "Nevera", "fridge_satiety": "Saciedad: {value}%",
        "fridge_apple": "Manzana", "fridge_sandwich": "Bocadillo",
        "fridge_meal": "Plato caliente", "fridge_item_detail": "+{value}%  ·  quedan {stock}",
        "fridge_full": "Ya estás lleno", "fridge_close": "Esc  Cerrar",
        "enter_gunshop": "Entrar en la tienda", "exit_gunshop": "Salir de la tienda",
        "gunshop_browse": "Ver surtido",
        "pick_up_uzi": "Recoger Uzi", "start_night_delivery": "Iniciar misión",
        "open_nightstand": "Abrir mesita de noche", "open_trunk": "Abrir maletero",
    },
    "Deutsch": {
        "enter_car": "Ins Auto steigen", "steal_car": "Auto stehlen",
        "exit_car": "Auto verlassen", "enter_house": "Haus betreten",
        "exit_house": "Haus verlassen", "repair_car": "Auto reparieren",
        "enter_garage": "Garage nutzen",
        "store_car": "Fahrzeug einparken",
        "sleep": "Schlafen und speichern", "fridge": "Kühlschrank öffnen",
        "fridge_title": "Kühlschrank", "fridge_satiety": "Sättigung: {value}%",
        "fridge_apple": "Apfel", "fridge_sandwich": "Sandwich",
        "fridge_meal": "Warme Mahlzeit", "fridge_item_detail": "+{value}%  ·  {stock} übrig",
        "fridge_full": "Schon satt", "fridge_close": "Esc  Schließen",
        "enter_gunshop": "Laden betreten", "exit_gunshop": "Laden verlassen",
        "gunshop_browse": "Sortiment ansehen",
        "pick_up_uzi": "Uzi aufheben", "start_night_delivery": "Mission starten",
        "open_nightstand": "Nachttisch öffnen", "open_trunk": "Kofferraum öffnen",
    },
    "Français": {
        "enter_car": "Monter en voiture", "steal_car": "Voler le véhicule",
        "exit_car": "Sortir de voiture", "enter_house": "Entrer dans la maison",
        "exit_house": "Sortir de la maison", "repair_car": "Réparer le véhicule",
        "enter_garage": "Utiliser le garage",
        "store_car": "Ranger le véhicule",
        "sleep": "Dormir et sauvegarder", "fridge": "Ouvrir le réfrigérateur",
        "fridge_title": "Réfrigérateur", "fridge_satiety": "Satiété : {value}%",
        "fridge_apple": "Pomme", "fridge_sandwich": "Sandwich",
        "fridge_meal": "Plat chaud", "fridge_item_detail": "+{value}%  ·  reste {stock}",
        "fridge_full": "Vous êtes déjà rassasié", "fridge_close": "Esc  Fermer",
        "enter_gunshop": "Entrer dans le magasin", "exit_gunshop": "Quitter le magasin",
        "gunshop_browse": "Voir l'assortiment",
        "pick_up_uzi": "Ramasser l'Uzi", "start_night_delivery": "Démarrer la mission",
        "open_nightstand": "Ouvrir la table de chevet", "open_trunk": "Ouvrir le coffre",
    },
}

# Labels for the story/mission UI scaffolding (ui_story.STORY_UI_KEYS).
_STORY_UI_TRANSLATIONS = {
    "English": {
        "story_objectives": "Objectives",
        "story_journal": "Journal",
        "story_no_objectives": "No active objectives.",
        "story_objective_active": "In progress",
        "story_objective_completed": "Completed",
        "story_objective_failed": "Failed",
        "story_distance": "{value} m",
        "story_continue": "Esc/Back: close",
        "quick_nav_title": "Quick Navigation",
        "poi_objective": "Current objective",
        "poi_home": "Home",
        "poi_gunshop": "Gun Shop",
        "poi_garage": "Garage",
        "poi_clear": "Clear GPS destination",
        "poi_close": "Close",
        "poi_hint": "↑/↓ choose · Enter set · Esc close",
    },
    "Українська": {
        "story_objectives": "Цілі",
        "story_journal": "Журнал",
        "story_no_objectives": "Немає активних цілей.",
        "story_objective_active": "В процесі",
        "story_objective_completed": "Виконано",
        "story_objective_failed": "Провалено",
        "story_distance": "{value} м",
        "story_continue": "Esc/Back: закрити",
        "quick_nav_title": "Швидка навігація",
        "poi_objective": "Поточна ціль",
        "poi_home": "Дім",
        "poi_gunshop": "Збройовий магазин",
        "poi_garage": "Гараж",
        "poi_clear": "Прибрати точку GPS",
        "poi_close": "Закрити",
        "poi_hint": "↑/↓ вибір · Enter поставити · Esc закрити",
    },
    "Русский": {
        "story_objectives": "Цели",
        "story_journal": "Журнал",
        "story_no_objectives": "Нет активных целей.",
        "story_objective_active": "В процессе",
        "story_objective_completed": "Выполнено",
        "story_objective_failed": "Провалено",
        "story_distance": "{value} м",
        "story_continue": "Esc/Back: закрыть",
        "quick_nav_title": "Быстрая навигация",
        "poi_objective": "Текущая цель",
        "poi_home": "Дом",
        "poi_gunshop": "Оружейный магазин",
        "poi_garage": "Гараж",
        "poi_clear": "Убрать точку GPS",
        "poi_close": "Закрыть",
        "poi_hint": "↑/↓ выбор · Enter поставить · Esc закрыть",
    },
    "Español": {
        "story_objectives": "Objetivos",
        "story_journal": "Diario",
        "story_no_objectives": "No hay objetivos activos.",
        "story_objective_active": "En curso",
        "story_objective_completed": "Completado",
        "story_objective_failed": "Fallido",
        "story_distance": "{value} m",
        "story_continue": "Esc/Back: cerrar",
        "quick_nav_title": "Navegación rápida",
        "poi_objective": "Objetivo actual",
        "poi_home": "Casa",
        "poi_gunshop": "Armería",
        "poi_garage": "Garaje",
        "poi_clear": "Borrar destino GPS",
        "poi_close": "Cerrar",
        "poi_hint": "↑/↓ elegir · Enter marcar · Esc cerrar",
    },
    "Deutsch": {
        "story_objectives": "Ziele",
        "story_journal": "Journal",
        "story_no_objectives": "Keine aktiven Ziele.",
        "story_objective_active": "Im Gange",
        "story_objective_completed": "Abgeschlossen",
        "story_objective_failed": "Fehlgeschlagen",
        "story_distance": "{value} m",
        "story_continue": "Esc/Back: schließen",
        "quick_nav_title": "Schnellnavigation",
        "poi_objective": "Aktuelles Ziel",
        "poi_home": "Haus",
        "poi_gunshop": "Waffenladen",
        "poi_garage": "Garage",
        "poi_clear": "GPS-Ziel löschen",
        "poi_close": "Schließen",
        "poi_hint": "↑/↓ auswählen · Enter setzen · Esc schließen",
    },
    "Français": {
        "story_objectives": "Objectifs",
        "story_journal": "Journal",
        "story_no_objectives": "Aucun objectif actif.",
        "story_objective_active": "En cours",
        "story_objective_completed": "Terminé",
        "story_objective_failed": "Échoué",
        "story_distance": "{value} m",
        "story_continue": "Échap/Retour : fermer",
        "quick_nav_title": "Navigation rapide",
        "poi_objective": "Objectif actuel",
        "poi_home": "Maison",
        "poi_gunshop": "Armurerie",
        "poi_garage": "Garage",
        "poi_clear": "Effacer la destination GPS",
        "poi_close": "Fermer",
        "poi_hint": "↑/↓ choisir · Entrée définir · Échap fermer",
    },
}

# Objective chip + map legend vocabulary (see docs/ui_research_*.md).
_UI_POLISH_TRANSLATIONS = {
    "English": {
        "story_objective_now": "Current objective",
        "story_objective_updated": "Objective updated",
        "map_legend": "Map legend",
        "map_marker_player": "You",
        "map_marker_home": "Home",
        "map_marker_gunshop": "Gun shop",
        "map_marker_garage": "Garage",
        "map_marker_objective": "Mission target",
        "map_marker_destination": "Your waypoint",
    },
    "Українська": {
        "story_objective_now": "Поточна ціль",
        "story_objective_updated": "Ціль оновлено",
        "map_legend": "Легенда мапи",
        "map_marker_player": "Ви",
        "map_marker_home": "Дім",
        "map_marker_gunshop": "Збройовий магазин",
        "map_marker_garage": "Гараж",
        "map_marker_objective": "Ціль місії",
        "map_marker_destination": "Ваша точка",
    },
    "Русский": {
        "story_objective_now": "Текущая цель",
        "story_objective_updated": "Цель обновлена",
        "map_legend": "Легенда карты",
        "map_marker_player": "Вы",
        "map_marker_home": "Дом",
        "map_marker_gunshop": "Оружейный магазин",
        "map_marker_garage": "Гараж",
        "map_marker_objective": "Цель миссии",
        "map_marker_destination": "Ваша точка",
    },
    "Español": {
        "story_objective_now": "Objetivo actual",
        "story_objective_updated": "Objetivo actualizado",
        "map_legend": "Leyenda del mapa",
        "map_marker_player": "Tú",
        "map_marker_home": "Casa",
        "map_marker_gunshop": "Armería",
        "map_marker_garage": "Garaje",
        "map_marker_objective": "Objetivo de misión",
        "map_marker_destination": "Tu punto",
    },
    "Deutsch": {
        "story_objective_now": "Aktuelles Ziel",
        "story_objective_updated": "Ziel aktualisiert",
        "map_legend": "Kartenlegende",
        "map_marker_player": "Du",
        "map_marker_home": "Haus",
        "map_marker_gunshop": "Waffenladen",
        "map_marker_garage": "Garage",
        "map_marker_objective": "Missionsziel",
        "map_marker_destination": "Dein Wegpunkt",
    },
    "Français": {
        "story_objective_now": "Objectif actuel",
        "story_objective_updated": "Objectif mis à jour",
        "map_legend": "Légende de la carte",
        "map_marker_player": "Vous",
        "map_marker_home": "Maison",
        "map_marker_gunshop": "Armurerie",
        "map_marker_garage": "Garage",
        "map_marker_objective": "Cible de mission",
        "map_marker_destination": "Votre point",
    },
}

# Keep one canonical table for story/UI keys (single source of truth).
for _language, _labels in _UI_POLISH_TRANSLATIONS.items():
    _STORY_UI_TRANSLATIONS[_language].update(_labels)


def _quick_location_entries(*, house_pos=None, gunshop_pos=None, garage_pos=None,
                            story_runtime=None):
    """Build GTA-style quick-navigation entries as ``(id, position, label_key)``."""
    entries = []
    tracker = getattr(story_runtime, "tracker_state", None) if story_runtime is not None else None
    primary = tracker.primary_objective() if tracker is not None else None
    if primary is not None and primary.target_position is not None:
        target = primary.target_position
        entries.append(("objective", (float(target[0]), float(target[1])), "poi_objective"))
    for entry_id, pos, label_key in (
        ("home", house_pos, "poi_home"),
        ("gunshop", gunshop_pos, "poi_gunshop"),
        ("garage", garage_pos, "poi_garage"),
    ):
        if pos is not None:
            entries.append((entry_id, (float(pos[0]), float(pos[1])), label_key))
    entries.append(("clear", None, "poi_clear"))
    entries.append(("close", None, "poi_close"))
    return entries


def quick_locations_menu(screen, font, small_font, settings, trans_dict, languages, gps, *,
                         house_pos=None, gunshop_pos=None, garage_pos=None,
                         story_runtime=None, controls=None, fade_in=False):
    """GTA-style quick navigation: pick a landmark and set the GPS waypoint."""
    clock = pygame.time.Clock()
    selected = 0
    needs_fade = fade_in

    def hit(event, key):
        return controls.matches(event, key) if controls is not None else event.key == key

    while True:
        language = languages[settings["lang_idx"]] if languages else "English"
        text = trans_dict.get(language, trans_dict.get("English", {}))
        entries = _quick_location_entries(
            house_pos=house_pos, gunshop_pos=gunshop_pos, garage_pos=garage_pos,
            story_runtime=story_runtime,
        )
        selected = max(0, min(selected, len(entries) - 1))

        dim = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 120))
        screen.blit(dim, (0, 0))

        panel = pygame.Rect(0, 0, 520, 132 + len(entries) * 54)
        panel.center = (screen.get_width() // 2, screen.get_height() // 2)
        _engine_ui.draw_glass_panel(screen, panel)

        title = load_display_font(30).render(text.get("quick_nav_title", "Quick Navigation"), True, (245, 230, 200))
        screen.blit(title, (panel.x + 24, panel.y + 16))

        rows = []
        for index, (_entry_id, _pos, label_key) in enumerate(entries):
            row = pygame.Rect(panel.x + 18, panel.y + 58 + index * 54, panel.width - 36, 46)
            rows.append(row)
            active = index == selected
            pygame.draw.rect(screen, (60, 45, 35) if active else (35, 40, 50), row, border_radius=8)
            if active:
                pygame.draw.rect(screen, (212, 91, 18), row, 1, border_radius=8)
            label = text.get(label_key, label_key)
            surface = small_font.render(label, True, (255, 255, 255) if active else (200, 205, 215))
            screen.blit(surface, (row.x + 14, row.centery - surface.get_height() // 2))

        hint = small_font.render(
            text.get("poi_hint", "↑/↓ choose · Enter set · Esc close"), True, (180, 190, 205)
        )
        screen.blit(hint, (panel.centerx - hint.get_width() // 2, panel.bottom - 28))

        if needs_fade:
            fade_menu_in(screen)
            needs_fade = False
        else:
            pygame.display.flip()

        def apply_selection():
            entry_id, pos, _label_key = entries[selected]
            if entry_id == "clear":
                if gps is not None:
                    gps.clear_destination()
            elif pos is not None and gps is not None:
                gps.set_destination(pos)
            play_menu_sound("click")

        for event in pygame.event.get():
            if controls is not None:
                controls.process_event(event)
            if event.type == pygame.QUIT:
                return "EXIT"
            if event.type == pygame.KEYDOWN:
                if hit(event, pygame.K_UP) or hit(event, pygame.K_w):
                    selected = (selected - 1) % len(entries)
                    play_menu_sound("hover")
                elif hit(event, pygame.K_DOWN) or hit(event, pygame.K_s):
                    selected = (selected + 1) % len(entries)
                    play_menu_sound("hover")
                elif hit(event, pygame.K_ESCAPE) or hit(event, pygame.K_TAB):
                    return "BACK"
                elif hit(event, pygame.K_RETURN) or hit(event, pygame.K_KP_ENTER) or hit(event, pygame.K_e):
                    if entries[selected][0] == "close":
                        return "BACK"
                    apply_selection()
                    return "SET"
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for index, row in enumerate(rows):
                    if row.collidepoint(event.pos):
                        selected = index
                        if entries[selected][0] == "close":
                            return "BACK"
                        apply_selection()
                        return "SET"
        clock.tick(FPS)


def _get_minimap_background(bg_img, scaled_size):
    """Scale the minimap image once and reuse it for every subsequent frame."""
    key = (id(bg_img), scaled_size)
    cached = _MINIMAP_BACKGROUND_CACHE.get(key)
    if cached is not None and cached[0] is bg_img:
        return cached[1]
    scaled = pygame.transform.scale(bg_img, scaled_size)
    _MINIMAP_BACKGROUND_CACHE.clear()
    _MINIMAP_BACKGROUND_CACHE[key] = (bg_img, scaled)
    return scaled

_menu_sounds: dict[str, Optional[pygame.mixer.Sound]] = {}
_house_icon: Optional[pygame.Surface] = None
_house_icon_load_attempted = False
_AUDIO_DEFAULTS = {
    "music_volume": 20,
    "npc_volume": 100,
    "crash_volume": 100,
    "button_volume": 100,
    "footsteps_volume": 100,
}
_audio_settings: dict[str, float] = {key: value / 100 for key, value in _AUDIO_DEFAULTS.items()}
_MENU_SOUND_LEVELS = {"hover": 0.22, "click": 0.38}
_ASSET_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
_FONT_PATH = _ASSET_ROOT / "static.ttf"
_FONT_DIR = _ASSET_ROOT / "assets" / "fonts" / "Inter"
# Tektur (SIL OFL 1.1) — used for ALL UI text: menus, settings, dialogues, HUD, shops, legal screens.
_TEKTUR_FONT_DIR = _ASSET_ROOT / "assets" / "fonts" / "tektur" / "static"
_FONT_FILES = {
    "regular": _TEKTUR_FONT_DIR / "Tektur-Regular.ttf",
    "medium": _TEKTUR_FONT_DIR / "Tektur-Medium.ttf",
    "semibold": _TEKTUR_FONT_DIR / "Tektur-SemiBold.ttf",
    "bold": _TEKTUR_FONT_DIR / "Tektur-Bold.ttf",
}
# Tektur Bold for display/logo (large headings).
_TEKTUR_FONT_PATH = _TEKTUR_FONT_DIR / "Tektur-Bold.ttf"
_image_cache: dict[tuple[Path, bool], pygame.Surface] = {}


def _resolve_font_path(weight: str = "regular") -> Path:
    path = _FONT_FILES.get(weight, _FONT_FILES["regular"])
    if path.exists():
        return path
    if _FONT_PATH.exists():
        return _FONT_PATH
    return _FONT_FILES["regular"]


_display_font_cache: dict[int, pygame.font.Font] = {}


def load_display_font(size: int) -> pygame.font.Font:
    """Display font (Tektur Bold) for the logo, big menu headings and banners.

    Falls back to bold Tektur / static.ttf when Tektur Bold is unavailable.
    """
    size = int(size)
    cached = _display_font_cache.get(size)
    if cached is not None:
        return cached
    font = None
    if _TEKTUR_FONT_PATH.exists():
        try:
            font = pygame.font.Font(str(_TEKTUR_FONT_PATH), size)
        except Exception:
            font = None
    if font is None:
        # Fallback to Tektur SemiBold if Bold fails
        fallback_path = _TEKTUR_FONT_DIR / "Tektur-SemiBold.ttf"
        if fallback_path.exists():
            try:
                font = pygame.font.Font(str(fallback_path), size)
            except Exception:
                font = None
    if font is None:
        font = _cached_ui_font(None, size, bold=True)
    _display_font_cache[size] = font
    return font


def load_image(relative_path: str, *, alpha: bool = False) -> pygame.Surface:
    path = (_ASSET_ROOT / relative_path).resolve()
    key = (path, alpha)
    if key not in _image_cache:
        image = pygame.image.load(str(path))
        _image_cache[key] = image.convert_alpha() if alpha else image.convert()
    return _image_cache[key]


class FrameClock:
    """Provide a bounded, frame-rate-independent simulation step."""

    def __init__(self):
        self._last_frame_time = time.perf_counter()

    def tick(self, clock: pygame.time.Clock, fps: int) -> float:
        clock.tick(fps)
        now = time.perf_counter()
        frame_scale = (now - self._last_frame_time) * 60
        self._last_frame_time = now
        return max(0.05, min(frame_scale, 3.0))

    def reset(self) -> None:
        self._last_frame_time = time.perf_counter()


class Camera2D:
    """Clamp a world-follow camera and convert between world and screen points."""

    def __init__(self, viewport_size: tuple[int, int], world_size: tuple[int, int]):
        self.viewport_size = pygame.Vector2(viewport_size)
        self.world_size = pygame.Vector2(world_size)
        self.offset = pygame.Vector2()

    def resize(self, viewport_size: tuple[int, int]) -> None:
        self.viewport_size.update(viewport_size)

    def follow(self, world_position) -> tuple[float, float]:
        position = pygame.Vector2(world_position)
        self.offset.update(
            max(-(self.world_size.x - self.viewport_size.x),
                min(0, self.viewport_size.x / 2 - position.x)),
            max(-(self.world_size.y - self.viewport_size.y),
                min(0, self.viewport_size.y / 2 - position.y)),
        )
        return self.offset.x, self.offset.y

    def world_to_screen(self, world_position) -> pygame.Vector2:
        return pygame.Vector2(world_position) + self.offset

    def screen_to_world(self, screen_position) -> pygame.Vector2:
        return pygame.Vector2(screen_position) - self.offset


class SceneManager:
    """Own the active scene identifier and its registered lifecycle hooks."""

    def __init__(self, initial_scene: str):
        self.current = initial_scene
        self.previous: Optional[str] = None
        self._hooks: dict[str, tuple[Optional[Callable], Optional[Callable]]] = {}

    def register(self, scene: str, *, on_enter=None, on_exit=None) -> None:
        self._hooks[scene] = (on_enter, on_exit)

    def transition(self, scene: str, context=None) -> bool:
        if scene == self.current:
            return False
        if scene not in self._hooks:
            raise KeyError(f"Unregistered scene: {scene}")
        previous = self.current
        _enter, on_exit = self._hooks.get(previous, (None, None))
        on_enter, _exit = self._hooks[scene]
        if on_exit is not None:
            on_exit(scene, context)
        self.previous, self.current = previous, scene
        if on_enter is not None:
            on_enter(previous, context)
        return True


class SceneTransition:
    """Fade the current view to black, switch scenes, then fade back in."""

    def __init__(self, duration: float = 0.8):
        if duration <= 0:
            raise ValueError("Scene transition duration must be positive")
        self.duration = float(duration)
        self.started_at: Optional[float] = None
        self.destination: Optional[str] = None
        self.switched = False
        self.fade_in_started_at: Optional[float] = None

    @property
    def active(self) -> bool:
        return self.started_at is not None

    def begin(self, destination: str, now: float) -> bool:
        if self.active:
            return False
        self.destination = destination
        self.started_at = now
        self.switched = False
        self.fade_in_started_at = None
        return True

    def advance(self, now: float) -> Optional[str]:
        """Return the destination once, at the fully black midpoint."""
        if not self.active:
            return None
        if not self.switched:
            if now - self.started_at < self.duration / 2:
                return None
            self.switched = True
            return self.destination
        if self.fade_in_started_at is None:
            self.fade_in_started_at = now
        return None

    def overlay_alpha(self, now: float) -> int:
        if not self.active:
            return 0
        if not self.switched:
            progress = min(1.0, max(0.0, (now - self.started_at) / (self.duration / 2)))
            fade = progress * progress * (3 - 2 * progress)
        elif self.fade_in_started_at is None:
            # Keep the frame that switches scenes completely black.
            return 255
        else:
            progress = min(
                1.0,
                max(0.0, (now - self.fade_in_started_at) / (self.duration / 2)),
            )
            fade = 1 - progress * progress * (3 - 2 * progress)
        return round(255 * fade)

    def finish_if_complete(self, now: float) -> bool:
        if (
            not self.active
            or self.fade_in_started_at is None
            or now - self.fade_in_started_at < self.duration / 2
        ):
            return False
        self.started_at = None
        self.destination = None
        self.switched = False
        self.fade_in_started_at = None
        return True


class RenderLayer(IntEnum):
    BACKGROUND = 0
    DECALS = 5
    WORLD = 10
    LIGHTING = 20
    UI = 30


class LayeredRenderer:
    """Execute frame draw callbacks in a stable, explicit layer order."""

    def __init__(self):
        self._commands: list[tuple[RenderLayer, int, Callable[[], None]]] = []
        self._sequence = 0

    def begin_frame(self) -> None:
        self._commands.clear()
        self._sequence = 0

    def submit(self, layer: RenderLayer, draw: Callable[[], None]) -> None:
        self._commands.append((layer, self._sequence, draw))
        self._sequence += 1

    def render(self, *, world_zoom=1.0, focus=None) -> None:
        """Draw layers; optionally zoom the world around a screen-space focus."""
        commands = sorted(self._commands)
        if world_zoom <= 1.0 or focus is None:
            for _layer, _sequence, draw in commands:
                draw()
            return

        world_commands = [cmd for cmd in commands if cmd[0] < RenderLayer.UI]
        ui_commands = [cmd for cmd in commands if cmd[0] >= RenderLayer.UI]
        for _layer, _sequence, draw in world_commands:
            draw()

        surface = pygame.display.get_surface()
        width, height = surface.get_size()
        zoomed_w = max(width, int(width * world_zoom))
        zoomed_h = max(height, int(height * world_zoom))
        zoomed = pygame.transform.smoothscale(surface, (zoomed_w, zoomed_h))
        focus_x, focus_y = focus
        crop_x = max(0, min(int(focus_x * world_zoom - width / 2), zoomed_w - width))
        crop_y = max(0, min(int(focus_y * world_zoom - height / 2), zoomed_h - height))
        surface.blit(zoomed, (0, 0), pygame.Rect(crop_x, crop_y, width, height))

        for _layer, _sequence, draw in ui_commands:
            draw()


PHYSICAL_SCANCODES = {
    getattr(pygame, f"K_{letter}"): getattr(pygame, f"KSCAN_{letter.upper()}")
    for letter in "abcdefghijklmnopqrstuvwxyz"
    if hasattr(pygame, f"K_{letter}") and hasattr(pygame, f"KSCAN_{letter.upper()}")
}
PHYSICAL_SCANCODES.update({
    getattr(pygame, f"K_{number}"): getattr(pygame, f"KSCAN_{number}")
    for number in "0123456789"
    if hasattr(pygame, f"K_{number}") and hasattr(pygame, f"KSCAN_{number}")
})
PHYSICAL_SCANCODES.update({
    getattr(pygame, key_name): getattr(pygame, scancode_name)
    for key_name, scancode_name in (
        ("K_COMMA", "KSCAN_COMMA"),
        ("K_PERIOD", "KSCAN_PERIOD"),
    )
    if hasattr(pygame, key_name) and hasattr(pygame, scancode_name)
})


class KeyboardState:
    """Drop-in key-state reader with layout-independent WASD movement."""

    def __init__(self):
        self._pressed_scancodes = set()

    def process_event(self, event):
        if event.type == pygame.KEYDOWN:
            scancode = getattr(event, "scancode", None)
            if scancode is not None:
                self._pressed_scancodes.add(scancode)
        elif event.type == pygame.KEYUP:
            scancode = getattr(event, "scancode", None)
            if scancode is not None:
                self._pressed_scancodes.discard(scancode)
        elif event.type == getattr(pygame, "WINDOWFOCUSLOST", -1):
            self._pressed_scancodes.clear()

    def __getitem__(self, key):
        scancode = PHYSICAL_SCANCODES.get(key)
        if scancode is not None and scancode in self._pressed_scancodes:
            return True
        try:
            return bool(pygame.key.get_pressed()[key])
        except (IndexError, TypeError):
            return False

    @staticmethod
    def matches(event, key):
        """Match a KEYDOWN to its US-layout key position or its reported key."""
        if getattr(event, "key", None) == key:
            return True
        scancode = PHYSICAL_SCANCODES.get(key)
        return scancode is not None and getattr(event, "scancode", None) == scancode


class GPS:
    def __init__(self) -> None:
        self.destination: tuple[float, float] | None = None

    @staticmethod
    def get_dist(
        first: tuple[float, float],
        second: tuple[float, float],
    ) -> float:
        return math.hypot(first[0] - second[0], first[1] - second[1])

    def set_destination(self, target_pos: tuple[float, float]) -> None:
        self.destination = (float(target_pos[0]), float(target_pos[1]))

    def clear_destination(self) -> None:
        self.destination = None

    def distance_to(self, position: tuple[float, float]) -> float | None:
        if self.destination is None:
            return None
        return self.get_dist(position, self.destination)


class HousePlayer:
    def __init__(self, x, y):
        self.pos = pygame.Vector2(x, y)
        self.speed = 4
        self.angle = 0
        self.image = None
        try:
            raw = load_image("characters/atom.png", alpha=True)
            self.image = pygame.transform.scale(
                raw, (_HOUSE_ACTOR_SPRITE_SIZE, _HOUSE_ACTOR_SPRITE_SIZE)
            )
        except (pygame.error, OSError) as exc:
            print(f"Помилка завантаження characters/atom.png для хати: {exc}")

    def update(self, keys, col_mask, frame_scale=1.0, actors=()):
        move = pygame.Vector2(0, 0)
        if keys[pygame.K_w] or keys[pygame.K_UP]:
            move.y = -1
        if keys[pygame.K_s] or keys[pygame.K_DOWN]:
            move.y = 1
        if keys[pygame.K_a] or keys[pygame.K_LEFT]:
            move.x = -1
        if keys[pygame.K_d] or keys[pygame.K_RIGHT]:
            move.x = 1
        if move.length() == 0:
            return

        move = move.normalize() * self.speed * frame_scale
        new_pos = self.pos + move
        x, y = int(new_pos.x), int(new_pos.y)
        if actors:
            _push_actors_on_contact(self.pos, new_pos, col_mask, (), actors)
            self.pos = _actor_slide(self.pos, new_pos, col_mask, (), actors=actors, separation=42.0)
        elif 0 <= x < col_mask.get_width() and 0 <= y < col_mask.get_height():
            if col_mask.get_at((x, y))[:3] != (0, 0, 0):
                self.pos = new_pos

        if move.x > 0 and move.y == 0:
            self.angle = -90
        elif move.x < 0 and move.y == 0:
            self.angle = 90
        elif move.y > 0 and move.x == 0:
            self.angle = 0
        elif move.y < 0 and move.x == 0:
            self.angle = 180
        elif move.x > 0 and move.y > 0:
            self.angle = -45
        elif move.x < 0 < move.y:
            self.angle = 45
        elif move.x > 0 > move.y:
            self.angle = -135
        elif move.x < 0 and move.y < 0:
            self.angle = 135

    def draw(self, screen, offset_x, offset_y, zoom=1.0):
        if not self.image:
            return
        center = (int(self.pos.x + offset_x), int(self.pos.y + offset_y))
        if zoom != 1.0:
            _draw_interior_actor_sprite(screen, self.image, center, self.angle, zoom)
        else:
            rotated = pygame.transform.rotate(self.image, -self.angle)
            screen.blit(rotated, rotated.get_rect(center=center))


@dataclass(frozen=True)
class GameAssets:
    atom: pygame.Surface
    original_nav_map: pygame.Surface
    world_background: pygame.Surface
    full_map: pygame.Surface
    collision_mask: pygame.Surface
    house_visual: pygame.Surface
    house_collision: pygame.Surface
    house_info: pygame.Surface
    gunshop_visual: pygame.Surface
    gunshop_collision: pygame.Surface


@dataclass(frozen=True)
class GameResources:
    assets: GameAssets
    audio: "GameAudio"
    game_font: pygame.font.Font
    small_font: pygame.font.Font


@dataclass(frozen=True)
class GameAudio:
    phone_click: pygame.mixer.Sound
    car_sounds: dict[str, pygame.mixer.Sound]
    footsteps: dict[str, pygame.mixer.Sound]
    weapon_sounds: dict[str, pygame.mixer.Sound]
    engine_channel: pygame.mixer.Channel
    crash_channel: pygame.mixer.Channel
    footstep_channel: pygame.mixer.Channel
    horn_channel: pygame.mixer.Channel


def load_game_assets(
    screen_size: tuple[int, int],
    world_size: tuple[int, int],
    house_scale: int = 3,
) -> GameAssets:
    """Load and prepare the shared city, house, and character assets."""
    atom = load_image("characters/atom.png", alpha=True)

    original_nav_map = load_image("world/vyshneve_map.png")
    original_background = load_image("world/vyshneve_map_normal.png")
    world_background = pygame.transform.scale(original_background, world_size)
    full_map = pygame.transform.scale(original_nav_map, screen_size)
    collision_source = load_image("world/vyshneve_collision.png")
    collision_mask = pygame.transform.scale(collision_source, world_size)
    traffic.prepare_collision_mask(collision_mask, collision_source)

    # Copper is a live world NPC now, so the house sprite must not contain her.
    house_visual = load_image("ch_home/hm_non_cuper.png")
    house_size = (
        house_visual.get_width() * house_scale,
        house_visual.get_height() * house_scale,
    )
    house_visual = pygame.transform.scale(house_visual, house_size)
    house_collision = pygame.transform.scale(load_image("ch_home/hkm.png"), house_size)
    house_info = pygame.transform.scale(load_image("ch_home/him.png"), house_size)

    gunshop_raw = load_image("world/gunshop.png")
    gunshop_size = (
        gunshop_raw.get_width() * house_scale,
        gunshop_raw.get_height() * house_scale,
    )
    gunshop_visual = pygame.transform.scale(gunshop_raw, gunshop_size)
    try:
        gunshop_collision = pygame.transform.scale(
            load_image("world/gunshop_col.png"), gunshop_size
        )
    except (pygame.error, OSError):
        gunshop_collision = pygame.Surface(gunshop_size)
        gunshop_collision.fill((255, 255, 255))

    return GameAssets(
        atom=atom,
        original_nav_map=original_nav_map,
        world_background=world_background,
        full_map=full_map,
        collision_mask=collision_mask,
        house_visual=house_visual,
        house_collision=house_collision,
        house_info=house_info,
        gunshop_visual=gunshop_visual,
        gunshop_collision=gunshop_collision,
    )


def load_game_resources(
    screen_size: tuple[int, int],
    world_size: tuple[int, int],
) -> GameResources:
    """Load the prepared world visuals, audio, and fonts."""
    audio = load_game_audio()
    assets = load_game_assets(screen_size, world_size)
    game_font, small_font = load_game_fonts()
    return GameResources(
        assets=assets,
        audio=audio,
        game_font=game_font,
        small_font=small_font,
    )


def _engine_pitch_variants(sound):
    """Resample the short engine loop at five pitches without extra packages."""
    mixer_format = pygame.mixer.get_init()
    if not mixer_format:
        return {}
    _frequency, sample_size, channel_count = mixer_format
    if sample_size != -16 or channel_count < 1:
        return {}
    try:
        samples = array("h")
        samples.frombytes(sound.get_raw())
        frame_count = len(samples) // channel_count
        variants = {}
        for gear in range(1, 6):
            pitch_ratio = 1.0 + (gear - 1) * 0.065
            output = array("h")
            output_frames = max(1, int(frame_count / pitch_ratio))
            for frame in range(output_frames):
                source_frame = min(frame_count - 1, int(frame * pitch_ratio))
                start = source_frame * channel_count
                output.extend(samples[start:start + channel_count])
            variants[gear] = pygame.mixer.Sound(buffer=output.tobytes())
        return variants
    except (AttributeError, IndexError, TypeError, pygame.error, ValueError):
        return {}


def load_game_audio() -> GameAudio:
    """Create game sound effects and dedicated mixer channels."""
    sound_root = _ASSET_ROOT / "sounds"

    def load_sound(filename: str) -> pygame.mixer.Sound:
        return pygame.mixer.Sound(str(sound_root / filename))

    phone_click = load_sound("click.wav")
    car_sounds = {
        "engine": load_sound("car_engine.wav"),
        "crash": load_sound("car_crash.wav"),
        "beep": load_sound("beep.wav"),
        "door_open": load_sound("cd_open.wav"),
        "door_close": load_sound("cd_close.wav"),
    }
    car_sounds["engine_gears"] = _engine_pitch_variants(car_sounds["engine"])
    footsteps = {
        "asphalt": load_sound("footstep_on_stone.wav"),
        "dirt": load_sound("footstep_on_dirt.wav"),
        "grass": load_sound("footstep_on_grass.wav"),
        "house": load_sound("footstep_on_wood.wav"),
    }
    weapon_sounds = {
        "pistol_reload": load_sound("uzi_reload.wav"),
        "uzi_reload": load_sound("squarebun-m4a1-reload-sound-316890.mp3"),
        "shotgun_reload": load_sound("freesound_community-shot-reload-sfx-36524.mp3"),
        "shotgun_quick_reload": load_sound("svityaz111_quick_reload.wav"),
        "rifle_reload": load_sound("freesound_community-gunreload_9-92134.mp3"),
        "machinegun_reload": load_sound("borzik_mk2_reload.wav"),
    }
    try:
        weapon_sounds["shot"] = load_sound("gunshot.wav")
    except (pygame.error, OSError):
        pass

    phone_click.set_volume(0.4)
    if "shot" in weapon_sounds:
        weapon_sounds["shot"].set_volume(0.65)
    car_sounds["engine"].set_volume(0.3)
    car_sounds["crash"].set_volume(0.5)
    car_sounds["beep"].set_volume(0.4)
    car_sounds["door_open"].set_volume(0.5)
    car_sounds["door_close"].set_volume(0.5)
    for sound in footsteps.values():
        sound.set_volume(0.2)

    return GameAudio(
        phone_click=phone_click,
        car_sounds=car_sounds,
        footsteps=footsteps,
        weapon_sounds=weapon_sounds,
        engine_channel=pygame.mixer.Channel(6),
        crash_channel=pygame.mixer.Channel(7),
        footstep_channel=pygame.mixer.Channel(5),
        horn_channel=pygame.mixer.Channel(4),
    )


def load_game_fonts() -> tuple[pygame.font.Font, pygame.font.Font]:
    """Load the bundled game fonts consistently on every platform."""
    regular = _resolve_font_path("regular")
    medium = _resolve_font_path("medium")
    try:
        return pygame.font.Font(str(medium), 40), pygame.font.Font(str(regular), 25)
    except (pygame.error, OSError):
        try:
            return pygame.font.Font(str(_FONT_PATH), 40), pygame.font.Font(str(_FONT_PATH), 25)
        except (pygame.error, OSError):
            return (
                pygame.font.Font(None, 40),
                pygame.font.Font(None, 25),
            )


def is_at_sleep_spot(game_state, position) -> bool:
    return (
        game_state == "HOUSE"
        and pygame.Vector2(position).distance_to(_constants.HOUSE_SLEEP_SPOT) < _constants.HOUSE_SLEEP_RADIUS
    )


def place_player_at_bed(house_player):
    from save_system import BED_SPAWN

    house_player.pos.update(BED_SPAWN)
    return "HOUSE"


def configure_game_audio(settings, audio: GameAudio) -> None:
    """Apply saved audio levels to the game's sound effects."""
    configure_audio(settings)

    button_gain = settings.get("button_volume", 100) / 100
    crash_gain = settings.get("crash_volume", 100) / 100
    footsteps_gain = settings.get("footsteps_volume", 100) / 100
    audio.phone_click.set_volume(0.4 * button_gain)
    audio.car_sounds["beep"].set_volume(0.4 * button_gain)
    audio.car_sounds["door_open"].set_volume(0.5 * button_gain)
    audio.car_sounds["door_close"].set_volume(0.5 * button_gain)
    audio.car_sounds["crash"].set_volume(0.5 * crash_gain)
    for sound in audio.footsteps.values():
        sound.set_volume(0.2 * footsteps_gain)


from engine_radio import (
    GameRadio as _EngineGameRadio,
    RADIO_STATIONS,
    RadioStation,
    RadioTrack,
    _RADIO_STATIONS,
)


class GameRadio(_EngineGameRadio):
    """Engine-compatible radio wrapper that wires in the game audio settings."""

    def __init__(
        self, settings, *, monotonic_clock=None, allow_playback=True,
        in_game=False, in_vehicle=True,
    ):
        super().__init__(
            settings,
            monotonic_clock=monotonic_clock,
            allow_playback=allow_playback,
            in_game=in_game,
            in_vehicle=in_vehicle,
            audio_settings=_audio_settings,
            asset_root=_ASSET_ROOT,
        )


def configure_audio(settings):
    global _audio_settings
    for key, default in _AUDIO_DEFAULTS.items():
        try:
            value = int(settings.get(key, default))
        except (TypeError, ValueError):
            value = default
        _audio_settings[key] = max(0, min(100, value)) / 100

    for kind, sound in _menu_sounds.items():
        if sound is not None:
            sound.set_volume(_MENU_SOUND_LEVELS[kind] * _audio_settings["button_volume"])

    if pygame.mixer.get_init():
        try:
            pygame.mixer.music.set_volume(_audio_settings["music_volume"])
        except pygame.error:
            pass


def _sync_display_state(surface, settings):
    global WIDTH, HEIGHT, FPS
    width, height = surface.get_size()
    fps_limit = int(settings.get("fps_limit", 60))
    settings["video_width"] = width
    settings["video_height"] = height
    _constants.WIDTH, _constants.HEIGHT, _constants.FPS = width, height, fps_limit
    WIDTH, HEIGHT, FPS = width, height, fps_limit
    for module_name in ("main",):
        module = sys.modules.get(module_name)
        if module is not None:
            module.WIDTH = width
            module.HEIGHT = height
            module.FPS = fps_limit
    return surface


def apply_video_settings(settings):
    """Apply saved window settings and refresh modules that imported constants."""
    width = int(settings.get("video_width", 1280))
    height = int(settings.get("video_height", 720))
    try:
        surface = pygame.display.set_mode((width, height), pygame.RESIZABLE)
    except pygame.error:
        settings.update({"video_width": 1280, "video_height": 720})
        surface = pygame.display.set_mode((1280, 720), pygame.RESIZABLE)
    return _sync_display_state(surface, settings)


def apply_window_resize(size, settings):
    """Keep the game surface and imported dimensions in sync with the OS window."""
    width = max(800, min(7680, int(size[0])))
    height = max(600, min(4320, int(size[1])))
    surface = pygame.display.get_surface()
    if surface is None or surface.get_size() != (width, height):
        try:
            surface = pygame.display.set_mode((width, height), pygame.RESIZABLE)
        except pygame.error:
            surface = pygame.display.get_surface()
    return _sync_display_state(surface, settings)


def _available_resolutions(settings):
    resolutions = set()
    try:
        modes = pygame.display.list_modes(0, pygame.FULLSCREEN)
    except pygame.error:
        modes = []
    if isinstance(modes, (list, tuple)):
        resolutions.update(tuple(map(int, size)) for size in modes if len(size) == 2)

    desktop_sizes = []
    try:
        desktop_sizes = pygame.display.get_desktop_sizes()
        resolutions.update(tuple(map(int, size)) for size in desktop_sizes if len(size) == 2)
    except (AttributeError, pygame.error):
        pass

    max_width = max((size[0] for size in desktop_sizes), default=1920)
    max_height = max((size[1] for size in desktop_sizes), default=1080)
    standard_modes = (
        (800, 600), (1024, 768), (1280, 720), (1280, 800),
        (1366, 768), (1600, 900), (1920, 1080), (2560, 1440),
        (3840, 2160),
    )
    resolutions.update(
        size for size in standard_modes
        if size[0] <= max_width and size[1] <= max_height
    )

    resolutions.add((int(settings.get("video_width", 1280)), int(settings.get("video_height", 720))))
    resolutions = {
        size for size in resolutions
        if 800 <= size[0] <= 7680 and 600 <= size[1] <= 4320
    }
    return sorted(resolutions, key=lambda size: (size[0] * size[1], size[0])) or [(1280, 720)]


def play_menu_sound(kind):
    sound_paths = {
        "hover": "menu_hover.wav",
        "click": "menu_click.wav",
    }
    if kind not in sound_paths:
        return
    if kind not in _menu_sounds:
        path = Path(__file__).resolve().parent / "sounds" / sound_paths[kind]
        try:
            sound = pygame.mixer.Sound(str(path))
            sound.set_volume(_MENU_SOUND_LEVELS[kind] * _audio_settings["button_volume"])
            _menu_sounds[kind] = sound
        except pygame.error:
            _menu_sounds[kind] = None
    sound = _menu_sounds[kind]
    if sound is not None:
        sound.play()


def _get_house_icon() -> Optional[pygame.Surface]:
    global _house_icon, _house_icon_load_attempted
    if _house_icon_load_attempted:
        return _house_icon

    _house_icon_load_attempted = True
    try:
        _house_icon = load_image("ch_home/haus.png", alpha=True)
    except (pygame.error, OSError):
        _house_icon = None
    return _house_icon


class WantedLevel(WantedState):
    """Engine-facing wanted state (logic lives in :mod:`wanted_system`)."""

    def raise_level(self, amount=1, fine=0, reason=""):
        level = super().raise_level(amount, fine, reason)
        policy = getattr(self, "traffic_patrol_policy", None)
        if policy is not None:
            policy.record_crime()
        news = getattr(self, "city_news", None)
        if news is not None:
            news.publish("crime", getattr(self, "city_news_day", 0))
        return level


class HonorAndRespect:
    def __init__(self, honor: float = 0, respect: float = 0):
        self.honor = max(-100.0, min(100.0, float(honor)))
        self.respect = max(-100.0, min(100.0, float(respect)))

    def change(self, *, honor: float = 0, respect: float = 0) -> None:
        previous = (self.honor, self.respect)
        self.honor = max(-100.0, min(100.0, self.honor + honor))
        self.respect = max(-100.0, min(100.0, self.respect + respect))
        if self.honor > previous[0] or self.respect > previous[1]:
            news = getattr(self, "city_news", None)
            if news is not None:
                news.publish("honor", self.city_news_day())

    def record_rescue(self, kind="rescue"):
        """Record an existing story outcome and its civic reward."""
        news = getattr(self, "city_news", None)
        if news is not None:
            news.publish(kind, self.city_news_day())
        self.honor = min(100.0, self.honor + 5)
        self.respect = min(100.0, self.respect + 3)


@dataclass
class Projectile:
    position: pygame.Vector2
    velocity: pygame.Vector2
    owner: str
    damage: float = 18.0
    remaining_range: float = 900.0
    radius: int = 4
    texture: Optional[pygame.Surface] = None

    def update(self, frame_scale: float) -> bool:
        displacement = self.velocity * frame_scale
        distance = displacement.length()
        if distance >= self.remaining_range:
            if distance:
                displacement.scale_to_length(self.remaining_range)
            self.remaining_range = 0
        else:
            self.remaining_range -= distance
        self.position += displacement
        return self.remaining_range > 0

    def draw(self, screen, offset_x: float, offset_y: float) -> None:
        screen_position = pygame.Vector2(
            self.position.x + offset_x, self.position.y + offset_y
        )
        if self.texture is not None and self.velocity.length_squared():
            rotation = math.degrees(math.atan2(-self.velocity.x, -self.velocity.y))
            rotated = pygame.transform.rotate(self.texture, rotation)
            screen.blit(rotated, rotated.get_rect(center=screen_position))
            return
        color = (255, 221, 125) if self.owner == "player" else (255, 80, 65)
        pygame.draw.circle(
            screen,
            color,
            (round(screen_position.x), round(screen_position.y)),
            self.radius,
        )


PLAYER_PROJECTILE_SPEED = 26.0


@lru_cache(maxsize=1)
def _player_projectile_texture():
    if not (_ASSET_ROOT / "weapons/308win.png").exists():
        return None
    raw = load_image("weapons/308win.png", alpha=True)
    return pygame.transform.smoothscale(
        raw, (max(1, raw.get_width() // 4), max(1, raw.get_height() // 4))
    )


def create_projectile(
    start,
    target,
    owner: str,
    *,
    speed: float,
    damage: float,
    texture: Optional[pygame.Surface] = None,
) -> Projectile | None:
    direction = pygame.Vector2(target) - pygame.Vector2(start)
    if direction.length_squared() == 0:
        return None
    if owner == "police":
        speed = PLAYER_PROJECTILE_SPEED
        texture = _player_projectile_texture()
    return Projectile(
        pygame.Vector2(start),
        direction.normalize() * speed,
        owner,
        damage=damage,
        texture=texture,
    )


def projectile_hits_wall(start, end, collision_mask) -> bool:
    start = pygame.Vector2(start)
    end = pygame.Vector2(end)
    segment = end - start
    steps = max(1, math.ceil(segment.length() / 6))
    width, height = collision_mask.get_size()
    for index in range(1, steps + 1):
        point = start + segment * (index / steps)
        x, y = round(point.x), round(point.y)
        if not (0 <= x < width and 0 <= y < height):
            return True
        pixel = collision_mask.get_at((x, y))
        if (
            (pixel.r < 50 and pixel.g < 50 and pixel.b < 50)
            or (pixel.r > 200 and pixel.g < 70 and pixel.b < 70)
        ):
            return True
    return False


def _pedestrian_path_clear(start, end, collision_mask, radius, vehicles=()):
    start = pygame.Vector2(start)
    end = pygame.Vector2(end)
    if collision_mask is not None:
        obstacle_mask = traffic._world_obstacle_mask(collision_mask)
        mask_width, mask_height = obstacle_mask.get_size()
        offsets = (
            (0, 0),
            *((round(math.cos(index * math.tau / 8) * radius),
               round(math.sin(index * math.tau / 8) * radius))
              for index in range(8)),
        )
        wall_steps = max(1, math.ceil(start.distance_to(end) / 5.0))
        for index in range(wall_steps + 1):
            point = start.lerp(end, index / wall_steps)
            for dx, dy in offsets:
                x, y = round(point.x) + dx, round(point.y) + dy
                if (
                    x < 0 or y < 0 or x >= mask_width or y >= mask_height
                    or obstacle_mask.get_at((x, y))
                ):
                    return False
    steps = max(1, math.ceil(start.distance_to(end) / 8.0))
    for index in range(steps + 1):
        point = start.lerp(end, index / steps)
        for vehicle in vehicles or ():
            if (
                vehicle is None or not getattr(vehicle, "is_alive", True)
                or getattr(vehicle, "is_pedestrian", False)
            ):
                continue
            delta = point - pygame.Vector2(vehicle.pos)
            bearing = math.degrees(math.atan2(delta.y, delta.x))
            clearance = traffic._vehicle_extent(vehicle, bearing) + radius + 3.0
            if delta.length_squared() < clearance * clearance:
                return False
    return True


def _play_shot_sound(sound, volume=1.0):
    if sound is not None:
        try:
            channel = sound.play()
            if volume < 1.0 and channel is not None:
                channel.set_volume(max(0.0, volume))
        except (pygame.error, AttributeError):
            pass


def _weapon_geometry(start, direction, weapon_type, weapon_texture=None):
    start = pygame.Vector2(start)
    direction = pygame.Vector2(direction)
    side = pygame.Vector2(-direction.y, direction.x)
    if weapon_texture is not None:
        distance = 17 if weapon_type == "shotgun" else 7
        center = start + direction * distance + side * 3
        bounds = weapon_texture.get_bounding_rect()
        if bounds.width and bounds.height:
            muzzle_offset = (
                side * (bounds.left + bounds.width / 2 - weapon_texture.get_width() / 2)
                + direction * (weapon_texture.get_height() / 2 - bounds.top)
            )
        else:
            muzzle_offset = direction * (weapon_texture.get_height() / 2)
        return center, center + muzzle_offset

    weapon_length = 35 if weapon_type in ("shotgun", "rifle") else 25
    return None, start + direction * weapon_length


class WeaponWheel:
    FIREARM_TYPES = ("pistol", "uzi", "shotgun", "rifle", "machinegun")
    WEAPONS = ("none", *FIREARM_TYPES, "knife")
    STARTING_AMMO = {
        "pistol": 7, "uzi": 30, "shotgun": 5, "rifle": 50, "machinegun": 100
    }
    STARTING_RESERVE_AMMO = {
        "pistol": 30, "uzi": 60, "shotgun": 0, "rifle": 0, "machinegun": 0
    }
    WEAPON_DISPLAY_NAMES = {
        "pistol": "Mathew 37",
        "uzi": "Узі",
        "shotgun": "Svityaz 111",
        "rifle": "Goida G-10",
        "machinegun": "Borzik MK2",
    }
    WEAPON_PRICES = {
        "pistol": 800, "uzi": 0, "shotgun": 2400,
        "rifle": 3200, "machinegun": 6800,
    }
    MOD_PRICES = {
        "extended_magazine": 450,
        "quick_extractor": 550,
        "silencer": 700,
        "collimator": 650,
        "compensator": 500,
        "reinforced_barrel": 900,
    }
    WEAPON_MODS = {
        "extended_magazine",
        "silencer",
        "collimator",
        "compensator",
        "reinforced_barrel",
        "quick_extractor",
    }

    WEAPON_STATS = {
        "pistol": {
            "name_key": "pistol",
            "damage": 34.0,
            "fire_delay": 1.0,
            "reload_time": _constants.WEAPON_RELOAD_TIME_FALLBACKS["pistol"],
            "mag_size": 7,
            "reserve_max": 49,
            "spread_count": 1,
            "spread_angles": (0,),
            "projectile_speed": PLAYER_PROJECTILE_SPEED,
            "range": 900.0,
            "handedness": "one_handed",
            "noise_radius": 700.0,
            "recoil": 0.0,
        },
        "uzi": {
            "name_key": "uzi",
            "damage": 18.0,
            "fire_delay": 0.12,
            "reload_time": _constants.WEAPON_RELOAD_TIME_FALLBACKS["uzi"],
            "mag_size": 30,
            "reserve_max": 180,
            "spread_count": 1,
            "spread_angles": (0,),
            "projectile_speed": 29.0,
            "range": 700.0,
            "handedness": "two_handed",
            "noise_radius": 850.0,
            "recoil": 2.4,
        },
        "shotgun": {
            "name_key": "shotgun",
            "damage": 120.0,
            "fire_delay": 2.0,
            "reload_time": _constants.WEAPON_RELOAD_TIME_FALLBACKS["shotgun"],
            "mag_size": 5,
            "reserve_max": 25,
            "spread_count": 8,
            "spread_angles": (-15, -10, -5, 0, 5, 10, 15, 20),
            "projectile_speed": 21.0,
            "range": 500.0,
            "handedness": "two_handed",
            "noise_radius": 1050.0,
            "recoil": 0.0,
        },
        "rifle": {
            "name_key": "rifle",
            "damage": 20.0,
            "fire_delay": 0.3,
            "reload_time": _constants.WEAPON_RELOAD_TIME_FALLBACKS["rifle"],
            "mag_size": 50,
            "reserve_max": 150,
            "spread_count": 1,
            "spread_angles": (0,),
            "projectile_speed": 35.0,
            "range": 1200.0,
            "handedness": "two_handed",
            "noise_radius": 1100.0,
            "recoil": 0.8,
        },
        "machinegun": {
            "name_key": "machinegun",
            "damage": 24.0,
            "fire_delay": 0.1,
            "reload_time": _constants.WEAPON_RELOAD_TIME_FALLBACKS["machinegun"],
            "mag_size": 100,
            "reserve_max": 300,
            "spread_count": 1,
            "spread_angles": (0,),
            "projectile_speed": 34.0,
            "range": 1100.0,
            "handedness": "two_handed",
            "noise_radius": 1250.0,
            "recoil": 3.2,
        },
        "knife": {
            "name_key": "knife",
            "damage": 55.0,
            "fire_delay": 0.55,
            "reload_time": 0.0,
            "mag_size": 0,
            "reserve_max": 0,
            "spread_count": 0,
            "spread_angles": (),
            "projectile_speed": 0.0,
            "range": 85.0,  # melee radius
            "handedness": "knife",
        },
    }

    def __init__(
        self,
        ammo: int = 7,
        reserve_ammo: int = 30,
        selected: str = "pistol",
        ammo_by_weapon: Mapping[str, int] | None = None,
        reserve_ammo_by_weapon: Mapping[str, int] | None = None,
        carried_firearms: list[dict] | None = None,
        carried_knife: bool = False,
        home_storage: list[dict] | None = None,
        car_storage: dict | None = None,
        carrying_out: list[dict] | None = None,
        weapon_pickups: list[str] | None = None,
    ):
        saved_ammo = ammo_by_weapon if isinstance(ammo_by_weapon, Mapping) else {}
        saved_reserve = (
            reserve_ammo_by_weapon
            if isinstance(reserve_ammo_by_weapon, Mapping)
            else {}
        )

        def bounded_count(value, default, maximum):
            try:
                count = int(value)
            except (TypeError, ValueError):
                count = default
            return max(0, min(maximum, count))

        self.ammo_by_weapon = {}
        self.reserve_ammo_by_weapon = {}
        for weapon in self.FIREARM_TYPES:
            stats = self.WEAPON_STATS[weapon]
            magazine_max = round(stats["mag_size"] * 1.35)
            self.ammo_by_weapon[weapon] = bounded_count(
                saved_ammo.get(weapon, self.STARTING_AMMO.get(weapon, stats["mag_size"])),
                self.STARTING_AMMO.get(weapon, stats["mag_size"]),
                magazine_max,
            )
            self.reserve_ammo_by_weapon[weapon] = bounded_count(
                saved_reserve.get(weapon, self.STARTING_RESERVE_AMMO.get(weapon, 0)),
                self.STARTING_RESERVE_AMMO.get(weapon, 0),
                stats["reserve_max"],
            )

        # Backward compatibility with old single-weapon saves
        legacy_weapon = selected if selected in self.FIREARM_TYPES else "pistol"
        if carried_firearms is None:
            legacy_ammo = bounded_count(ammo, self.ammo_by_weapon.get(legacy_weapon, 7), self.WEAPON_STATS[legacy_weapon]["mag_size"])
            legacy_reserve = bounded_count(reserve_ammo, self.reserve_ammo_by_weapon.get(legacy_weapon, 0), self.WEAPON_STATS[legacy_weapon]["reserve_max"])
            self.ammo_by_weapon[legacy_weapon] = legacy_ammo
            self.reserve_ammo_by_weapon[legacy_weapon] = legacy_reserve
            self.carried_firearms = [{"type": legacy_weapon, "ammo": legacy_ammo, "reserve": legacy_reserve}] if selected != "none" else []
            for item in self.carried_firearms:
                item["mods"] = []
            # Legacy saves stored only one weapon, so upgrading to a shotgun or
            # rifle silently dropped the starter pistol. Restore it from defaults.
            if not any(item["type"] == "pistol" for item in self.carried_firearms):
                pistol_stats = self.WEAPON_STATS["pistol"]
                pistol_ammo = self.ammo_by_weapon.get(
                    "pistol", self.STARTING_AMMO.get("pistol", pistol_stats["mag_size"])
                )
                pistol_reserve = self.reserve_ammo_by_weapon.get(
                    "pistol", self.STARTING_RESERVE_AMMO.get("pistol", 0)
                )
                self.carried_firearms.append(
                    {
                        "type": "pistol",
                        "ammo": bounded_count(
                            pistol_ammo, pistol_stats["mag_size"], pistol_stats["mag_size"]
                        ),
                        "reserve": bounded_count(
                            pistol_reserve,
                            self.STARTING_RESERVE_AMMO.get("pistol", 0),
                            pistol_stats["reserve_max"],
                        ),
                        "mods": [],
                    }
                )
            self.carried_knife = False
            carried_types = {item["type"] for item in self.carried_firearms}
            self.selected = selected if selected in carried_types else (
                self.carried_firearms[0]["type"] if self.carried_firearms else "none"
            )
        else:
            self.carried_firearms = []
            for item in (carried_firearms or [])[:2]:
                if not isinstance(item, dict):
                    continue
                wtype = item.get("type")
                if wtype not in self.FIREARM_TYPES:
                    continue
                stats = self.WEAPON_STATS[wtype]
                mods = [
                    mod for mod in item.get("mods", [])
                    if isinstance(mod, str) and mod in self.WEAPON_MODS
                ] if isinstance(item.get("mods", []), list) else []
                effective_mag = self.magazine_capacity(wtype, mods)
                mag = bounded_count(
                    item.get("ammo", stats["mag_size"]),
                    stats["mag_size"],
                    effective_mag,
                )
                res = bounded_count(item.get("reserve", 0), 0, stats["reserve_max"])
                self.carried_firearms.append({
                    "type": wtype, "ammo": mag, "reserve": res,
                    "mods": list(dict.fromkeys(mods)),
                })
                self.ammo_by_weapon[wtype] = mag
                self.reserve_ammo_by_weapon[wtype] = res
            self.carried_knife = bool(carried_knife)
            if selected == "knife" and self.carried_knife:
                self.selected = "knife"
            elif selected == "none":
                self.selected = "none"
            elif selected in self.FIREARM_TYPES and any(i["type"] == selected for i in self.carried_firearms):
                self.selected = selected
            elif self.carried_firearms:
                self.selected = self.carried_firearms[0]["type"]
            elif self.carried_knife:
                self.selected = "knife"
            else:
                self.selected = "none"

        self.home_storage = list(home_storage or [])[:7]
        self.car_storage = dict(car_storage or {})  # car_id -> list of items
        self.carrying_out = list(carrying_out or [])[:3]
        self.weapon_pickups = set(
            item for item in (weapon_pickups or []) if item == "uzi"
        )

        self.wheel_open = False
        self.fire_button_held = False
        self.last_fire_time = 0.0
        self.is_reloading = False
        self.reload_start_time = 0.0
        self.reload_end_time = 0.0
        self._pending_ammo_transfer = 0
        self._reload_duration = 0.0
        self._reload_sound = None
        self._recoil_accumulator = 0.0
        self.last_shot_noise = None

        self.weapon_textures = {}
        texture_paths = {
            "pistol": "weapons/mathew37.png",
            "uzi": "weapons/mathew37.png",
            "shotgun": "weapons/svityaz111.png",
        }
        texture_scales = {
            "pistol": 0.5,
            "uzi": 0.5,
            "shotgun": 0.25,
        }
        for weapon, relative_path in texture_paths.items():
            path = _ASSET_ROOT / relative_path
            if path.exists():
                texture = load_image(relative_path, alpha=True)
                scale = texture_scales[weapon]
                texture = pygame.transform.smoothscale(
                    texture,
                    (
                        max(1, round(texture.get_width() * scale)),
                        max(1, round(texture.get_height() * scale)),
                    ),
                )
                self.weapon_textures[weapon] = texture
        self.projectile_texture = _player_projectile_texture()

        self._sync_selected_counts()

    def _sync_selected_counts(self):
        if self.selected in self.FIREARM_TYPES:
            for item in self.carried_firearms:
                if item["type"] == self.selected:
                    self.ammo_by_weapon[self.selected] = item["ammo"]
                    self.reserve_ammo_by_weapon[self.selected] = item["reserve"]
                    break

    def bind_reload_audio(self, audio):
        sound_keys = {
            "pistol": "pistol_reload",
            "uzi": "uzi_reload",
            "shotgun": "shotgun_reload",
            "rifle": "rifle_reload",
            "machinegun": "machinegun_reload",
        }
        self.reload_sounds = dict(audio.weapon_sounds)
        for weapon_type, sound_key in sound_keys.items():
            sound = self.reload_sounds.get(sound_key)
            fallback = _constants.WEAPON_RELOAD_TIME_FALLBACKS[weapon_type]
            self.WEAPON_STATS[weapon_type]["reload_time"] = _reload_sound_length(
                sound, fallback
            )
        quick_sound = self.reload_sounds.get("shotgun_quick_reload")
        self.quick_shotgun_reload_time = _reload_sound_length(
            quick_sound,
            _constants.WEAPON_RELOAD_TIME_FALLBACKS["shotgun"] * 0.72,
        )
        self._reload_sound = None

    @classmethod
    def magazine_capacity(cls, weapon_type, mods=()):
        base = cls.WEAPON_STATS[weapon_type]["mag_size"]
        if "extended_magazine" in mods:
            return round(base * 1.35)
        return base

    def selected_item(self, weapon_type=None):
        weapon_type = weapon_type or self.selected
        return next(
            (item for item in self.carried_firearms
             if item.get("type") == weapon_type),
            None,
        )

    def stats_for(self, weapon_type=None, item=None):
        weapon_type = weapon_type or self.selected
        stats = dict(self.WEAPON_STATS[weapon_type])
        item = item or self.selected_item(weapon_type)
        mods = set(item.get("mods", ())) if item else set()
        stats["mag_size"] = self.magazine_capacity(weapon_type, mods)
        if "quick_extractor" in mods and weapon_type == "shotgun":
            stats["reload_time"] = getattr(
                self, "quick_shotgun_reload_time", stats["reload_time"] * 0.72
            )
        if "collimator" in mods:
            stats["spread_angles"] = tuple(
                angle * 0.5 for angle in stats["spread_angles"]
            )
        if "silencer" in mods:
            stats["noise_radius"] *= 0.4
        if "compensator" in mods:
            stats["recoil"] *= 0.45
        if "reinforced_barrel" in mods:
            stats["damage"] *= 1.2
        return stats

    def item_locations(self, weapon_type):
        locations = [
            item for item in self.carried_firearms
            if item.get("type") == weapon_type
        ]
        locations.extend(
            item for item in self.home_storage
            if item.get("type") == weapon_type
        )
        locations.extend(
            item for items in self.car_storage.values()
            for item in items if item.get("type") == weapon_type
        )
        locations.extend(
            item for item in self.carrying_out
            if item.get("type") == weapon_type
        )
        return locations

    def can_take_to_carried(self, item):
        if not item:
            return False
        weapon_type = item.get("type")
        if weapon_type == "knife":
            return not self.carried_knife
        if weapon_type not in self.FIREARM_TYPES or len(self.carried_firearms) >= 2:
            return False
        handedness = self.WEAPON_STATS[weapon_type]["handedness"]
        count = sum(
            self.WEAPON_STATS[carried["type"]]["handedness"] == handedness
            for carried in self.carried_firearms
        )
        return count == 0

    def collect_uzi(self):
        if "uzi" in self.weapon_pickups:
            return False
        item = {
            "type": "uzi",
            "ammo": self.STARTING_AMMO["uzi"],
            "reserve": self.STARTING_RESERVE_AMMO["uzi"],
            "mods": [],
        }
        if self.can_take_to_carried(item):
            self.carried_firearms.append(item)
        elif len(self.home_storage) < 7:
            self.home_storage.append(item)
        else:
            return False
        self.ammo_by_weapon["uzi"] = item["ammo"]
        self.reserve_ammo_by_weapon["uzi"] = item["reserve"]
        self.weapon_pickups.add("uzi")
        if self.selected == "none" and item in self.carried_firearms:
            self.selected = "uzi"
            self._sync_selected_counts()
        return True

    def update_weapon_reserve(self, weapon_type, reserve):
        reserve = max(
            0, min(self.WEAPON_STATS[weapon_type]["reserve_max"], int(reserve))
        )
        self.reserve_ammo_by_weapon[weapon_type] = reserve
        for item in self.item_locations(weapon_type):
            item["reserve"] = reserve
        if self.selected == weapon_type:
            self._sync_selected_counts()

    def install_mod(self, weapon_type, mod):
        if (
            not isinstance(mod, str)
            or mod not in self.WEAPON_MODS
            or (mod == "quick_extractor" and weapon_type != "shotgun")
            or (mod == "extended_magazine" and weapon_type == "shotgun")
        ):
            return False
        items = self.item_locations(weapon_type)
        if not items:
            return False
        item = items[0]
        installed = item.setdefault("mods", [])
        if mod in installed:
            return False
        old_capacity = self.magazine_capacity(weapon_type, installed)
        installed.append(mod)
        new_capacity = self.magazine_capacity(weapon_type, installed)
        if new_capacity > old_capacity:
            item["ammo"] = min(
                new_capacity,
                item.get("ammo", 0) + new_capacity - old_capacity,
            )
            self.ammo_by_weapon[weapon_type] = item["ammo"]
        return True

    def _write_back_selected_counts(self):
        if self.selected in self.FIREARM_TYPES:
            for item in self.carried_firearms:
                if item["type"] == self.selected:
                    item["ammo"] = self.ammo
                    item["reserve"] = self.reserve_ammo
                    self.ammo_by_weapon[self.selected] = self.ammo
                    self.reserve_ammo_by_weapon[self.selected] = self.reserve_ammo
                    break

    @property
    def wheel_slots(self):
        slots = []
        for item in self.carried_firearms[:2]:
            slots.append(item["type"])
        while len(slots) < 2:
            slots.append(None)
        slots.append("knife" if self.carried_knife else None)
        slots.append("none")
        return slots

    @classmethod
    def new_game(cls):
        return cls(
            carried_firearms=[{"type": "pistol", "ammo": 7, "reserve": 30}],
            carried_knife=False,
            selected="pistol",
        )

    @property
    def ammo(self) -> int:
        if self.selected not in self.FIREARM_TYPES:
            return 0
        return self.ammo_by_weapon.get(self.selected, 0)

    @ammo.setter
    def ammo(self, value: int) -> None:
        stats = (
            self.stats_for(self.selected)
            if self.selected in self.FIREARM_TYPES else None
        )
        if not stats or self.selected not in self.FIREARM_TYPES:
            return
        try:
            count = int(value)
        except (TypeError, ValueError):
            count = 0
        self.ammo_by_weapon[self.selected] = max(0, min(stats["mag_size"], count))
        self._write_back_selected_counts()

    @property
    def reserve_ammo(self) -> int:
        if self.selected not in self.FIREARM_TYPES:
            return 0
        return self.reserve_ammo_by_weapon.get(self.selected, 0)

    @reserve_ammo.setter
    def reserve_ammo(self, value: int) -> None:
        stats = self.WEAPON_STATS.get(self.selected)
        if self.selected in self.FIREARM_TYPES:
            stats = self.stats_for(self.selected)
        if not stats or self.selected not in self.FIREARM_TYPES:
            return
        try:
            count = int(value)
        except (TypeError, ValueError):
            count = 0
        self.reserve_ammo_by_weapon[self.selected] = max(0, min(stats["reserve_max"], count))
        self._write_back_selected_counts()

    @property
    def is_transporting(self) -> bool:
        return bool(self.carrying_out)

    def can_shoot(self) -> bool:
        return not self.is_transporting

    def has_owned_firearm(self, weapon_type: str) -> bool:
        return bool(self.item_locations(weapon_type))

    def process_event(self, event, screen_size) -> None:
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self.fire_button_held = True
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self.fire_button_held = False
        elif event.type == pygame.WINDOWFOCUSLOST:
            self.fire_button_held = False

        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 2:
            self.wheel_open = True
            self._select_from_pointer(event.pos, screen_size)
        elif event.type == pygame.MOUSEMOTION and self.wheel_open:
            self._select_from_pointer(event.pos, screen_size)
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 2:
            if self.wheel_open:
                self._select_from_pointer(event.pos, screen_size)
            self.wheel_open = False

    def _select_from_pointer(self, pointer, screen_size) -> None:
        center = pygame.Vector2(screen_size) / 2
        direction = pygame.Vector2(pointer) - center
        if direction.length_squared() < 30**2:
            return
        angle = math.degrees(math.atan2(direction.y, direction.x))
        slots = self.wheel_slots
        index = round((angle + 90) / (360 / len(slots))) % len(slots)
        chosen = slots[index]
        if chosen is None:
            return
        if chosen != self.selected:
            self._write_back_selected_counts()
            self.selected = chosen
            self._sync_selected_counts()
            self.is_reloading = False

    def reload(self, audio=None) -> int:
        if self.is_reloading or self.selected not in self.FIREARM_TYPES or self.is_transporting:
            return 0
        stats = self.stats_for(self.selected)
        if self.ammo >= stats["mag_size"] or self.reserve_ammo <= 0:
            return 0

        item = self.selected_item()
        sound_key = (
            "shotgun_quick_reload"
            if self.selected == "shotgun"
            and item is not None
            and "quick_extractor" in item.get("mods", ())
            else f"{self.selected}_reload"
        )
        sounds = getattr(self, "reload_sounds", {})
        if audio and hasattr(audio, "weapon_sounds"):
            sounds = audio.weapon_sounds
        sound = sounds.get(sound_key)
        self._reload_duration = _reload_sound_length(sound, stats["reload_time"])
        self._reload_sound = sound
        self.is_reloading = True
        self.reload_start_time = time.perf_counter()
        self.reload_end_time = self.reload_start_time + self._reload_duration

        if sound is not None:
            try:
                sound.play()
            except (pygame.error, AttributeError):
                pass

        transfer = min(stats["mag_size"] - self.ammo, self.reserve_ammo)
        self._pending_ammo_transfer = transfer
        return transfer

    def update_reload(self) -> bool:
        if not self.is_reloading:
            return False
        current_time = time.perf_counter()
        if current_time >= self.reload_end_time:
            self.ammo += self._pending_ammo_transfer
            self.reserve_ammo -= self._pending_ammo_transfer
            self.is_reloading = False
            self._write_back_selected_counts()
            return True
        return False

    def get_reload_progress(self) -> float:
        if not self.is_reloading or self.selected not in self.FIREARM_TYPES:
            return 0.0
        current_time = time.perf_counter()
        elapsed = current_time - self.reload_start_time
        stats = self.stats_for(self.selected)
        return min(
            1.0,
            elapsed / max(self._reload_duration, 1e-6),
        )

    def fire(self, origin, target, audio=None) -> list[Projectile]:
        if self.selected not in self.FIREARM_TYPES or self.is_reloading or self.is_transporting:
            return []
        if self.ammo <= 0:
            return []

        stats = self.stats_for(self.selected)
        current_time = time.perf_counter()
        if current_time - self.last_fire_time < stats["fire_delay"]:
            return []

        direction = pygame.Vector2(target) - pygame.Vector2(origin)
        if direction.length_squared() == 0:
            return []
        direction.normalize_ip()
        self.ammo -= 1
        self._write_back_selected_counts()
        self.last_fire_time = current_time

        texture = self.weapon_textures.get(self.selected)
        _, muzzle_position = _weapon_geometry(origin, direction, self.selected, texture)

        item = self.selected_item()
        recoil = stats["recoil"]
        self._recoil_accumulator = min(
            8.0,
            self._recoil_accumulator * 0.72 + recoil,
        )
        recoil_scale = 0.45 if item and "compensator" in item.get("mods", ()) else 1.0
        accuracy_scale = 0.5 if item and "collimator" in item.get("mods", ()) else 1.0
        projectiles = []
        for angle in stats["spread_angles"]:
            projectile = create_projectile(
                muzzle_position,
                target,
                "player",
                speed=stats["projectile_speed"],
                damage=stats["damage"],
                texture=self.projectile_texture if self.selected != "rifle" else None,
            )
            if projectile is not None:
                projectile.velocity.rotate_ip(
                    angle + random.uniform(
                        -self._recoil_accumulator * recoil_scale * accuracy_scale,
                        self._recoil_accumulator * recoil_scale * accuracy_scale,
                    )
                )
                projectile.remaining_range = stats["range"]
                projectiles.append(projectile)
        if projectiles and audio is not None and hasattr(audio, "weapon_sounds"):
            _play_shot_sound(
                audio.weapon_sounds.get("shot"),
                0.4 if item and "silencer" in item.get("mods", ()) else 1.0,
            )
        if projectiles:
            self.last_shot_noise = (
                pygame.Vector2(origin),
                stats["noise_radius"],
            )
        return projectiles

    def consume_shot_noise(self):
        event = self.last_shot_noise
        self.last_shot_noise = None
        return event

    def fire_if_held(self, origin, target, audio=None) -> list[Projectile]:
        if not self.fire_button_held:
            return []
        return self.fire(origin, target, audio)

    def melee_target(self, origin, target, candidates, max_distance=None):
        if self.selected != "knife" or self.is_transporting:
            return None
        stats = self.WEAPON_STATS["knife"]
        radius = float(stats["range"] if max_distance is None else max_distance)
        current_time = time.perf_counter()
        if current_time - self.last_fire_time < stats["fire_delay"]:
            return None
        direction = pygame.Vector2(target) - pygame.Vector2(origin)
        if direction.length_squared() == 0:
            direction = pygame.Vector2(0, -1)
        else:
            direction.normalize_ip()
        best = None
        best_dist = radius + 1
        for cand in candidates:
            if not getattr(cand, "is_alive", True):
                continue
            pos = getattr(cand, "pos", None)
            if pos is None:
                continue
            delta = pygame.Vector2(pos) - pygame.Vector2(origin)
            dist = delta.length()
            if dist > radius:
                continue
            if dist > 0 and direction.dot(delta.normalize()) < 0.2:
                continue
            if dist < best_dist:
                best = cand
                best_dist = dist
        if best is not None:
            self.last_fire_time = current_time
            best.take_damage(stats["damage"])
        return best

    def weapon_label_key(self, weapon):
        if weapon is None:
            return "empty_slot"
        return weapon

    def draw(self, screen, labels) -> None:
        if not self.wheel_open:
            return
        sw, sh = screen.get_size()
        center = pygame.Vector2(sw / 2, sh / 2)
        # Dim background
        overlay = pygame.Surface((sw, sh), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 110))
        screen.blit(overlay, (0, 0))

        slots = self.wheel_slots
        outer_r = 168
        inner_r = 58
        sector_count = max(1, len(slots))
        step = 360 / sector_count

        # Glass base ring
        ring_surf = pygame.Surface((outer_r * 2 + 20, outer_r * 2 + 20), pygame.SRCALPHA)
        rc = (ring_surf.get_width() // 2, ring_surf.get_height() // 2)
        pygame.draw.circle(ring_surf, (18, 20, 28, 230), rc, outer_r)
        pygame.draw.circle(ring_surf, (35, 40, 52, 220), rc, outer_r - 10)
        pygame.draw.circle(ring_surf, (255, 255, 255, 28), rc, outer_r, 2)
        pygame.draw.circle(ring_surf, (255, 255, 255, 18), rc, inner_r, 1)
        screen.blit(ring_surf, (int(center.x - rc[0]), int(center.y - rc[1])))

        # Draw sectors and slot content
        def sector_points(index):
            # sector centered on slot direction (0=top,1=right,...), spans 90 degrees
            mid = -90 + index * step
            a1 = math.radians(mid - step / 2)
            a2 = math.radians(mid + step / 2)
            pts = []
            for t in range(0, 11):
                a = a1 + (a2 - a1) * t / 10
                pts.append((center.x + math.cos(a) * outer_r, center.y + math.sin(a) * outer_r))
            for t in range(10, -1, -1):
                a = a1 + (a2 - a1) * t / 10
                pts.append((center.x + math.cos(a) * inner_r, center.y + math.sin(a) * inner_r))
            return pts

        positions = tuple(
            center + pygame.Vector2(0, -(inner_r + outer_r) / 2).rotate(index * step)
            for index in range(len(slots))
        )

        for index, weapon in enumerate(slots):
            selected = weapon == self.selected
            pts = sector_points(index)
            seg = pygame.Surface((sw, sh), pygame.SRCALPHA)
            if selected:
                pygame.draw.polygon(seg, (212, 108, 36, 175), pts)
                pygame.draw.polygon(seg, (255, 185, 110, 210), pts, 2)
            else:
                pygame.draw.polygon(seg, (255, 255, 255, 18), pts)
                pygame.draw.polygon(seg, (255, 255, 255, 30), pts, 1)
            screen.blit(seg, (0, 0))

        # divider lines
        for index in range(sector_count):
            ang = math.radians(-90 + index * step - step / 2)
            p1 = (center.x + math.cos(ang) * inner_r, center.y + math.sin(ang) * inner_r)
            p2 = (center.x + math.cos(ang) * outer_r, center.y + math.sin(ang) * outer_r)
            pygame.draw.line(screen, (255, 255, 255, 40) if False else (90, 100, 120), p1, p2, 2)

        font = _cached_ui_font(None, 22, weight="medium")
        small = _cached_ui_font(None, 18)
        for weapon, position in zip(slots, positions):
            selected = weapon == self.selected
            texture = self.weapon_textures.get(weapon) if weapon else None
            icon_center = (int(position.x), int(position.y - 10))
            if texture is not None:
                icon = texture
                if max(icon.get_size()) < 40:
                    scale = 3
                    icon = pygame.transform.scale(icon, (icon.get_width() * scale, icon.get_height() * scale))
                if max(icon.get_size()) > 54:
                    scale = 54 / max(icon.get_size())
                    icon = pygame.transform.smoothscale(
                        icon,
                        (max(1, round(icon.get_width() * scale)), max(1, round(icon.get_height() * scale))),
                    )
                screen.blit(icon, icon.get_rect(center=icon_center))
            elif weapon == "knife":
                p = icon_center
                pygame.draw.line(screen, (235, 235, 245), (p[0]-12, p[1]+14), (p[0]+14, p[1]-12), 5)
                pygame.draw.line(screen, (150, 95, 45), (p[0]-16, p[1]+18), (p[0]-6, p[1]+8), 7)
            elif weapon == "none":
                pygame.draw.circle(screen, (220, 90, 90), icon_center, 18, 3)
                pygame.draw.line(screen, (220, 90, 90), (icon_center[0]-10, icon_center[1]-10), (icon_center[0]+10, icon_center[1]+10), 3)
            elif weapon is None:
                pygame.draw.circle(screen, (120, 120, 130), icon_center, 14, 2)

            key = weapon if weapon else "empty_slot"
            label_text = self.WEAPON_DISPLAY_NAMES.get(
                weapon, labels.get(key, key.replace('_', ' ').title() if key else "-")
            )
            color = (255, 255, 255) if selected else (220, 225, 235)
            label = font.render(label_text, True, color)
            screen.blit(label, label.get_rect(center=(int(position.x), int(position.y + 24))))

            # ammo/count hint
            ammo_text = ""
            if weapon in self.FIREARM_TYPES:
                for item in self.carried_firearms:
                    if item.get("type") == weapon:
                        ammo_text = f"{item.get('ammo', 0)}/{item.get('reserve', 0)}"
                        break
            elif weapon == "knife":
                ammo_text = ""
            if ammo_text:
                asurf = small.render(ammo_text, True, (255, 210, 150) if selected else (190, 200, 215))
                screen.blit(asurf, asurf.get_rect(center=(int(position.x), int(position.y + 44))))

        # center hub with current selection
        hub_r = inner_r - 6
        pygame.draw.circle(screen, (20, 22, 30), center, hub_r)
        pygame.draw.circle(screen, (212, 91, 18), center, hub_r, 2)
        pygame.draw.circle(screen, (255, 255, 255, 30) if False else (70, 78, 95), center, hub_r, 1)
        cur_key = self.selected if self.selected else "none"
        cur_name = labels.get(cur_key, cur_key.replace('_', ' ').title())
        name_font = _cached_ui_font(None, 20, weight="semibold")
        name_s = name_font.render(cur_name, True, (245, 245, 250))
        screen.blit(name_s, name_s.get_rect(center=(int(center.x), int(center.y - 8))))
        if self.selected in self.FIREARM_TYPES:
            info = f"{self.ammo}/{self.reserve_ammo}"
            info_s = small.render(info, True, (255, 200, 120))
            screen.blit(info_s, info_s.get_rect(center=(int(center.x), int(center.y + 14))))
        elif self.selected == "knife":
            info_s = small.render(labels.get("knife", "Knife"), True, (210, 215, 225))
            screen.blit(info_s, info_s.get_rect(center=(int(center.x), int(center.y + 14))))
        else:
            info_s = small.render(labels.get("none", "Unarmed"), True, (180, 185, 195))
            screen.blit(info_s, info_s.get_rect(center=(int(center.x), int(center.y + 14))))


class FleeingDriver:
    def __init__(self, position, fleeing_from):
        self.pos = pygame.Vector2(position)
        self.is_pedestrian = True
        self.collision_radius = 9
        direction = self.pos - pygame.Vector2(fleeing_from)
        if direction.length_squared() == 0:
            direction.update(1, 0)
        self.direction = direction.normalize()
        self.is_alive = True
        self.health = 60.0
        self.max_health = 60.0
        self.death_timer = 0.0
        self.lifetime = 1800.0
        self.motion_velocity = pygame.Vector2()
        self.blood_event = None
        self.blood_event_cooldown = 0.0

    def update(self, col_mask, frame_scale: float, vehicles=()) -> None:
        self.blood_event_cooldown = max(
            0.0, self.blood_event_cooldown - frame_scale
        )
        if not self.is_alive:
            self.death_timer = max(0.0, self.death_timer - frame_scale)
            return
        self.lifetime -= frame_scale
        if self.lifetime <= 0:
            self.is_alive = False
            return
        self.motion_velocity *= 0.88 ** max(0.0, frame_scale)
        candidate = self.pos + (
            self.direction * 2.8 + self.motion_velocity
        ) * frame_scale
        if _pedestrian_path_clear(
            self.pos, candidate, col_mask, self.collision_radius, vehicles
        ):
            self.pos = candidate
        elif random.random() < 0.04:
            self.direction.rotate_ip(random.choice((-90, 90)))

    def draw(self, screen, offset_x: float, offset_y: float) -> None:
        center = round(self.pos.x + offset_x), round(self.pos.y + offset_y)
        if not self.is_alive:
            if self.death_timer <= 0:
                return
            pygame.draw.ellipse(screen, (105, 18, 22), (center[0] - 16, center[1] - 8, 32, 16))
            return
        pygame.draw.circle(screen, (40, 90, 220), center, 8)
        pygame.draw.circle(screen, (238, 190, 150), center, 4)

    def take_damage(self, amount: float, *, impact_vector=None) -> None:
        if not self.is_alive:
            return
        if self.blood_event_cooldown <= 0.0:
            direction = (
                pygame.Vector2(impact_vector)
                if impact_vector is not None else pygame.Vector2()
            )
            self.blood_event = (pygame.Vector2(self.pos), direction)
            self.blood_event_cooldown = 12.0
        self.health = max(0.0, self.health - max(0.0, amount))
        if self.health <= 0:
            self.is_alive = False
            self.death_timer = 600.0


class BloodDecal:
    LIFETIME = 2250.0
    GROWTH_TIME = 90.0
    DRAG_TIME = 120.0
    MAX_DRAG = 90.0

    def __init__(self, position, impact_vector, source=None):
        self.position = pygame.Vector2(position)
        direction = pygame.Vector2(impact_vector)
        if direction.length_squared() <= 1e-8:
            direction.update(1.0, 0.0)
        self.direction = direction.normalize()
        self.age = 0.0
        self.source = source
        self.last_source_position = (
            pygame.Vector2(source.pos) if source is not None else self.position.copy()
        )
        self.drag_distance = 0.0
        self.drag_points = [self.position.copy()]
        side = pygame.Vector2(-self.direction.y, self.direction.x)
        self.droplets = [
            self.position + self.direction * distance + side * lateral
            for distance, lateral in (
                (17, -8), (25, 7), (34, -4), (13, 12),
            )
        ]

    def update(self, frame_scale):
        self.age += max(0.0, frame_scale)
        if (
            self.source is not None
            and self.age <= self.DRAG_TIME
            and self.drag_distance < self.MAX_DRAG
        ):
            current = pygame.Vector2(self.source.pos)
            movement = current - self.last_source_position
            if movement.length_squared() > 0.25:
                allowed = min(
                    movement.length(), self.MAX_DRAG - self.drag_distance
                )
                point = self.last_source_position + movement.normalize() * allowed
                self.drag_points.append(point)
                self.drag_distance += allowed
                self.last_source_position = point
        return self.age < self.LIFETIME

    def draw(self, layer, offset_x, offset_y):
        if self.age < self.GROWTH_TIME:
            growth = self.age / self.GROWTH_TIME
        else:
            growth = 1.0
        fade = min(1.0, max(0.0, (self.LIFETIME - self.age) / 600.0))
        alpha = round(155 * fade)
        if alpha <= 0:
            return
        x, y = round(self.position.x + offset_x), round(self.position.y + offset_y)
        radius_x = max(2, round(7 + 16 * growth))
        radius_y = max(2, round(4 + 8 * growth))
        pygame.draw.ellipse(
            layer, (72, 10, 17, alpha),
            (x - radius_x, y - radius_y, radius_x * 2, radius_y * 2),
        )
        for index, drop in enumerate(self.droplets):
            drop_x = round(drop.x + offset_x)
            drop_y = round(drop.y + offset_y)
            radius = max(1, round((3.0 - index * 0.35) * growth))
            pygame.draw.circle(
                layer, (91, 13, 20, round(alpha * 0.8)),
                (drop_x, drop_y), radius,
            )
        if len(self.drag_points) > 1:
            points = [
                (round(point.x + offset_x), round(point.y + offset_y))
                for point in self.drag_points
            ]
            pygame.draw.lines(
                layer, (61, 8, 14, round(alpha * 0.75)), False, points, 5
            )


class AmbientPedestrian(FleeingDriver):
    """A small, unnamed city walker using the existing pedestrian rendering."""

    SIDEWALK_OFFSET = 130.0

    def __init__(self, position, route=None):
        direction = pygame.Vector2(1, 0).rotate(random.uniform(0.0, 360.0))
        super().__init__(position, pygame.Vector2(position) - direction)
        self.is_ambient = True
        self.lifetime = 60.0 * 60.0
        self.walk_timer = random.uniform(35.0, 120.0)
        self.speed = random.uniform(0.45, 0.8)
        self.clothing = random.choice(
            ((72, 83, 105), (105, 78, 62), (72, 104, 82), (112, 108, 96))
        )
        self.route = route
        self.route_phase = "sidewalk" if route else "idle"
        self.target_node = None
        self.target_sidewalk = None
        self.crossing_node = None
        self.walk_speed = self.speed
        if route:
            self._set_route(route)

    def _set_route(self, route):
        source, destination, side = route
        self.route = (source, destination, side)
        self.crossing_node = destination
        self.target_sidewalk = _sidewalk_anchor(source, destination, side, True)
        self.route_phase = "sidewalk"

    def update(self, col_mask, frame_scale: float, vehicles=()) -> None:
        self.blood_event_cooldown = max(
            0.0, self.blood_event_cooldown - frame_scale
        )
        if not self.is_alive:
            self.death_timer = max(0.0, self.death_timer - frame_scale)
            return
        self.lifetime -= frame_scale
        self.walk_timer -= frame_scale
        if self.lifetime <= 0.0:
            self.is_alive = False
            return
        if self.route is None or self.route_phase == "idle":
            return
        if self.route_phase == "sidewalk":
            target = self.target_sidewalk
        elif self.route_phase == "crossing_to_node":
            target = pygame.Vector2(traffic.TRAFFIC_NODES[self.crossing_node]["pos"])
        else:
            target = self.target_sidewalk
        if target is None:
            self.route_phase = "idle"
            return
        delta = target - self.pos
        if delta.length() <= max(4.0, self.walk_speed * frame_scale):
            self.pos = pygame.Vector2(target)
            self._advance_route()
            return
        direction = delta.normalize()
        speed = self.walk_speed
        threatened = self._nearest_vehicle_threat(vehicles)
        if threatened is not None:
            vehicle, separation = threatened
            vehicle_direction = pygame.Vector2(vehicle.pos) - self.pos
            if (
                separation < 175.0
                and abs(getattr(vehicle, "current_speed", getattr(vehicle, "speed", 0.0))) > 0.25
            ):
                route_direction = (
                    _sidewalk_anchor(
                        self.route[0], self.route[1], self.route[2], True
                    ) - _sidewalk_anchor(
                        self.route[0], self.route[1], self.route[2], False
                    )
                )
                if route_direction.length_squared():
                    route_direction.normalize_ip()
                    if route_direction.dot(vehicle_direction) > 0:
                        route_direction = -route_direction
                    direction = route_direction
                    speed = self.walk_speed * 1.8
        candidate = self.pos + direction * speed * frame_scale
        if _pedestrian_path_clear(
            self.pos, candidate, col_mask, self.collision_radius, vehicles
        ):
            self.pos = candidate
            self.direction = direction

    def _nearest_vehicle_threat(self, vehicles):
        nearest = None
        for vehicle in vehicles or ():
            if (
                vehicle is None or not getattr(vehicle, "is_alive", True)
                or getattr(vehicle, "is_pedestrian", False)
            ):
                continue
            distance = self.pos.distance_to(vehicle.pos)
            if nearest is None or distance < nearest[1]:
                nearest = (vehicle, distance)
        return nearest

    def _advance_route(self):
        if self.route_phase == "sidewalk":
            self.route_phase = "crossing_to_node"
            return
        if self.route_phase == "crossing_to_node":
            node = self.crossing_node
            options = [
                (node, nxt, side)
                for nxt in traffic.TRAFFIC_NODES[node]["next"]
                for side in (-1, 1)
                if nxt in traffic.TRAFFIC_NODES
                and pygame.Vector2(traffic.TRAFFIC_NODES[nxt]["pos"]).distance_to(
                    traffic.TRAFFIC_NODES[node]["pos"]
                ) > 1.0
            ]
            if not options:
                options = [
                    (source, node, side)
                    for source, data in traffic.TRAFFIC_NODES.items()
                    if node in data["next"]
                    for side in (-1, 1)
                ]
            if not options:
                self.route_phase = "idle"
                return
            self._set_route(random.choice(options))
            self.route_phase = "crossing_to_sidewalk"
            self.target_sidewalk = _sidewalk_anchor(
                self.route[0], self.route[1], self.route[2], False
            )
            return
        self.route_phase = "sidewalk"
        self.crossing_node = self.route[1]
        self.target_sidewalk = _sidewalk_anchor(
            self.route[0], self.route[1], self.route[2], True
        )

    def draw(self, screen, offset_x: float, offset_y: float) -> None:
        center = round(self.pos.x + offset_x), round(self.pos.y + offset_y)
        if not self.is_alive:
            return
        pygame.draw.circle(screen, self.clothing, center, 7)
        pygame.draw.circle(screen, (225, 185, 150), center, 3)


def _maintain_ambient_pedestrians(pedestrians, center, col_mask):
    """Keep a modest moving crowd close enough to participate in the world."""
    limit = _constants.NPC_PEDESTRIAN_LIMIT
    pedestrians[:] = [
        ped for ped in pedestrians if ped.is_alive or ped.death_timer > 0.0
    ]
    center = pygame.Vector2(center)
    routes = [
        (source, destination, side)
        for source, data in traffic.TRAFFIC_NODES.items()
        for destination in data["next"]
        if destination in traffic.TRAFFIC_NODES
        and pygame.Vector2(data["pos"]).distance_to(
            traffic.TRAFFIC_NODES[destination]["pos"]
        ) > 1.0
        for side in (-1, 1)
    ]
    attempts = 0
    while (
        sum(ped.is_alive for ped in pedestrians) < limit
        and attempts < limit * 80
        and routes
    ):
        attempts += 1
        route = random.choice(routes)
        start = _sidewalk_anchor(*route, at_destination=False)
        end = _sidewalk_anchor(*route, at_destination=True)
        fraction = random.uniform(0.08, 0.92)
        position = start.lerp(end, fraction)
        if center.distance_squared_to(position) < 220.0**2:
            continue
        x, y = round(position.x), round(position.y)
        if not (0 <= x < col_mask.get_width() and 0 <= y < col_mask.get_height()):
            continue
        if not _pedestrian_path_clear(position, position, col_mask, 7):
            continue
        if any(ped.pos.distance_squared_to(position) < 70.0**2 for ped in pedestrians):
            continue
        pedestrians.append(AmbientPedestrian(position, route))


def _sidewalk_anchor(source, destination, side, at_destination):
    start = pygame.Vector2(traffic.TRAFFIC_NODES[source]["pos"])
    end = pygame.Vector2(traffic.TRAFFIC_NODES[destination]["pos"])
    direction = end - start
    if direction.length_squared() <= 1e-8:
        return start
    direction.normalize_ip()
    lateral = pygame.Vector2(-direction.y, direction.x)
    node = end if at_destination else start
    return node + lateral * (side * AmbientPedestrian.SIDEWALK_OFFSET)


class HostileOfficer:
    """Bandit NPC with full physics: collisions, smooth movement, combat AI with state machine.
    
    State machine:
    - GUARD: Patrolling near home position, waiting for trigger
    - COMBAT: Engaged with player, maintains distance 140-230px, strafes, reloads
    
    Triggers for GUARD -> COMBAT:
    - Player within 420px
    - Gunshot sound within 550px (any bandit hears it, whole group activates)
    
    Smooth aiming without aimbot:
    - Rotate by shortest arc: diff = (target - current + pi) % (2*pi) - pi
    - current += copysign(min(abs(diff), turn_speed * dt), diff)
    - Fire ONLY when abs(diff) < 12 degrees AND individual reaction delay (0.35-0.7s) passed
    
    Weapon: Base pistol from game weapon system (Mathew 37), same stats as player
    but WITHOUT upgrades/mods.
    """
    
    # Physical constants matching Player scale (16x16 base sprite)
    SPRITE_SIZE = 16
    COLLISION_RADIUS = 4
    BASE_SPEED = 170.0  # px/s - matches player walk speed
    COMBAT_SPEED = 140.0  # px/s in combat
    SPRINT_MULTIPLIER = 1.65
    TURN_RATE = 720.0  # deg/s - smooth turning for movement
    AIM_TURN_RATE = 540.0  # deg/s - for aiming
    
    # State machine thresholds
    GUARD_TO_COMBAT_PLAYER_DIST = 420.0  # player distance to trigger combat
    GUARD_TO_COMBAT_SOUND_DIST = 550.0   # gunshot sound distance to trigger combat
    COMBAT_MIN_DIST = 140.0              # minimum combat distance
    COMBAT_MAX_DIST = 220.0              # maximum combat distance
    COMBAT_PREFERRED_DIST = 180.0        # preferred combat distance
    
    # Shooting constraints (no aimbot)
    MAX_FIRE_ANGLE_DIFF = math.radians(12)  # 12 degrees max angle diff to fire
    REACTION_DELAY_MIN = 0.35  # seconds
    REACTION_DELAY_MAX = 0.7   # seconds

    # Weapon stats — 1:1 copy of player's starter pistol (Mathew 37, no upgrades)
    _PISTOL_STATS = WeaponWheel.WEAPON_STATS["pistol"]
    WEAPON_DAMAGE = _PISTOL_STATS["damage"]
    WEAPON_FIRE_DELAY = _PISTOL_STATS["fire_delay"]
    WEAPON_MAG_SIZE = _PISTOL_STATS["mag_size"]
    WEAPON_RELOAD_TIME = _PISTOL_STATS["reload_time"]
    WEAPON_PROJECTILE_SPEED = _PISTOL_STATS["projectile_speed"]
    WEAPON_RANGE = _PISTOL_STATS["range"]
    WEAPON_NOISE_RADIUS = _PISTOL_STATS["noise_radius"]
    
    def __init__(self, position):
        self.pos = pygame.Vector2(position)
        self.is_pedestrian = True
        self.collision_radius = self.COLLISION_RADIUS
        self.fire_cooldown = 0.0
        self.is_alive = True
        self.health = 100.0
        self.max_health = 100.0
        self.death_timer = 0.0
        self.blood_event = None
        self.blood_event_cooldown = 0.0
        
        # Movement & physics
        self.velocity = pygame.Vector2(0, 0)
        self.speed = self.BASE_SPEED
        self.angle = 0.0  # Body/movement rotation (degrees)
        self.move_angle = 0.0  # Actual movement direction
        self.aim_angle = 0.0   # Separate aim angle for shooting
        self.turn_rate = self.TURN_RATE
        
        # Combat AI state machine
        self.home = pygame.Vector2(position)
        self.nav = {"path": [], "goal": None, "timer": 0.0}
        self.ai_state = "guard"  # "guard" or "combat"
        self.combat_state = "approach"
        self.preferred_distance = self.COMBAT_PREFERRED_DIST
        self.min_distance = self.COMBAT_MIN_DIST
        self.max_distance = self.COMBAT_MAX_DIST
        self.strafe_direction = 1 if random.random() < 0.5 else -1  # -1 or 1
        self._strafe_timer = random.uniform(1.8, 3.0)
        self._avoid_side = 1
        self.last_shot_time = 0.0
        self.aim_vector = pygame.Vector2(1, 0)

        # Ammo & reload (1:1 starter pistol stats)
        self.magazine_size = self.WEAPON_MAG_SIZE
        self.ammo = self.WEAPON_MAG_SIZE
        self.is_reloading = False
        self.reload_timer = 0.0
        self.wants_to_fire = False
        
        # Reaction delay (randomized per bandit to avoid synchronized volleys)
        self._reaction_delay = random.uniform(self.REACTION_DELAY_MIN, self.REACTION_DELAY_MAX)
        self._time_since_target_acquired = 0.0
        self._has_target = False
        
        # Group activation flag (set by mission when any bandit detects player/sound)
        self._group_activated = False
        
        # Load sprite (same scale as player)
        self.original_image: pygame.Surface | None = None
        self.image: pygame.Surface | None = None
        try:
            raw = load_image("characters/copper.png", alpha=True)
            self.original_image = pygame.transform.scale(raw, (self.SPRITE_SIZE, self.SPRITE_SIZE))
            self.image = self.original_image
        except (pygame.error, OSError):
            pass  # Fallback to circle drawing

    def _can_move_to(self, new_pos, col_mask, vehicles) -> bool:
        return _npc_position_clear(new_pos, col_mask, vehicles, self.collision_radius)

    def _slide_move(self, desired_pos, col_mask, vehicles) -> pygame.Vector2:
        """Move in short steps and slide consistently around blocked edges."""
        current = pygame.Vector2(self.pos)
        total = pygame.Vector2(desired_pos) - current
        if total.length_squared() < 1e-9:
            return current
        steps = max(1, math.ceil(total.length() / 4))
        step = total / steps
        direction = step.normalize()
        perpendicular = pygame.Vector2(-direction.y, direction.x)
        side = getattr(self, "_avoid_side", 1)
        for _ in range(steps):
            candidate = current + step
            if _npc_segment_clear(current, candidate, col_mask, vehicles, self.collision_radius):
                current = candidate
                continue
            for sign in (side, -side):
                preferred = perpendicular * sign
                axes = sorted((pygame.Vector2(1, 0), pygame.Vector2(-1, 0),
                               pygame.Vector2(0, 1), pygame.Vector2(0, -1)),
                              key=lambda axis: axis.dot(preferred), reverse=True)
                for tangent in ((preferred + direction * 0.25).normalize(),
                                preferred, *(axis for axis in axes if axis.dot(preferred) > 0)):
                    candidate = current + tangent * step.length()
                    if _npc_segment_clear(current, candidate, col_mask, vehicles, self.collision_radius):
                        current = candidate
                        side = sign
                        break
                else:
                    continue
                break
            else:
                break
        self._avoid_side = side
        return current

    def _move_toward(self, goal, dt, col_mask, vehicles, navigator=None):
        delta = pygame.Vector2(goal) - self.pos
        if not delta.length_squared():
            return
        step = delta.normalize() * min(delta.length(), self.BASE_SPEED * max(0, dt))
        self.pos = self._slide_move(self.pos + step, col_mask, vehicles)
        self._smooth_rotate(math.degrees(math.atan2(delta.y, delta.x)), dt)

    def _smooth_rotate(self, target_angle: float, dt: float, turn_rate: float | None = None) -> None:
        """Smoothly rotate toward target angle using shortest arc."""
        rate = turn_rate if turn_rate is not None else self.turn_rate
        diff = (target_angle - self.angle + 180) % 360 - 180
        max_turn = rate * dt
        if abs(diff) <= max_turn:
            self.angle = target_angle
        else:
            self.angle += math.copysign(max_turn, diff)
        self.angle %= 360

    def _smooth_rotate_aim(self, target_angle: float, dt: float) -> None:
        """Smoothly rotate aim angle toward target using shortest arc (no aimbot)."""
        diff = (target_angle - self.aim_angle + 180) % 360 - 180
        max_turn = self.AIM_TURN_RATE * dt
        if abs(diff) <= max_turn:
            self.aim_angle = target_angle
        else:
            self.aim_angle += math.copysign(max_turn, diff)
        self.aim_angle %= 360

    def _get_aim_angle_diff(self, target_angle: float) -> float:
        """Get shortest angular difference between aim and target (in degrees)."""
        diff = (target_angle - self.aim_angle + 180) % 360 - 180
        return diff

    def register_shot(self) -> None:
        """Record one single pistol shot using exact starter-pistol cadence."""
        self.wants_to_fire = False
        self.ammo = max(0, int(self.ammo) - 1)
        self.fire_cooldown = self.WEAPON_FIRE_DELAY
        self.last_shot_time = time.monotonic()
        if self.ammo <= 0:
            self.is_reloading = True
            self.reload_timer = self.WEAPON_RELOAD_TIME

    def _steer_around_obstacle(
        self, desired_dir: pygame.Vector2, probe_dist: float, col_mask, vehicles
    ) -> pygame.Vector2:
        """Steer smoothly along a perpendicular tangent when direct path is blocked."""
        if desired_dir.length_squared() < 1e-9 or col_mask is None:
            return desired_dir
        direction = desired_dir.normalize()
        probe = max(14.0, probe_dist)
        if _npc_segment_clear(
            self.pos, self.pos + direction * probe, col_mask, vehicles, self.collision_radius
        ):
            return direction
        perpendicular = pygame.Vector2(-direction.y, direction.x)
        side = getattr(self, "_avoid_side", 1)
        for sign in (side, -side):
            preferred = perpendicular * sign
            for tangent in (
                (preferred + direction * 0.25).normalize(),
                preferred,
                (preferred - direction * 0.2).normalize(),
            ):
                if _npc_segment_clear(
                    self.pos, self.pos + tangent * probe, col_mask, vehicles, self.collision_radius
                ):
                    self._avoid_side = sign
                    return tangent
        return direction

    def activate_combat(self) -> None:
        """Activate combat state for this bandit (called by mission when group triggers)."""
        if self.ai_state == "guard":
            self.ai_state = "combat"
            self._group_activated = True
            self._has_target = True
            self._time_since_target_acquired = 0.0
            # New random reaction delay for this engagement
            self._reaction_delay = random.uniform(self.REACTION_DELAY_MIN, self.REACTION_DELAY_MAX)

    def update(
        self,
        dt_or_frame_scale: float,
        target_position=None,
        col_mask=None,
        *,
        pursue=False,
        vehicles=(),
        navigator=None,
        player_in_car=False,
        player_car=None,
        frame_scale=None,
    ) -> None:
        """Full physics update with aggressive combat AI and single-shot pistol intent.

        Note: Actual projectile spawning is performed by the caller (mission or
        ``update_combat_system``), which reads ``self.wants_to_fire`` and calls
        ``self.register_shot()`` when a bullet is created.
        """
        dt = max(0.0, float(dt_or_frame_scale))

        self.fire_cooldown = max(0.0, self.fire_cooldown - dt)
        self.blood_event_cooldown = max(0.0, self.blood_event_cooldown - dt)
        self.wants_to_fire = False

        if not self.is_alive:
            self.death_timer = max(0.0, self.death_timer - dt)
            return

        if self.is_reloading:
            self.reload_timer = max(0.0, self.reload_timer - dt)
            if self.reload_timer <= 0.0:
                self.is_reloading = False
                self.ammo = self.magazine_size

        vehicles = tuple(vehicles or ())
        if player_car is not None and all(vehicle is not player_car for vehicle in vehicles):
            vehicles += (player_car,)

        if not pursue or target_position is None:
            if self.ai_state == "guard":
                to_home = self.home - self.pos
                if to_home.length() > 20.0:
                    self._move_toward(self.home, dt, col_mask, vehicles, navigator)
            return

        target = pygame.Vector2(target_position)
        to_target = target - self.pos
        dist = to_target.length()

        if dist < 1.0:
            return

        # GUARD -> COMBAT transition check (player proximity)
        if self.ai_state == "guard":
            if dist <= self.GUARD_TO_COMBAT_PLAYER_DIST:
                self.activate_combat()

        if self.ai_state == "combat":
            self._has_target = True
            self._time_since_target_acquired += dt
        else:
            self._has_target = False
            self._time_since_target_acquired = 0.0

        # Aggressive combat positioning: close in to 140–220 px, never retreat backwards
        has_los = (
            navigator.line_clear(self.pos, target, col_mask)
            if (navigator is not None and col_mask is not None)
            else _has_clear_line_of_sight(self.pos, target, col_mask)
            if col_mask is not None
            else True
        )
        if self.ai_state == "combat":
            if dist > self.max_distance or not has_los:
                self.combat_state = "approach"
            elif dist < self.min_distance:
                # Hold close range and circle smoothly without retreating backward
                self.combat_state = "hold"
            else:
                if self.combat_state != "strafe":
                    self.combat_state = "strafe"
                    self._strafe_timer = random.uniform(1.8, 3.0)
                else:
                    self._strafe_timer -= dt
                    if self._strafe_timer <= 0.0:
                        self.strafe_direction *= -1
                        self._strafe_timer = random.uniform(1.8, 3.0)

        move_dir = pygame.Vector2(0, 0)
        desired_speed = self.COMBAT_SPEED if self.ai_state == "combat" else self.BASE_SPEED

        if self.ai_state == "combat":
            forward = to_target.normalize()
            strafe = pygame.Vector2(-forward.y, forward.x) * self.strafe_direction
            if self.combat_state == "approach":
                move_dir = forward
            elif self.combat_state == "hold":
                move_dir = strafe * 0.7
            else:  # "strafe"
                # Gently pull toward preferred distance (180 px) while strafing
                dist_error = dist - self.preferred_distance
                radial_bias = max(-0.25, min(0.35, dist_error / 80.0))
                move_dir = strafe + forward * radial_bias
                if move_dir.length_squared() > 0:
                    move_dir.normalize_ip()
        else:
            to_home = self.home - self.pos
            if to_home.length() > 30.0:
                move_dir = to_home.normalize()

        # Apply smooth obstacle-corner steering and solid collision movement
        if move_dir.length_squared() > 0:
            step_len = desired_speed * dt
            steer_dir = self._steer_around_obstacle(
                move_dir, max(step_len + 12.0, 20.0), col_mask, vehicles
            )
            target_move_angle = math.degrees(math.atan2(steer_dir.y, steer_dir.x))
            facing = (
                math.degrees(math.atan2(to_target.y, to_target.x))
                if self.ai_state == "combat"
                else target_move_angle
            )
            self._smooth_rotate(facing, dt)
            self.move_angle = target_move_angle

            prev_pos = pygame.Vector2(self.pos)
            new_pos = self.pos + steer_dir * step_len
            self.pos = self._slide_move(new_pos, col_mask, vehicles)
            # Flip strafe side cleanly if blocked against a wall or car
            if (
                self.ai_state == "combat"
                and self.combat_state in ("strafe", "hold")
                and step_len > 0.5
                and self.pos.distance_to(prev_pos) < step_len * 0.25
            ):
                self.strafe_direction *= -1
                self._avoid_side *= -1
                self._strafe_timer = random.uniform(1.5, 2.5)
        else:
            self.move_angle = self.angle

        # Keep aim locked smoothly onto the player and signal single-shot pistol readiness
        if self.ai_state == "combat" and self._has_target:
            target_angle = math.degrees(math.atan2(to_target.y, to_target.x))
            self._smooth_rotate_aim(target_angle, dt)
            self.aim_vector = pygame.Vector2(
                math.cos(math.radians(self.aim_angle)),
                math.sin(math.radians(self.aim_angle)),
            )

            aim_diff_deg = abs(self._get_aim_angle_diff(target_angle))
            can_fire = aim_diff_deg < math.degrees(self.MAX_FIRE_ANGLE_DIFF)
            reaction_ready = self._time_since_target_acquired >= self._reaction_delay

            if (
                can_fire
                and reaction_ready
                and not self.is_reloading
                and self.ammo > 0
                and self.fire_cooldown <= 0.0
                and has_los
                and dist <= self.WEAPON_RANGE
            ):
                self.wants_to_fire = True
        else:
            self.aim_angle = self.angle
            self.aim_vector = pygame.Vector2(
                math.cos(math.radians(self.aim_angle)),
                math.sin(math.radians(self.aim_angle)),
            )

    def take_damage(self, amount: float, *, impact_vector=None) -> None:
        if not self.is_alive:
            return
        if self.blood_event_cooldown <= 0.0:
            direction = (
                pygame.Vector2(impact_vector)
                if impact_vector is not None else pygame.Vector2()
            )
            self.blood_event = (pygame.Vector2(self.pos), direction)
            self.blood_event_cooldown = 12.0
        self.health = max(0.0, self.health - max(0.0, amount))
        if self.health <= 0:
            self.is_alive = False
            self.death_timer = 600.0

    def draw(self, screen, offset_x: float, offset_y: float) -> None:
        center = (round(self.pos.x + offset_x), round(self.pos.y + offset_y))
        if not self.is_alive:
            if self.death_timer <= 0:
                return
            pygame.draw.ellipse(screen, (105, 18, 22), (center[0] - 18, center[1] - 9, 36, 18))
            return
        
        if self.image is not None and self.original_image is not None:
            # Rotate sprite to face movement direction (like player)
            rotated = pygame.transform.rotate(self.original_image, -self.angle)
            rect = rotated.get_rect(center=center)
            screen.blit(rotated, rect)
        else:
            # Fallback drawing
            pygame.draw.circle(screen, (35, 45, 80), center, self.collision_radius)
            pygame.draw.circle(screen, (220, 175, 135), center, 6)
        
        # Draw weapon (aimed at aim_angle)
        weapon_texture = getattr(self, "weapon_texture", None)
        if weapon_texture is not None:
            aim = pygame.Vector2(getattr(self, "aim_vector", (0, -1)))
            if aim.length_squared():
                aim.normalize_ip()
            rotation = math.degrees(math.atan2(-aim.x, -aim.y))
            held = pygame.transform.rotate(weapon_texture, rotation)
            held_center = (
                center[0] + round(aim.x * 14),
                center[1] + round(aim.y * 14),
            )
            screen.blit(held, held.get_rect(center=held_center))


class Player:
    def __init__(self, x, y):
        self.pos = pygame.Vector2(x, y)
        self.speed = 2
        self.motion_velocity = pygame.Vector2()
        self.angle = 180  # 180 degrees points north (up) by default.
        self.is_moving = False
        self.health = 100.0
        self.max_health = 100.0

        self.original_image: Optional[pygame.Surface] = None
        self.image: Optional[pygame.Surface] = None
        try:
            raw = load_image("characters/atom.png", alpha=True)
            self.original_image = pygame.transform.scale(raw, (16, 16))
            self.image = self.original_image
        except (pygame.error, OSError) as exc:
            print(f"Не вдалося завантажити characters/atom.png: {exc}")

    def take_damage(self, amount: float) -> None:
        self.health = max(0.0, self.health - max(0.0, amount))

    def update(
        self,
        keys,
        col_mask,
        car_obj=None,
        npc_cars=None,
        frame_scale=1.0,
        *,
        cursor_world=None,
        armed=False,
        can_sprint=True,
        actors=(),
    ):
        move = pygame.Vector2(
            int(bool(keys[pygame.K_d] or keys[pygame.K_RIGHT])) -
            int(bool(keys[pygame.K_a] or keys[pygame.K_LEFT])),
            int(bool(keys[pygame.K_s] or keys[pygame.K_DOWN])) -
            int(bool(keys[pygame.K_w] or keys[pygame.K_UP])),
        )
        dt = max(0.0, frame_scale) / 60.0
        sprinting = can_sprint and keys[pygame.K_LSHIFT]
        speed = self.speed * 60.0 * (1.65 if sprinting else 1.0)
        self.motion_velocity = _actor_velocity_step(self.motion_velocity, move, speed, dt)
        facing = pygame.Vector2(cursor_world) - self.pos if armed and cursor_world is not None else move
        if facing.length_squared():
            target = math.degrees(math.atan2(facing.y, facing.x)) - 90.0
            self.angle = _actor_turn(self.angle, target, dt)
        vehicles = [*(npc_cars or ())]
        if car_obj is not None:
            vehicles.append(car_obj)
        previous = self.pos.copy()
        if col_mask is not None:
            desired_pos = self.pos + self.motion_velocity * dt
            _push_actors_on_contact(self.pos, desired_pos, col_mask, vehicles, actors)
            self.pos = _actor_slide(self.pos, desired_pos, col_mask, vehicles,
                                     actors=actors, separation=18.0)
        self.is_moving = self.pos.distance_squared_to(previous) > 1e-8

    def draw(self, screen, offset_x, offset_y):
        if self.image:
            # Negate the angle to match the game’s coordinate convention.
            rotated = pygame.transform.rotate(self.image, self.angle)

            # Center the sprite to prevent jitter.
            rect = rotated.get_rect(center=(self.pos.x + offset_x, self.pos.y + offset_y))
            screen.blit(rotated, rect)
        else:
            pygame.draw.circle(screen, (255, 200, 0), (int(self.pos.x + offset_x), int(self.pos.y + offset_y)), 8)


class SurvivalNeeds:
    """Track hunger and hourly health effects using in-game minutes."""

    HUNGER_DRAIN_PER_HOUR = 5.0
    STARVATION_DAMAGE_PER_HOUR = 10.0
    REGEN_PER_HOUR = 5.0

    def __init__(self, hunger=100.0, minutes_into_hour=0.0):
        self.hunger = max(0.0, min(100.0, float(hunger)))
        self.minutes_into_hour = max(0.0, min(59.999, float(minutes_into_hour)))

    @property
    def can_sprint(self) -> bool:
        return self.hunger > 20

    def advance(self, game_minutes: float, player: Player) -> int:
        """Apply hunger/health changes for each crossed in-game hour."""
        if game_minutes <= 0:
            return 0

        self.minutes_into_hour += game_minutes
        crossed_hours = int(self.minutes_into_hour // 60)
        self.minutes_into_hour -= crossed_hours * 60
        for _ in range(crossed_hours):
            if self.hunger <= 0:
                player.take_damage(self.STARVATION_DAMAGE_PER_HOUR)
                continue

            well_fed = self.hunger > 70
            self.hunger = max(0.0, self.hunger - self.HUNGER_DRAIN_PER_HOUR)
            if well_fed:
                player.health = min(
                    player.max_health,
                    player.health + self.REGEN_PER_HOUR,
                )
        return crossed_hours

    def sleep(self, game_minutes: float, player: Player) -> None:
        self.advance(game_minutes, player)
        self.hunger = 70.0


def _get_surface_grip(col_mask, surface_map, position, angle):
    grip = 1.0
    sample_offsets = (
        pygame.Vector2(),
        pygame.Vector2(20, 12),
        pygame.Vector2(20, -12),
        pygame.Vector2(-20, 12),
        pygame.Vector2(-20, -12),
    )
    for offset in sample_offsets:
        sample_pos = position + offset.rotate(-angle + 180)
        x, y = int(sample_pos.x), int(sample_pos.y)
        if surface_map is not None and surface_map.get_rect().collidepoint(x, y):
            color = surface_map.get_at((x, y))[:3]
            if color[2] > 120 and color[1] > 100 and color[0] < 60:
                grip = min(grip, 0.32)
                continue
        if col_mask is None or not col_mask.get_rect().collidepoint(x, y):
            continue
        red, green, blue = col_mask.get_at((x, y))[:3]
        if red > 220 and green > 210 and blue < 60:
            grip = min(grip, 1.0)
        elif red in range(150, 216) and green in range(85, 151) and blue in range(55, 121):
            grip = min(grip, 0.78)
        elif green > red and green > blue:
            grip = min(grip, 0.58)
    return grip


_HEADLIGHT_BEAM_BASE = pygame.Surface((340, 220), pygame.SRCALPHA)
pygame.draw.polygon(
    _HEADLIGHT_BEAM_BASE,
    (255, 245, 190, 80),
    ((0, 110), (340, 0), (340, 220)),
)
pygame.draw.polygon(
    _HEADLIGHT_BEAM_BASE,
    (255, 250, 215, 70),
    ((0, 110), (290, 55), (290, 165)),
)


def _get_headlight_beam(angle):
    forward = pygame.Vector2(1, 0).rotate(-angle + 180)
    screen_angle = math.degrees(math.atan2(forward.y, forward.x))
    return pygame.transform.rotate(_HEADLIGHT_BEAM_BASE, -screen_angle)


def _headlight_obstacle(col_mask, x, y):
    mask_width, mask_height = col_mask.get_size()
    if not (0 <= x < mask_width and 0 <= y < mask_height):
        return True

    pixel = col_mask.get_at((x, y))
    if pixel.r < 50 and pixel.g < 50 and pixel.b < 50:
        return True
    if pixel.r <= 200 or pixel.g >= 50 or pixel.b >= 50:
        return False

    red_neighbors = 0
    for neighbor_y in range(max(0, y - 1), min(mask_height, y + 2)):
        for neighbor_x in range(max(0, x - 1), min(mask_width, x + 2)):
            neighbor = col_mask.get_at((neighbor_x, neighbor_y))
            if neighbor.r > 200 and neighbor.g < 50 and neighbor.b < 50:
                red_neighbors += 1
    return red_neighbors >= 5


def _clip_headlight_beam(beam, beam_rect, world_origin, screen_origin, forward, col_mask):
    origin = pygame.Vector2(world_origin)
    screen_origin = pygame.Vector2(screen_origin)
    forward_angle = math.degrees(math.atan2(forward.y, forward.x))
    endpoints = []

    for angle_offset in range(-18, 19, 3):
        ray_direction = pygame.Vector2(1, 0).rotate(forward_angle + angle_offset)
        distance = 340
        for step in range(3, 341, 3):
            sample = origin + ray_direction * step
            if _headlight_obstacle(col_mask, int(sample.x), int(sample.y)):
                distance = step
                break
        endpoints.append(screen_origin + ray_direction * distance)

    clip_mask = pygame.Surface(beam.get_size(), pygame.SRCALPHA)
    polygon = [
        (round(screen_origin.x - beam_rect.left), round(screen_origin.y - beam_rect.top)),
        *[
            (round(point.x - beam_rect.left), round(point.y - beam_rect.top))
            for point in endpoints
        ],
    ]
    pygame.draw.polygon(clip_mask, (255, 255, 255, 255), polygon)
    clipped_beam = beam.copy()
    clipped_beam.blit(clip_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return clipped_beam


class Car:
    PHYSICS_PROFILES = _constants.VEHICLE_CONFIGS

    _ACCELERATION_BANDS = ((70.0, 0.9), (90.0, 0.35), (120.0, 0.16))
    _GEAR_UPSHIFT_KMH = (28.0, 52.0, 78.0, 105.0)
    _GEAR_SHIFT_FRAMES = 0.15 * FPS

    # Player vehicle handling tuning.  All values are expressed in the same
    # units as the rest of the class: ``speed`` is roughly km/h / 8 and the
    # steering angle is measured in degrees per frame at 60 FPS.
    _MIN_GRIP = 0.18                # never lose all control, even on ice
    _TRACTION_FLOOR = 0.35          # minimum throttle response on slick roads
    _BRAKE_GRIP_FLOOR = 0.35        # locked wheels still slow the car a little
    _HANDBRAKE_FORCE = 1.4          # handbrake vs. service brake strength
    _HANDBRAKE_STEER_BOOST = 1.5    # extra steering lock while drifting
    _REVERSE_SPEED_RATIO = 0.5      # reverse top speed relative to forward
    _COAST_FRICTION_SCALE = 0.75    # maps Wheel upgrades onto rolling drag
    _STEER_RESPONSE = 0.32          # how quickly the steering input settles
    _STEER_MAX_DEG = 5.0            # tight lock at crawling speed
    _STEER_MIN_DEG = 2.2            # calm lock at motorway speed
    _STEER_FULL_SPEED_KMH = 140.0   # speed at which the lock reaches minimum
    _STEER_GRIP_FLOOR = 0.45        # understeer on low-grip surfaces
    _LONGITUDINAL_GRIP_FLOOR = 0.4
    _DRIFT_MIN_KMH = 38.0           # no drifting at pedestrian speeds
    _HARD_TURN_KMH = 65.0           # sustained turn needed to break traction
    _HARD_TURN_INPUT = 0.55

    def __init__(self, x, y):
        self.pos = pygame.Vector2(x, y)
        self.angle = 0
        self.speed: float = 0.0
        self.vehicle_class = "sport"
        self.is_police = False
        self.handling = 0.82
        self.max_speed = 16.25
        self.accel = 0.09
        self.friction = 0.04
        self.brake_force = 0.3
        self.drive_type = "RWD"
        self.has_abs = True
        self.mass = 1450.0
        self.acceleration_factor = 1.12
        self.braking_factor = 0.96
        self.tire_grip = 1.08
        self.base_max_speed = self.max_speed
        self.damage_zones = {"front": 100.0, "rear": 100.0, "left": 100.0, "right": 100.0}
        self.damage_visual_stage = 0
        self._last_damage_zone = "front"
        self.broken_headlights = set()
        self.camera_shake = 0.0
        self._damage_steer_bias = 0.0
        self.collision_sparks = []
        self.turn_signal_side = 0
        self.turn_signal_clear_timer = 0.0
        self.engine_upgrade = 0
        self.wheel_upgrade = 0
        self.motion_velocity = pygame.Vector2()
        self.yaw_rate = 0.0
        self.suspension_pitch = 0.0
        self.suspension_roll = 0.0
        self._gear_shift_timer = 0.0
        self._gear_shift_kick = 0.0
        self.current_gear = 1
        self.engine_rpm = 900.0
        self.wheels_locked = False
        # Smoothed steering input (-1 .. 1).  It makes turn-in and turn-out
        # gradual instead of snapping the car to a new heading instantly.
        self.steer_input = 0.0

        self.skid_marks = []
        self.just_hit = False
        self.collision_type = None
        self.collision_entity = None
        self._collision_entity = None
        self.collision_fine_pending = False
        self.is_drifting = False
        self.is_braking = False

        # --- Vehicle damage system ---
        self.health = 180.0  # Current health.
        self.max_health = 180.0
        self.smoke_particles = []
        self.is_broken = False  # Whether the car is disabled.
        self.repair_progress = 0  # Repair progress in frames (360 frames equals 6 seconds).
        # -----------------------

        self.ui_x = 950
        self.ui_y = 600
        self.ui_radius = 75

        self.ui_font = _cached_ui_font(None, 20)

        try:
            self.image = load_image("cars/tornado/tornado_special.png", alpha=True)
            self.image = pygame.transform.scale(self.image, (96, 48))
        except (pygame.error, OSError):
            self.image = pygame.Surface((96, 48))
            self.image.fill((0, 0, 255))
        self.original_image = self.image.copy()
        self.apply_vehicle_profile("sport")

    def apply_vehicle_profile(self, vehicle_class):
        profile = self.PHYSICS_PROFILES.get(
            vehicle_class, self.PHYSICS_PROFILES["sport"]
        )
        self.mass = float(profile["mass"])
        self.acceleration_factor = float(profile["acceleration"])
        self.braking_factor = float(profile["braking"])
        self.tire_grip = float(profile["tire_grip"])
        self.drive_type = profile["drive_type"]
        self.has_abs = bool(profile["has_abs"])
        self.vehicle_class = vehicle_class

    def _damage_vehicle(self, impact_velocity, entity=None):
        forward = pygame.Vector2(1, 0).rotate(-self.angle + 180)
        side = pygame.Vector2(-forward.y, forward.x)
        impact_direction = pygame.Vector2(impact_velocity)
        if impact_direction.length_squared() == 0:
            impact_direction = forward
        longitudinal = impact_direction.dot(forward)
        lateral = impact_direction.dot(side)
        zone = (
            "front" if longitudinal > abs(lateral)
            else "rear" if longitudinal < -abs(lateral)
            else "left" if lateral > 0
            else "right"
        )
        other_mass = max(700.0, float(getattr(entity, "mass", 1500.0)))
        impact = impact_velocity.length()
        damage = min(45.0, impact * 2.2 * (other_mass / self.mass) ** 0.25)
        if zone == "rear":
            damage *= 0.4
        if getattr(entity, "is_police", False):
            damage *= 0.4
        self.damage_zones[zone] = max(0.0, self.damage_zones[zone] - damage)
        self._last_damage_zone = zone
        self.health = max(0.0, self.health - damage)
        if zone == "front" and damage >= 12.0:
            self.broken_headlights.add(0 if lateral >= 0 else 1)
        impact_normal = {
            "front": forward,
            "rear": -forward,
            "left": side,
            "right": -side,
        }[zone]
        impact_point = self.pos + impact_normal * 30.0
        for _ in range(min(8, max(2, int(impact // 2)))):
            velocity = pygame.Vector2(
                random.uniform(-2.8, 2.8), random.uniform(-3.2, 1.0)
            )
            self.collision_sparks.append(
                [pygame.Vector2(impact_point), velocity, random.uniform(8.0, 16.0)]
            )
        self.collision_sparks[:] = self.collision_sparks[-24:]
        self.camera_shake = max(self.camera_shake, min(12.0, impact * 1.5))
        if self.health <= 0.0:
            self.is_broken = True
        front_damage = 100.0 - self.damage_zones["front"]
        side_damage = (
            (100.0 - self.damage_zones["left"])
            - (100.0 - self.damage_zones["right"])
        )
        self.max_speed = self.base_max_speed * max(0.45, 1.0 - front_damage * 0.0035)
        self._damage_steer_bias = max(-0.7, min(0.7, side_damage * 0.003))
        stage = max(
            int((100.0 - value) // 20.0) for value in self.damage_zones.values()
        )
        if stage != self.damage_visual_stage:
            self.damage_visual_stage = stage

    def _accelerate_forward(self, frame_scale, traction=1.0):
        remaining_frames = frame_scale
        max_kmh = self.max_speed * 8
        mass_factor = max(0.72, min(1.16, (1450.0 / max(self.mass, 500.0)) ** 0.38))
        if self.drive_type == "AWD":
            traction = min(1.12, traction * 1.12)
        elif self.drive_type == "RWD":
            traction *= 0.94
        else:
            traction *= 0.97

        while remaining_frames > 0:
            current_kmh = self.speed * 8
            if current_kmh >= max_kmh:
                self.speed = self.max_speed
                return

            for limit_kmh, acceleration_per_frame in self._ACCELERATION_BANDS:
                if current_kmh < limit_kmh:
                    band_limit = min(limit_kmh, max_kmh)
                    acceleration_per_frame *= (
                        traction * self.acceleration_factor * mass_factor
                    )
                    break
            else:
                band_limit = max_kmh
                acceleration_per_frame = (
                    self._ACCELERATION_BANDS[-1][1]
                    * traction
                    * self.acceleration_factor
                    * mass_factor
                )

            frames_to_limit = (band_limit - current_kmh) / acceleration_per_frame
            applied_frames = min(remaining_frames, frames_to_limit)
            current_kmh += acceleration_per_frame * applied_frames
            self.speed = min(current_kmh / 8, self.max_speed)
            remaining_frames -= applied_frames

    def _apply_brake(self, frame_scale, force, grip):
        """Decelerate toward a standstill, losing efficiency on slick roads."""
        mass_factor = max(0.68, min(1.15, (1450.0 / max(self.mass, 500.0)) ** 0.24))
        deceleration = (
            force * self.braking_factor * mass_factor
            * max(self._BRAKE_GRIP_FLOOR, grip) * frame_scale
        )
        if self.speed > 0:
            self.speed = max(0.0, self.speed - deceleration)
        elif self.speed < 0:
            self.speed = min(0.0, self.speed + deceleration)

    def _coast(self, frame_scale, grip, multiplier=1.0):
        """Rolling resistance; Wheel upgrades raise ``friction``."""
        rate = min(
            0.5,
            self.friction * self._COAST_FRICTION_SCALE * (0.45 + 0.55 * grip) * multiplier,
        )
        self.speed *= (1.0 - rate) ** max(frame_scale, 0.0)

    def _update_automatic_transmission(self, frame_scale):
        self._gear_shift_timer = max(0.0, self._gear_shift_timer - frame_scale)
        self._gear_shift_kick = max(0.0, self._gear_shift_kick - frame_scale * 0.12)
        speed_kmh = abs(self.speed) * 8.0
        next_gear = self.current_gear
        if (
            self.current_gear < 5
            and speed_kmh >= self._GEAR_UPSHIFT_KMH[self.current_gear - 1]
        ):
            next_gear += 1
        elif self.current_gear > 1:
            downshift_at = self._GEAR_UPSHIFT_KMH[self.current_gear - 2] * 0.72
            if speed_kmh < downshift_at:
                next_gear -= 1
        if next_gear != self.current_gear:
            self.current_gear = next_gear
            self._gear_shift_timer = self._GEAR_SHIFT_FRAMES
            self._gear_shift_kick = 1.0
        gear_speed = max(0.0, min(1.0, speed_kmh / 130.0))
        self.engine_rpm = 900.0 + gear_speed * (6200.0 / self.current_gear)

    def _update_steering(
        self, left_pressed, right_pressed, frame_scale, grip, handbrake_pressed
    ):
        """Smooth the input and apply a speed-sensitive, grip-limited lock."""
        target = (1.0 if left_pressed else 0.0) - (1.0 if right_pressed else 0.0)
        blend = 1.0 - (1.0 - self._STEER_RESPONSE) ** max(frame_scale, 0.0)
        self.steer_input += (target - self.steer_input) * blend
        if abs(self.steer_input) < 0.01:
            self.steer_input = 0.0
        if abs(self.speed) <= 0.5 or (
            self.steer_input == 0.0 and self._damage_steer_bias == 0.0
        ):
            return

        current_kmh = abs(self.speed) * 8.0
        speed_ratio = min(current_kmh / self._STEER_FULL_SPEED_KMH, 1.0)
        steer = self._STEER_MAX_DEG + (self._STEER_MIN_DEG - self._STEER_MAX_DEG) * speed_ratio
        if handbrake_pressed:
            steer *= self._HANDBRAKE_STEER_BOOST
        steer_grip = self._STEER_GRIP_FLOOR + (1.0 - self._STEER_GRIP_FLOOR) * grip
        if self.wheels_locked:
            steer_grip *= 0.38
        direction = 1 if self.speed > 0 else -1
        target_yaw_rate = (
            self.steer_input * steer * steer_grip * direction
            + self._damage_steer_bias
        )
        yaw_response = 0.32 * (1450.0 / max(self.mass, 500.0)) ** 0.16
        yaw_blend = 1.0 - (1.0 - min(0.65, yaw_response)) ** frame_scale
        self.yaw_rate += (target_yaw_rate - self.yaw_rate) * yaw_blend
        self.angle += self.yaw_rate * frame_scale

    def _resolve_rotation_collision(self, prev_angle, col_mask, npc_cars=None):
        """Prevent body rotation from clipping into walls; gently push out or block angle."""
        if col_mask is None or self.angle == prev_angle:
            return
        overlap = traffic._static_overlap_area(self, self.pos, col_mask)
        if overlap == 0:
            return

        # Compute push-out direction away from overlapping wall pixels, then try small offsets.
        directions = []
        obstacle_mask = traffic._world_obstacle_mask(col_mask)
        car_mask = traffic._vehicle_mask(self)
        rect = traffic._rotated_car_rect(self, self.pos)
        overlap_mask = car_mask.overlap_mask(obstacle_mask, (-rect.left, -rect.top))
        if overlap_mask.count() > 0:
            cx, cy = overlap_mask.centroid()
            away = pygame.Vector2(rect.width * 0.5 - cx, rect.height * 0.5 - cy)
            if away.length_squared() > 1e-6:
                directions.append(away.normalize())
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)):
            directions.append(pygame.Vector2(dx, dy).normalize())

        for dist in (1.0, 2.0, 4.0, 6.0, 8.0, 10.0):
            for direction in directions:
                candidate = self.pos + direction * dist
                if traffic._static_overlap_area(self, candidate, col_mask) == 0:
                    collision_type, _ = traffic._collision_at_position(
                        self, candidate, npc_cars, col_mask
                    )
                    if collision_type is None:
                        self.pos.update(candidate)
                        return

        # Wedged against obstacle: revert rotation so the car never clips into the wall.
        self.angle = prev_angle
        self.yaw_rate = 0.0

    def _resolve_collision(
        self, velocity, forward, npc_cars, col_mask, pedestrians=(),
        frame_scale=1.0,
    ):
        """Stop, slide along a wall or bounce, without getting stuck jittering."""
        step = velocity
        impact_speed = velocity.length()
        collision_type, collision_entity = traffic.collision_at(
            self, self.pos + step, npc_cars, col_mask, pedestrians
        )
        if collision_type is None:
            collision_type = "static"
        self.collision_type = collision_type
        self.collision_entity = collision_entity
        if collision_type in ("vehicle", "pedestrian"):
            self.collision_fine_pending = (
                collision_entity is not self._collision_entity and impact_speed > 1.5
            )
            self._collision_entity = collision_entity
        else:
            self.collision_fine_pending = False
            self._collision_entity = None

        impulse_applied = False
        if collision_type == "vehicle" and collision_entity is not None:
            normal = self.pos - pygame.Vector2(collision_entity.pos)
            if normal.length_squared() == 0:
                normal = -velocity
            impulse_applied = traffic._apply_vehicle_impulse(
                self, collision_entity, normal, frame_scale
            )
        elif collision_type == "pedestrian" and collision_entity is not None:
            if hasattr(collision_entity, "motion_velocity") and velocity.length_squared():
                collision_entity.motion_velocity += velocity.normalize() * min(
                    7.0, impact_speed * 0.8
                )
            if hasattr(collision_entity, "take_damage") and impact_speed > 1.5:
                collision_entity.take_damage(
                    impact_speed * 14.0, impact_vector=velocity
                )

        if impact_speed > 1.5:
            self.just_hit = True
            if collision_type != "vehicle":
                self._damage_vehicle(velocity, collision_entity)

        def is_clear(position):
            return traffic.can_move_to(
                self, position, npc_cars, col_mask, pedestrians=pedestrians
            )

        # A glancing impact should scrape along the obstacle instead of
        # stopping the car dead; keep whichever axis still has room.
        slides = [
            axis
            for axis in (pygame.Vector2(step.x, 0), pygame.Vector2(0, step.y))
            if axis.length_squared() > 0 and is_clear(self.pos + axis)
        ]
        if slides:
            best = max(slides, key=lambda axis: axis.length_squared())
            self.pos += best
            if abs(step.x) > 0 and abs(best.x) < 1e-6:
                self.motion_velocity.x = 0
            if abs(step.y) > 0 and abs(best.y) < 1e-6:
                self.motion_velocity.y = 0
        elif impact_speed > 3.0 and not impulse_applied:
            # A solid hit rebounds proportionally to the impact energy.
            bounce = min(0.5, 0.15 + impact_speed * 0.02)
            self.motion_velocity *= -bounce
        else:
            # Gentle contact (e.g. holding the throttle into a wall) must not
            # produce repeated damage or an oscillating car.
            self.motion_velocity.update(0, 0)

        self.speed = max(
            -self.max_speed / 2,
            min(self.max_speed, self.motion_velocity.dot(forward)),
        )

    def update(
        self,
        keys,
        col_mask,
        active,
        npc_cars=None,
        frame_scale=1.0,
        surface_map=None,
        weather_grip=1.0,
        pedestrians=(),
    ):
        frame_scale = max(0.0, frame_scale)
        previous_speed = self.speed
        self.just_hit = False
        self.collision_type = None
        self.collision_entity = None
        self.collision_fine_pending = False
        self._collision_damage_cooldown = max(
            0.0, getattr(self, "_collision_damage_cooldown", 0.0) - frame_scale
        )
        throttle = False
        brake_reverse = False
        handbrake_pressed = False
        left_pressed = False
        right_pressed = False
        self.is_drifting = False
        self.is_braking = False
        self.wheels_locked = False
        surface_grip = _get_surface_grip(col_mask, surface_map, self.pos, self.angle)
        surface_grip *= max(0.1, min(1.0, weather_grip))
        grip = max(self._MIN_GRIP, surface_grip)
        forward = pygame.Vector2(1, 0).rotate(-self.angle + 180)
        front_axle_grip = _get_surface_grip(
            col_mask, surface_map, self.pos + forward * 22, self.angle
        ) * max(0.1, min(1.0, weather_grip))
        rear_axle_grip = _get_surface_grip(
            col_mask, surface_map, self.pos - forward * 22, self.angle
        ) * max(0.1, min(1.0, weather_grip))
        # A broken car does not respond to controls.
        if self.is_broken:
            active = False

        if not active:
            self.steer_input *= 0.5 ** frame_scale
            self._coast(frame_scale, grip, multiplier=1.6)
            if abs(self.speed) <= 0.1:
                self.speed = 0.0
        else:
            # 1. Speed control. Handbrake outranks the brake, the brake
            # outranks the throttle, and reverse is capped independently.
            throttle = keys[pygame.K_w] or keys[pygame.K_UP]
            brake_reverse = keys[pygame.K_s] or keys[pygame.K_DOWN]
            handbrake_pressed = keys[pygame.K_SPACE]
            self._update_automatic_transmission(frame_scale)
            self.is_braking = (
                (brake_reverse and self.speed > 0)
                or (throttle and self.speed < 0)
                or (handbrake_pressed and abs(self.speed) > 0.1)
            )
            brake_efficiency = 1.0
            if not self.has_abs and brake_reverse and self.speed > 7.5:
                self.wheels_locked = True
                brake_efficiency = 0.58

            if handbrake_pressed:
                self._apply_brake(
                    frame_scale, self.brake_force * self._HANDBRAKE_FORCE, grip
                )
            elif brake_reverse and throttle:
                if abs(self.speed) > 0.1:
                    self._apply_brake(
                        frame_scale, self.brake_force * brake_efficiency, grip
                    )
                else:
                    self.speed = 0.0
            elif throttle:
                if self.speed < -0.1:
                    self._apply_brake(frame_scale, self.brake_force, grip)
                elif self._gear_shift_timer > 0.0:
                    self._coast(frame_scale, grip, multiplier=0.15)
                else:
                    driven_grip = (
                        max(front_axle_grip, rear_axle_grip)
                        if self.drive_type == "AWD"
                        else front_axle_grip
                        if self.drive_type == "FWD"
                        else rear_axle_grip
                    )
                    self._accelerate_forward(
                        frame_scale,
                        max(self._TRACTION_FLOOR, min(grip, driven_grip)),
                    )
            elif brake_reverse:
                if self.speed > 0.1:
                    self._apply_brake(
                        frame_scale, self.brake_force * brake_efficiency, grip
                    )
                else:
                    reverse_accel = (
                        self.accel
                        * self.acceleration_factor
                        * max(self._TRACTION_FLOOR, grip)
                        * frame_scale
                    )
                    if abs(self.speed) > 10:
                        reverse_accel /= 3.0
                    self.speed = max(
                        self.speed - reverse_accel,
                        -self.max_speed * self._REVERSE_SPEED_RATIO,
                    )
            else:
                self._coast(frame_scale, grip)

            # 2. Steering.
            left_pressed = keys[pygame.K_a] or keys[pygame.K_LEFT]
            right_pressed = keys[pygame.K_d] or keys[pygame.K_RIGHT]
            if left_pressed != right_pressed:
                self.turn_signal_side = -1 if left_pressed else 1
                self.turn_signal_clear_timer = 0.0
            elif self.turn_signal_side:
                self.turn_signal_clear_timer += frame_scale
                if self.turn_signal_clear_timer >= 30.0:
                    self.turn_signal_side = 0
                    self.turn_signal_clear_timer = 0.0
            prev_angle = self.angle
            self._update_steering(
                left_pressed,
                right_pressed,
                frame_scale,
                grip,
                handbrake_pressed and abs(self.speed) > 0.5,
            )
            self._resolve_rotation_collision(prev_angle, col_mask, npc_cars)
        active_handbrake = handbrake_pressed and abs(self.speed) > 0.5
        if not active and self.turn_signal_side:
            self.turn_signal_clear_timer += frame_scale
            if self.turn_signal_clear_timer >= 30.0:
                self.turn_signal_side = 0
                self.turn_signal_clear_timer = 0.0
        self.collision_sparks[:] = [
            [position + velocity * frame_scale, velocity, lifetime - frame_scale]
            for position, velocity, lifetime in self.collision_sparks
            if lifetime > frame_scale
        ]

        # 3. Movement and collision. Momentum is split into a longitudinal
        # part (chasing engine speed) and a lateral part (bleeding off with
        # grip), which gives understeer and controllable, sliding drifts.
        current_kmh = abs(self.speed) * 8.0
        hard_turn = active and abs(self.steer_input) > self._HARD_TURN_INPUT
        drift_turn_speed = self._HARD_TURN_KMH * (0.55 + 0.45 * grip)
        self.is_drifting = (
            active
            and current_kmh > self._DRIFT_MIN_KMH
            and (
                (active_handbrake and current_kmh > 25.0)
                or (hard_turn and current_kmh > drift_turn_speed)
            )
        )
        forward = pygame.Vector2(1, 0).rotate(-self.angle + 180)
        if self.is_drifting:
            drift_intensity = min(
                (current_kmh - self._DRIFT_MIN_KMH) / 90.0, 1.0
            ) ** 1.5
            lateral_grip = (0.55 - 0.35 * drift_intensity) * surface_grip
            if active_handbrake:
                lateral_grip *= 0.28
            if current_kmh >= 100.0:
                loss_per_second = 7.0 if current_kmh <= 110.0 else 10.0
                speed_loss = loss_per_second * frame_scale / (60.0 * 8.0)
                if self.speed > 0:
                    self.speed = max(0.0, self.speed - speed_loss)
                elif self.speed < 0:
                    self.speed = min(0.0, self.speed + speed_loss)
        else:
            lateral_grip = (
                0.42 if current_kmh > 30.0 else 0.65
            ) * surface_grip * self.handling
        long_grip = self._LONGITUDINAL_GRIP_FLOOR + (
            1.0 - self._LONGITUDINAL_GRIP_FLOOR
        ) * grip
        long_blend = 1.0 - (1.0 - long_grip) ** frame_scale
        side = pygame.Vector2(-forward.y, forward.x)
        longitudinal = self.motion_velocity.dot(forward)
        lateral = self.motion_velocity.dot(side)
        previous_lateral = lateral
        front_lateral_grip = lateral_grip * self.tire_grip * front_axle_grip
        rear_lateral_grip = lateral_grip * self.tire_grip * rear_axle_grip
        speed_ratio = min(1.0, current_kmh / 100.0)
        turn_load = abs(self.steer_input) * speed_ratio
        if self.drive_type == "RWD" and throttle:
            rear_lateral_grip *= max(0.52, 1.0 - 0.38 * turn_load)
        elif self.drive_type == "FWD":
            front_lateral_grip *= max(0.58, 1.0 - 0.32 * speed_ratio)
        else:
            offroad_bonus = 1.0 + (
                1.0 - min(front_axle_grip, rear_axle_grip)
            ) * 0.16
            front_lateral_grip *= offroad_bonus
            rear_lateral_grip *= offroad_bonus
        lateral_grip = (front_lateral_grip + rear_lateral_grip) * 0.5
        if self.is_drifting:
            lateral_grip *= self.handling
        if self.wheels_locked:
            lateral_grip *= 0.46
        lat_blend = 1.0 - (
            1.0 - max(0.01, min(0.95, lateral_grip))
        ) ** frame_scale
        self.motion_velocity = (
            forward * (longitudinal + (self.speed - longitudinal) * long_blend)
            + side * (lateral * (1.0 - lat_blend))
        )
        if frame_scale > 0.0:
            longitudinal_accel = (self.speed - previous_speed) / frame_scale
            lateral_accel = (
                self.motion_velocity.dot(side) - previous_lateral
            ) / frame_scale
            pitch_target = max(-5.0, min(5.0, -longitudinal_accel * 2.4))
            pitch_target += self._gear_shift_kick * 1.2
            roll_target = max(-7.0, min(7.0, -lateral_accel * 1.8))
            suspension_blend = 1.0 - 0.82 ** frame_scale
            self.suspension_pitch += (
                pitch_target - self.suspension_pitch
            ) * suspension_blend
            self.suspension_roll += (
                roll_target - self.suspension_roll
            ) * suspension_blend
        velocity = self.motion_velocity
        old_pos = pygame.Vector2(self.pos)
        next_pos = self.pos + velocity * frame_scale

        # Smoke keeps updating even while the car is stationary.
        self.update_smoke_particles(frame_scale)
        self.skid_marks = [
            (*mark[:4], mark[4] + frame_scale)
            for mark in self.skid_marks
            if len(mark) > 4 and mark[4] + frame_scale < 900.0
        ]
        if self.health < self.max_health * 0.5:
            spawn_chance = 2 if self.health < self.max_health * 0.2 else 10
            if random.random() < min(1.0, frame_scale / spawn_chance):
                self.create_smoke_particle()
        if (
            self.damage_zones["front"] < 55.0
            and random.random() < min(1.0, frame_scale / 8.0)
        ):
            self.create_smoke_particle("front")

        if traffic.can_move_to(
            self, next_pos, npc_cars, col_mask, pedestrians=pedestrians
        ):
            self.pos = next_pos
            self._collision_entity = None
            # Tire tracks.
            if (
                (self.is_braking and abs(self.speed) > 2.0)
                or self.is_drifting
                or self.wheels_locked
            ):
                off_l = pygame.Vector2(0, 16).rotate(-self.angle + 180)
                off_r = pygame.Vector2(0, -16).rotate(-self.angle + 180)
                back_axle = forward * 35
                p1_l, p1_r = (old_pos - back_axle) + off_l, (old_pos - back_axle) + off_r
                p2_l, p2_r = (self.pos - back_axle) + off_l, (self.pos - back_axle) + off_r
                self.skid_marks.append((p1_l, p2_l, p1_r, p2_r))
                self.skid_marks[-1] = (*self.skid_marks[-1], 0.0)
                if len(self.skid_marks) > 280:
                    self.skid_marks.pop(0)
                if self.wheels_locked and random.random() < min(1.0, frame_scale / 3.0):
                    self.create_smoke_particle("tires")
        else:
            self._resolve_collision(
                velocity, forward, npc_cars, col_mask, pedestrians=pedestrians,
                frame_scale=frame_scale,
            )

    def create_smoke_particle(self, zone=None):
        """Create a smoke particle near the damaged panel or locked tires."""
        forward = pygame.Vector2(1, 0).rotate(-self.angle + 180)
        side = pygame.Vector2(-forward.y, forward.x)
        if zone == "front":
            smoke_origin = self.pos + forward * 38
        elif zone == "tires":
            smoke_origin = self.pos - forward * 28 + side * random.choice((-14, 14))
        else:
            smoke_origin = self.pos
        spawn_x = smoke_origin.x + random.randint(-5, 5)
        spawn_y = smoke_origin.y + random.randint(-5, 5)

        particle = [
            spawn_x,  # 0: x
            spawn_y,  # 1: y
            random.randint(5, 10),  # 2: radius
            random.randint(150, 200),  # 3: alpha
            random.uniform(1.0, 2.5),  # 4: upward velocity
            random.randint(40, 70)  # 5: lifetime
        ]
        if len(self.smoke_particles) < 120:
            self.smoke_particles.append(particle)

    def update_smoke_particles(self, frame_scale=1.0):
        """Update all existing smoke particles."""
        alive = []
        for p in self.smoke_particles:
            p[1] -= p[4] * frame_scale  # Move the particle upward by changing y.
            p[2] += 0.3 * frame_scale  # Increase the radius as the particle expands.
            p[3] -= 3 * frame_scale  # Reduce opacity (alpha).
            p[5] -= frame_scale  # Decrease the remaining lifetime.
            if p[3] > 0 and p[5] > 0:
                alive.append(p)
        self.smoke_particles[:] = alive

    def draw_headlights(self, screen, offset_x, offset_y, col_mask=None):
        self.draw_headlight_beams(screen, offset_x, offset_y, col_mask)
        self.draw_headlight_lamps(screen, offset_x, offset_y)

    def draw_headlight_beams(self, screen, offset_x, offset_y, col_mask=None):
        center = pygame.Vector2(self.pos.x + offset_x, self.pos.y + offset_y)
        forward = pygame.Vector2(1, 0).rotate(-self.angle + 180)
        side = pygame.Vector2(-forward.y, forward.x)
        beam = _get_headlight_beam(self.angle)

        for index, lamp_offset in enumerate((side * 13, side * -13)):
            if index in self.broken_headlights:
                continue
            world_origin = self.pos + forward * 43 + lamp_offset
            screen_origin = center + forward * 43 + lamp_offset
            beam_rect = beam.get_rect(center=screen_origin + forward * 170)
            clipped_beam = (
                _clip_headlight_beam(
                    beam,
                    beam_rect,
                    world_origin,
                    screen_origin,
                    forward,
                    col_mask,
                )
                if col_mask is not None
                else beam
            )
            screen.blit(clipped_beam, beam_rect)

    def draw_headlight_lamps(self, screen, offset_x, offset_y):
        center = pygame.Vector2(self.pos.x + offset_x, self.pos.y + offset_y)
        forward = pygame.Vector2(1, 0).rotate(-self.angle + 180)
        side = pygame.Vector2(-forward.y, forward.x)
        front_center = center + forward * 43
        for index, lamp_center in enumerate(
            (front_center + side * 13, front_center - side * 13)
        ):
            if index in self.broken_headlights:
                continue
            if self.damage_zones["front"] < 45.0 and (
                pygame.time.get_ticks() // 130 + index
            ) % 2:
                continue
            pygame.draw.circle(
                screen,
                (255, 250, 190),
                (round(lamp_center.x), round(lamp_center.y)),
                4,
            )

    def draw(self, screen, offset_x, offset_y, lights_on=False, col_mask=None):
        center = pygame.Vector2(
            self.pos.x + offset_x,
            self.pos.y + offset_y,
        )
        forward = pygame.Vector2(1, 0).rotate(-self.angle + 180)
        side = pygame.Vector2(-forward.y, forward.x)

        if lights_on:
            self.draw_headlight_beams(screen, offset_x, offset_y, col_mask)

        for mark in self.skid_marks:
            p1l, p2l, p1r, p2r = mark[:4]
            age = mark[4] if len(mark) > 4 else 0.0
            shade = max(10, int(45 * (1.0 - age / 900.0)))
            pygame.draw.line(screen, (shade, shade, shade), (p1l.x + offset_x, p1l.y + offset_y),
                             (p2l.x + offset_x, p2l.y + offset_y), 5)
            pygame.draw.line(screen, (shade, shade, shade), (p1r.x + offset_x, p1r.y + offset_y),
                             (p2r.x + offset_x, p2r.y + offset_y), 5)

        # Use the same cached rotated sprite that the collision mask is built
        # from, so the visible car and its collision silhouette stay identical.
        rotated, _collision_image_key = traffic._car_image(self)
        rect = rotated.get_rect(center=center)

        screen.blit(rotated, rect)
        if lights_on:
            self.draw_headlight_lamps(screen, offset_x, offset_y)
        rear_light_color = (
            (245, 245, 245) if self.speed < -0.1
            else (255, 0, 0) if self.is_braking
            else (125, 18, 12)
        )
        rear_light_radius = 7 if self.is_braking else 3
        rear_center = center - forward * 39
        for lamp_center in (rear_center + side * 13, rear_center - side * 13):
            pygame.draw.circle(
                screen,
                rear_light_color,
                (round(lamp_center.x), round(lamp_center.y)),
                rear_light_radius,
            )
        if self.is_broken and abs(self.speed) < 0.1 and (
            pygame.time.get_ticks() // 350
        ) % 2:
            for lamp_center in (rear_center + side * 13, rear_center - side * 13):
                pygame.draw.circle(
                    screen, (255, 150, 25),
                    (round(lamp_center.x), round(lamp_center.y)), 4,
                )
        signal_on = (pygame.time.get_ticks() // 250) % 2 == 0
        hazards = self.health <= self.max_health * 0.25
        if signal_on and (hazards or self.turn_signal_side):
            sides = (-1, 1) if hazards else (self.turn_signal_side,)
            for signal_side in sides:
                side_offset = side * (signal_side * 13)
                for lamp_center in (
                    center + forward * 39 + side_offset,
                    rear_center + side_offset,
                ):
                    pygame.draw.circle(
                        screen, (255, 155, 25),
                        (round(lamp_center.x), round(lamp_center.y)), 4,
                    )
        if self.is_police and signal_on:
            roof = center + side * 4
            pygame.draw.circle(
                screen, (255, 45, 35),
                (round(roof.x - side.x * 5), round(roof.y - side.y * 5)), 3,
            )
            pygame.draw.circle(
                screen, (40, 100, 255),
                (round(roof.x + side.x * 5), round(roof.y + side.y * 5)), 3,
            )
        for position, _velocity, lifetime in self.collision_sparks:
            alpha_ratio = min(1.0, lifetime / 16.0)
            spark_color = (255, int(145 + 90 * alpha_ratio), 65)
            spark_pos = pygame.Vector2(position.x + offset_x, position.y + offset_y)
            pygame.draw.line(
                screen, spark_color,
                spark_pos, spark_pos - _velocity * 2.5, 2,
            )

    def draw_speedometer(self, screen):
        r = self.ui_radius
        # Keep the speedometer beside the bottom-right radar, using the
        # minimap's dimensions and margin so both widgets stay aligned.
        radar_center_x = screen.get_width() - MINIMAP_MARGIN - MINIMAP_SIZE // 2
        radar_outer_radius = MINIMAP_SIZE // 2 + MINIMAP_RIM_OUTSET
        center = (
            radar_center_x - radar_outer_radius - SPEEDOMETER_RADAR_GAP - (r + 5),
            screen.get_height() - MINIMAP_MARGIN - MINIMAP_SIZE // 2,
        )

        # Draw the health bar above the speedometer.
        bar_width = 100
        bar_height = 10
        bar_x = center[0] - bar_width // 2
        bar_y = center[1] - r - 30

        # The color shifts from green to red.
        hp_ratio = self.health / self.max_health
        hp_color = (int(255 * (1 - hp_ratio)), int(255 * hp_ratio), 0)

        # Gray health-bar background.
        pygame.draw.rect(screen, (50, 50, 50), (bar_x, bar_y, bar_width, bar_height))
        # Current health.
        pygame.draw.rect(screen, hp_color, (bar_x, bar_y, int(bar_width * hp_ratio), bar_height))
        # Border.
        pygame.draw.rect(screen, (200, 200, 200), (bar_x, bar_y, bar_width, bar_height), 1)

        # Additional speedometer markings.
        pygame.draw.circle(screen, (20, 20, 20), center, r + 5)
        pygame.draw.circle(screen, (0, 0, 0), center, r)

        speed_labels = [0, 20, 40, 60, 80, 100, 120]
        for km in speed_labels:
            val_norm = km / 120
            angle_deg = -225 + val_norm * 270
            rad = math.radians(angle_deg)
            p1 = (center[0] + math.cos(rad) * (r * 0.85), center[1] + math.sin(rad) * (r * 0.85))
            p2 = (center[0] + math.cos(rad) * r, center[1] + math.sin(rad) * r)
            pygame.draw.line(screen, (255, 255, 255), p1, p2, 2)
            text_pos = (center[0] + math.cos(rad) * (r * 0.65), center[1] + math.sin(rad) * (r * 0.65))
            txt = self.ui_font.render(str(km), True, (255, 255, 255))
            screen.blit(txt, txt.get_rect(center=text_pos))

        current_kmh = abs(self.speed) * 8
        val = min(current_kmh / 120, 1.0)
        angle_rad = math.radians(-225 + val * 270)
        target = (center[0] + math.cos(angle_rad) * (r * 0.8), center[1] + math.sin(angle_rad) * (r * 0.8))
        pygame.draw.line(screen, (255, 0, 0), center, target, 4)
        pygame.draw.circle(screen, (150, 0, 0), center, 8)

def draw_atom_character(ctx, x, y, atom_tex, angle):
    """Draw Atom with the correct texture rotation."""
    rotated_atom = pygame.transform.rotate(atom_tex, -angle)
    rect = rotated_atom.get_rect(center=(int(x), int(y)))
    ctx.blit(rotated_atom, rect)


def draw_handgun(
    screen,
    player_position,
    target_position,
    offset_x,
    offset_y,
    player_angle=None,
    weapon_type="pistol",
    weapon_texture=None,
):
    start = pygame.Vector2(player_position) + pygame.Vector2(offset_x, offset_y)
    if player_angle is not None:
        angle_radians = math.radians(player_angle)
        direction = pygame.Vector2(-math.sin(angle_radians), math.cos(angle_radians))
    else:
        direction = pygame.Vector2(target_position) - pygame.Vector2(player_position)
        if direction.length_squared() == 0:
            return
        direction = direction.normalize()
    weapon_length = 35 if weapon_type in ("shotgun", "rifle") else 25
    weapon_center, muzzle = _weapon_geometry(
        start, direction, weapon_type, weapon_texture
    )
    if weapon_texture is not None:
        rotation = math.degrees(math.atan2(-direction.x, -direction.y))
        texture = pygame.transform.rotate(weapon_texture, rotation)
        screen.blit(
            texture,
            texture.get_rect(center=(round(weapon_center.x), round(weapon_center.y))),
        )
        return
    side = pygame.Vector2(-direction.y, direction.x)
    grip = start + direction * 7
    barrel_base = start + direction * (weapon_length - 5)
    points = (
        grip + side * 3,
        grip - side * 3,
        barrel_base - side * 2,
        barrel_base + side * 2,
    )
    pygame.draw.polygon(screen, (40, 40, 45), points)
    pygame.draw.line(
        screen,
        (20, 20, 24),
        (round(barrel_base.x), round(barrel_base.y)),
        (round(muzzle.x), round(muzzle.y)),
        2,
    )


@lru_cache(maxsize=2)
def _wanted_skull_icon(active: bool, bright=True):
    """Draw a small skull without relying on font glyph coverage."""
    icon = pygame.Surface((20, 22), pygame.SRCALPHA)
    bone = ((255, 190, 90) if bright else (145, 110, 72)) if active else (85, 77, 65)
    dark = (35, 30, 26)
    pygame.draw.ellipse(icon, bone, (2, 1, 16, 15))
    pygame.draw.rect(icon, bone, (5, 11, 10, 8), border_radius=2)
    pygame.draw.ellipse(icon, dark, (4, 7, 5, 5))
    pygame.draw.ellipse(icon, dark, (11, 7, 5, 5))
    pygame.draw.polygon(icon, dark, [(10, 11), (8, 15), (12, 15)])
    pygame.draw.line(icon, dark, (8, 17), (8, 20), 1)
    pygame.draw.line(icon, dark, (12, 17), (12, 20), 1)
    return icon


def draw_player_status(screen, player, ammo, reserve_ammo, wanted_level, labels,
                       fine=0, bribe_cost=0, notice="", alert_scanned=True):
    """Draw ammunition, wanted status and outstanding fines on the upper-left."""
    small_font = _cached_ui_font(None, 24)

    # The minimap now owns the health display, so keep these clear of it.
    ammo_text = labels.get("ammo", "Ammo: {current}/{reserve}").format(
        current=ammo,
        reserve=reserve_ammo,
    )
    ammo_surface = small_font.render(ammo_text, True, (255, 255, 255))
    screen.blit(ammo_surface, (20, 252))

    template = labels.get("wanted", "Wanted: {stars}")
    before, _, after = template.partition("{stars}")
    wanted_surface = small_font.render(before, True, (255, 190, 90))
    screen.blit(wanted_surface, (20, 279))
    x = 20 + wanted_surface.get_width()
    for index in range(7):
        screen.blit(_wanted_skull_icon(index < max(0, min(7, wanted_level)), alert_scanned), (x, 280))
        x += 21
    if after:
        screen.blit(small_font.render(after, True, (255, 190, 90)), (x, 279))

    if fine:
        fine_text = labels.get("fine", "Fine: {amount} ₭").format(amount=fine)
        screen.blit(small_font.render(fine_text, True, (255, 120, 90)), (20, 306))
    if bribe_cost:
        bribe_text = labels.get("bribe_hint", "[B] Bribe police ({cost} ₭)").format(
            cost=bribe_cost
        )
        screen.blit(small_font.render(bribe_text, True, (255, 215, 0)), (20, 333))
    if notice:
        screen.blit(small_font.render(notice, True, (160, 255, 160)), (20, 360))


def _format_gps_distance(distance: float) -> str:
    if distance >= 999.5:
        return f"{distance / 1000:.1f} km"
    return f"{distance:.0f} m"


def _draw_gps_marker(surface, center, radius):
    pygame.draw.circle(surface, (15, 15, 15), center, radius + 3)
    pygame.draw.circle(surface, (255, 255, 255), center, radius + 1)
    pygame.draw.circle(surface, (255, 112, 0), center, radius)
    pygame.draw.circle(surface, (255, 255, 255), center, max(2, radius // 3))


def _draw_hud_arc(surface, center, radius, start_angle, end_angle, color, width):
    """Draw a smooth progress arc using screen-coordinate angles."""
    span = end_angle - start_angle
    steps = max(2, round(abs(span) / 3))
    points = []
    for step in range(steps + 1):
        angle = math.radians(start_angle + span * step / steps)
        points.append((
            round(center[0] + math.cos(angle) * radius),
            round(center[1] + math.sin(angle) * radius),
        ))
    if len(points) >= 2:
        pygame.draw.lines(surface, color, False, points, width)


def _minimap_gps_position(player_position, destination, ratio_x, ratio_y, offset, center, radius):
    player_point = pygame.Vector2(
        player_position[0] * ratio_x + offset[0],
        player_position[1] * ratio_y + offset[1],
    )
    destination_point = pygame.Vector2(
        destination[0] * ratio_x + offset[0],
        destination[1] * ratio_y + offset[1],
    )
    center_point = pygame.Vector2(center)
    relative_destination = destination_point - center_point
    if relative_destination.length_squared() <= radius**2:
        return round(destination_point.x), round(destination_point.y)

    direction = destination_point - player_point
    a = direction.length_squared()
    if a == 0:
        return round(center_point.x), round(center_point.y)
    relative_player = player_point - center_point
    b = relative_player.dot(direction)
    c = relative_player.length_squared() - radius**2
    discriminant = max(0.0, b * b - a * c)
    distance = (-b + math.sqrt(discriminant)) / a
    edge_point = player_point + direction * distance
    return round(edge_point.x), round(edge_point.y)


def draw_gta_minimap(
    screen,
    bg_img,
    target,
    world_w,
    world_h,
    house_pos=_constants.HOUSE_CITY_ENTRY_POS,
    gps: GPS | None = None,
    labels: Mapping[str, str] | None = None,
    *,
    hunger=100.0,
    health=100.0,
    preserve_aspect=False,
    zoom=0.1,
    mission_markers=None,
    patrols=(),
    collision_mask=None,
):
    """Draw a circular radar with separate hunger and health progress arcs."""

    size, margin = MINIMAP_SIZE, MINIMAP_MARGIN
    screen_width, screen_height = screen.get_size()
    x, y = screen_width - size - margin, screen_height - size - margin

    # Create a transparent surface for the minimap.
    mini_surf = pygame.Surface((size, size), pygame.SRCALPHA)

    # Calculate the map scale once. House interiors are wide, so fit them
    # inside the circular radar without distorting the floor plan.
    square_map_size = size / zoom
    if preserve_aspect:
        map_scale = min(
            square_map_size / bg_img.get_width(),
            square_map_size / bg_img.get_height(),
        )
        map_scale_x = bg_img.get_width() * map_scale
        map_scale_y = bg_img.get_height() * map_scale
        map_origin_x = (square_map_size - map_scale_x) / 2
        map_origin_y = (square_map_size - map_scale_y) / 2
    else:
        map_scale_x = square_map_size
        map_scale_y = square_map_size
        map_origin_x = map_origin_y = 0

    # Coordinate conversion ratios.
    ratio_x = map_scale_x / world_w
    ratio_y = map_scale_y / world_h

    # --- Main camera-boundary logic ---
    # Distance from the minimap center to its edge, in map pixels.
    half_size = size // 2

    # Clamp the minimap camera center to avoid showing empty areas.
    # Keep the camera at least half_size pixels from the map edge.
    def radar_axis_offset(position, ratio, origin, extent):
        if extent <= size:
            return half_size - extent / 2
        camera = max(
            half_size,
            min(origin + position * ratio, origin + extent - half_size),
        )
        return half_size - camera + origin

    # Keep small maps fully visible; pan larger maps to follow the player.
    ox = radar_axis_offset(target.pos.x, ratio_x, map_origin_x, map_scale_x)
    oy = radar_axis_offset(target.pos.y, ratio_y, map_origin_y, map_scale_y)

    # Draw the map background.
    temp = _get_minimap_background(
        bg_img, (int(map_scale_x), int(map_scale_y))
    )
    mini_surf.blit(temp, (ox, oy))
    _draw_radar_patrols(mini_surf, patrols, collision_mask, ratio_x, ratio_y, (ox, oy))

    # City radars mark the house; the interior radar does not need that icon.
    if house_pos is not None:
        hx = (house_pos[0] * ratio_x) + ox
        hy = (house_pos[1] * ratio_y) + oy

        house_icon = _get_house_icon()
        if house_icon is not None:
            icon_mini = pygame.transform.scale(house_icon, (20, 20))
            mini_surf.blit(icon_mini, (int(hx) - 10, int(hy) - 10))
        else:
            pygame.draw.circle(mini_surf, (0, 0, 255), (int(hx), int(hy)), 5)

    # Player marker; it moves away from the center near map boundaries.
    px = (target.pos.x * ratio_x) + ox
    py = (target.pos.y * ratio_y) + oy

    # Draw the player marker on the minimap surface.
    pygame.draw.circle(mini_surf, (255, 0, 0), (int(px), int(py)), 6)
    pygame.draw.circle(mini_surf, (255, 255, 255), (int(px), int(py)), 6, 2)

    distance: float | None = None
    destination: tuple[float, float] | None = None
    if gps is not None:
        distance = gps.distance_to((target.pos.x, target.pos.y))
        destination = gps.destination
    # Keep distant destinations visible at the radar edge, pointing outward.
    if destination is not None:
        marker_pos = _minimap_gps_position(
            (target.pos.x, target.pos.y),
            destination,
            ratio_x,
            ratio_y,
            (ox, oy),
            (half_size, half_size),
            half_size - 14,
        )
        _draw_gps_marker(mini_surf, marker_pos, 9)

    # Clip the complete map and its markers to a circular radar window.
    radar_mask = pygame.Surface((size, size), pygame.SRCALPHA)
    pygame.draw.circle(radar_mask, (255, 255, 255, 255), (half_size, half_size), half_size)
    mini_surf.blit(radar_mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
    # subtle inner vignette on map for depth
    vignette = pygame.Surface((size, size), pygame.SRCALPHA)
    pygame.draw.circle(vignette, (0, 0, 0, 55), (half_size, half_size), half_size)
    pygame.draw.circle(vignette, (0, 0, 0, 0), (half_size, half_size), half_size - 26)
    mini_surf.blit(vignette, (0, 0))

    text_labels = labels or {}
    hunger_value = max(0, min(100, round(float(hunger))))
    center_on_screen = (x + half_size, y + half_size)
    health_ratio = max(0.0, min(1.0, float(health) / 100.0))
    hunger_ratio = hunger_value / 100.0

    # Plain radar frame + glowing status arcs (glass treatment stays on the arcs)
    outer_r = half_size + 12
    frame_surf = pygame.Surface((outer_r * 2 + 4, outer_r * 2 + 4), pygame.SRCALPHA)
    fc = (outer_r + 2, outer_r + 2)
    # soft drop shadow and solid dark ring
    pygame.draw.circle(frame_surf, (0, 0, 0, 80), (fc[0] + 3, fc[1] + 5), outer_r)
    pygame.draw.circle(frame_surf, (16, 20, 28, 240), fc, outer_r)
    pygame.draw.circle(frame_surf, (34, 42, 54, 230), fc, outer_r - 4)
    screen.blit(frame_surf, (center_on_screen[0] - fc[0], center_on_screen[1] - fc[1]))

    health_start, health_end = -88, 148
    hunger_start, hunger_end = 152, 268
    ring_radius, ring_width = half_size + 9, 7
    track_base = (30, 36, 46)
    # arc tracks with depth
    _draw_hud_arc(screen, center_on_screen, ring_radius, health_start, health_end, track_base, ring_width)
    _draw_hud_arc(screen, center_on_screen, ring_radius, health_start, health_end, (70, 82, 100), 1)
    _draw_hud_arc(screen, center_on_screen, ring_radius, hunger_start, hunger_end, track_base, ring_width)
    _draw_hud_arc(screen, center_on_screen, ring_radius, hunger_start, hunger_end, (70, 82, 100), 1)

    def draw_pretty_arc(start, end, ratio, color_main, glow_main):
        if ratio <= 0:
            return
        span = end - start
        a1 = start
        a2 = start + span * ratio
        # glow pass on alpha surface
        gs = outer_r * 2 + 20
        glow_surf = pygame.Surface((gs, gs), pygame.SRCALPHA)
        gc = (gs // 2, gs // 2)
        _draw_hud_arc(glow_surf, gc, ring_radius, a1, a2, (*glow_main, 80), ring_width + 8)
        _draw_hud_arc(glow_surf, gc, ring_radius, a1, a2, (*glow_main, 40), ring_width + 4)
        screen.blit(glow_surf, (center_on_screen[0] - gc[0], center_on_screen[1] - gc[1]))
        _draw_hud_arc(screen, center_on_screen, ring_radius, a1, a2, color_main, ring_width)
        highlight = (min(255, color_main[0] + 70), min(255, color_main[1] + 70), min(255, color_main[2] + 70))
        _draw_hud_arc(screen, center_on_screen, ring_radius - 2, a1, a2, highlight, 2)
        # rounded end cap
        ang = math.radians(a2)
        cap = (round(center_on_screen[0] + math.cos(ang) * ring_radius), round(center_on_screen[1] + math.sin(ang) * ring_radius))
        pygame.draw.circle(screen, (*glow_main, 255), cap, max(4, ring_width // 2 + 1))
        pygame.draw.circle(screen, color_main, cap, max(3, ring_width // 2))
        pygame.draw.circle(screen, highlight, cap, 2)

    if health_ratio > 0.5:
        h_main, h_glow = (80, 235, 155), (80, 235, 155)
    elif health_ratio > 0.2:
        h_main, h_glow = (255, 196, 78), (255, 196, 78)
    else:
        h_main, h_glow = (255, 92, 82), (255, 92, 82)
    draw_pretty_arc(health_start, health_end, health_ratio, h_main, h_glow)

    if hunger_value > 20:
        hu_main, hu_glow = (255, 176, 64), (255, 176, 64)
    else:
        hu_main, hu_glow = (255, 92, 82), (255, 92, 82)
    draw_pretty_arc(hunger_start, hunger_end, hunger_ratio, hu_main, hu_glow)

    # Plain radar surface: no frosted-glass blur/tint (glass stays on the HUD arcs).
    pygame.draw.circle(mini_surf, (255, 60, 60), (int(px), int(py)), 6)
    pygame.draw.circle(mini_surf, (255, 255, 255), (int(px), int(py)), 6, 2)
    if destination is not None:
        _draw_gps_marker(mini_surf, marker_pos, 9)

    # Put the full circular radar above its backing rim and progress arcs.
    screen.blit(mini_surf, (x, y))

    # Optional story/mission markers (overlay hook; no-op without content).
    if mission_markers:
        try:
            import ui_story as _ui_story

            radar_rect = pygame.Rect(x, y, size, size)
            destination_pos = gps.destination if gps is not None else None
            _ui_story.draw_mission_markers_minimap(
                screen,
                mission_markers,
                player_world_pos=(target.pos.x, target.pos.y),
                destination_world_pos=destination_pos,
                world_w=world_w,
                world_h=world_h,
                bg_img=bg_img,
                radar_rect=radar_rect,
                zoom=zoom,
                preserve_aspect=preserve_aspect,
            )
        except Exception:
            _log.debug("story minimap markers render failed", exc_info=True)

    # Plain, readable radar outline (the glass treatment stays on the status arcs).
    pygame.draw.circle(screen, (200, 210, 225), center_on_screen, half_size, 2)

    if distance is not None:
        text = text_labels.get("gps_distance", "Distance: {distance}").format(
            distance=_format_gps_distance(distance)
        )
        distance_font = _cached_ui_font(None, 22)
        rendered_distance = distance_font.render(text, True, (255, 215, 0))
        screen.blit(rendered_distance, (x, y - rendered_distance.get_height() - 8))

def tutorial_menu(screen, font, settings, trans_dict, languages, fade_in=False):
    """Launch guided tutorial on the real open-world map with all mechanics."""
    return run_open_world(screen, settings, continue_game=False, tutorial_mode=True)


def stats_dialog(screen, font, small_font, t, stats=None, controls=None, fade_in=False):
    stats = stats or {}
    clock = pygame.time.Clock()
    last_hovered = False
    width, height = screen.get_size()
    back_rect = pygame.Rect(width // 2 - 120, height - 150, 240, 56)
    needs_fade_in = fade_in

    while True:
        width, height = screen.get_size()
        screen.blit(_engine_ui.get_menu_backdrop((width, height)), (0, 0))
        title = load_display_font(38).render(t.get("stats_title", "Stats"), True, (255, 255, 255))
        screen.blit(title, title.get_rect(center=(width // 2, 74)))
        pygame.draw.rect(screen, _engine_ui.MENU_ACCENT, (width // 2 - 48, 102, 96, 4), border_radius=2)

        card_w = min(760, width - 80)
        card_top = 124
        card_h = max(180, height - 290)
        card_rect = pygame.Rect((width - card_w) // 2, card_top, card_w, card_h)
        _engine_ui.draw_glass_panel(
            screen,
            card_rect,
            alpha=185,
            radius=14,
            border_color=(120, 140, 170, 96),
            inner_border_color=(255, 255, 255, 22),
            accent=_engine_ui.MENU_ACCENT,
            accent_width=3,
        )

        lines = [
            t.get("stats_money", "Money: {money}").format(money=stats.get("money", 0)),
            t.get("stats_time", "Time: {time}").format(time=stats.get("time", "00:00")),
            t.get("stats_treasures", "Treasures: {treasures}").format(
                treasures=stats.get("treasures", 0)
            ),
            t.get("stats_earned", "Total earned: {amount} ₭").format(
                amount=stats.get("earned", 0)
            ),
            t.get("stats_spent", "Total spent: {amount} ₭").format(
                amount=stats.get("spent", 0)
            ),
            t.get("stats_max_speed", "Top speed: {value} km/h").format(
                value=round(stats.get("max_speed_kmh", 0))
            ),
            t.get("stats_longest_drift", "Longest drift: {value} m").format(
                value=round(stats.get("longest_drift_m", 0))
            ),
            t.get("stats_no_crash", "Longest drive without a crash: {value} m").format(
                value=round(stats.get("distance_without_crash_m", 0))
            ),
            t.get("stats_honor", "Honor: {value}").format(
                value=round(stats.get("honor", 0))
            ),
            t.get("stats_respect", "Respect: {value}").format(
                value=round(stats.get("respect", 0))
            ),
        ]
        line_step = min(44, max(28, (card_h - 32) // len(lines)))
        first_line_y = card_rect.y + 20 + max(0, (card_h - 40 - line_step * len(lines)) // 2)
        for index, line in enumerate(lines):
            rendered = small_font.render(line, True, (232, 238, 246))
            scale = min(
                1.0,
                (card_w - 64) / rendered.get_width(),
                (line_step - 4) / rendered.get_height(),
            )
            if scale < 1:
                rendered = pygame.transform.smoothscale(
                    rendered,
                    (
                        max(1, int(rendered.get_width() * scale)),
                        max(1, int(rendered.get_height() * scale)),
                    ),
                )
            screen.blit(
                rendered,
                rendered.get_rect(midleft=(card_rect.x + 28, first_line_y + index * line_step + line_step // 2)),
            )

        mouse_pos = pygame.mouse.get_pos()
        hovered = back_rect.collidepoint(mouse_pos)
        if hovered and not last_hovered:
            play_menu_sound("hover")
        last_hovered = hovered
        back_text = small_font.render(
            t.get("back", "Back"), True, (255, 206, 128) if hovered else (238, 242, 248)
        )
        _engine_ui.draw_gta_menu_button(
            screen, back_rect, back_text, active=hovered, radius=10, left_pad=28
        )
        if needs_fade_in:
            fade_menu_in(screen)
            needs_fade_in = False
        else:
            pygame.display.flip()

        for event in pygame.event.get():
            if controls is not None:
                controls.process_event(event)
            if event.type == pygame.QUIT:
                return "EXIT"
            if event.type == pygame.KEYDOWN and event.key in (pygame.K_ESCAPE, pygame.K_RETURN):
                play_menu_sound("click")
                fade_menu_out(screen)
                return "BACK"
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and back_rect.collidepoint(event.pos):
                play_menu_sound("click")
                fade_menu_out(screen)
                return "BACK"
        clock.tick(FPS)


def selection_menu(screen, title, options, font, small_font, back_label, settings):
    """Show a keyboard- and mouse-navigable list; return an option index or status."""
    pygame.mouse.set_visible(True)
    clock = pygame.time.Clock()
    selected_index = 0
    last_hovered = None
    menu_options = [*options, back_label]

    while True:
        width, height = screen.get_size()
        screen.blit(_engine_ui.get_menu_backdrop((width, height)), (0, 0))
        title_surface = load_display_font(40).render(title, True, (255, 255, 255))
        title_y = max(60, height // 5)
        screen.blit(title_surface, title_surface.get_rect(center=(width // 2, title_y)))
        pygame.draw.rect(
            screen,
            _engine_ui.MENU_ACCENT,
            (width // 2 - 48, title_y + title_surface.get_height() // 2 + 8, 96, 4),
            border_radius=2,
        )

        row_height = min(68, max(52, (height - 200) // len(menu_options)))
        first_y = max(height // 2 - row_height * len(menu_options) // 2 + 12, height // 3)
        button_width = min(560, width - 80)
        rects = [
            pygame.Rect(
                (width - button_width) // 2,
                first_y + index * row_height,
                button_width,
                row_height - 10,
            )
            for index in range(len(menu_options))
        ]

        mouse_position = pygame.mouse.get_pos()
        hovered_index = next(
            (index for index, rect in enumerate(rects) if rect.collidepoint(mouse_position)),
            None,
        )
        if hovered_index != last_hovered:
            if hovered_index is not None:
                play_menu_sound("hover")
            last_hovered = hovered_index

        for index, (label, rect) in enumerate(zip(menu_options, rects)):
            if hovered_index == index:
                selected_index = index
            active = selected_index == index
            label_color = (255, 206, 128) if active else (238, 242, 248)
            label_surface = _engine_ui.render_fitted(small_font, label, label_color, rect.width - 48)
            _engine_ui.draw_gta_menu_button(
                screen, rect, label_surface, active=active, radius=10, left_pad=24
            )

        pygame.display.flip()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return "EXIT", screen
            if event.type == pygame.VIDEORESIZE:
                screen = apply_window_resize(event.size, settings)
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    play_menu_sound("click")
                    return "BACK", screen
                if event.key in (pygame.K_UP, pygame.K_w):
                    selected_index = (selected_index - 1) % len(menu_options)
                    play_menu_sound("hover")
                elif event.key in (pygame.K_DOWN, pygame.K_s):
                    selected_index = (selected_index + 1) % len(menu_options)
                    play_menu_sound("hover")
                elif event.key in (pygame.K_RETURN, pygame.K_SPACE):
                    play_menu_sound("click")
                    if selected_index == len(options):
                        return "BACK", screen
                    return selected_index, screen
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for index, rect in enumerate(rects):
                    if rect.collidepoint(event.pos):
                        play_menu_sound("click")
                        if index == len(options):
                            return "BACK", screen
                        return index, screen

        clock.tick(FPS)


def _save_menu_layout(screen_size):
    """Fit the save panel and its five rows to the display."""
    width, height = screen_size
    panel = pygame.Rect(0, 0, min(760, width - 24), min(430, height - 24))
    panel.center = (width // 2, height // 2)
    row_height = min(52, max(24, (panel.height - 140) // 5))
    rows = [
        pygame.Rect(panel.x + 16, panel.y + 64 + i * row_height,
                    panel.width - 32, row_height - 2)
        for i in range(5)
    ]
    return panel, rows


def _fit_save_text(font, value, width):
    value = str(value)
    if font.size(value)[0] <= width:
        return value
    while value and font.size(value + "…")[0] > width:
        value = value[:-1]
    return value + "…" if value else ""


def save_slot_menu(screen, font, small_font, settings=None, trans_dict=None,
                   languages=None, game_state=None, controls=None, fade_in=False,
                   *, load_mode=False):
    """Select a manual save or load an existing save. Autosave is read-only."""
    import save_system
    from mission_i18n import localize_mission_title

    pygame.mouse.set_visible(True)
    selected = 0 if load_mode else 1
    confirmation = None
    clock = pygame.time.Clock()
    background = screen.copy()
    title_font = _cached_ui_font(None, 30, bold=True)
    body_font = _cached_ui_font(None, 21, weight="semibold")
    detail_font = _cached_ui_font(None, 16)
    language_index = (settings or {}).get("lang_idx", 0)
    if not isinstance(language_index, int) or not 0 <= language_index < len(SUPPORTED_LANGUAGES):
        language_index = 0
    labels = _engine_ui.save_menu_labels(SUPPORTED_LANGUAGES[language_index])
    while True:
        slots = save_system.list_slots()
        panel, rows = _save_menu_layout(screen.get_size())
        for event in pygame.event.get():
            if controls is not None:
                controls.process_event(event)
            if event.type == pygame.QUIT:
                return "EXIT"
            if event.type == pygame.KEYDOWN:
                if confirmation:
                    if event.key == pygame.K_ESCAPE:
                        confirmation = None
                    elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        action, slot = confirmation
                        if action == "delete":
                            save_system.delete_manual(slot)
                            slots = save_system.list_slots()
                            confirmation = None
                        elif action == "delete_autosave":
                            save_system.delete_autosave()
                            slots = save_system.list_slots()
                            confirmation = None
                        else:
                            return slot
                    continue
                if event.key == pygame.K_ESCAPE:
                    return "BACK"
                if event.key in (pygame.K_UP, pygame.K_DOWN):
                    selected = (selected + (1 if event.key == pygame.K_DOWN else -1)) % 5
                if event.key in (pygame.K_DELETE, pygame.K_x):
                    slot = slots[selected]
                    if not slot["empty"]:
                        if slot["slot"] == save_system.AUTOSAVE:
                            confirmation = ("delete_autosave", slot["slot"])
                        elif not load_mode:
                            confirmation = ("delete", slot["slot"])
                if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    slot = slots[selected]
                    if load_mode:
                        if not slot["empty"]:
                            return slot["slot"]
                    elif selected > 0:
                        if slot["empty"]:
                            return selected
                        confirmation = ("overwrite", selected)
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and not confirmation:
                for i, row in enumerate(rows):
                    if row.collidepoint(event.pos):
                        selected = i
                        slot = slots[i]
                        if load_mode and not slot["empty"]:
                            return slot["slot"]
                        if not load_mode and i > 0:
                            if slot["empty"]:
                                return i
                            confirmation = ("overwrite", i)
                        break

        screen.blit(background, (0, 0))
        shade = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
        shade.fill((4, 6, 10, 190))
        screen.blit(shade, (0, 0))

        # Neon-dark ATOF panel.
        glow = panel.inflate(10, 10)
        glow_surf = pygame.Surface(glow.size, pygame.SRCALPHA)
        pygame.draw.rect(glow_surf, (212, 91, 18, 28), glow_surf.get_rect(), border_radius=14)
        screen.blit(glow_surf, glow.topleft)
        pygame.draw.rect(screen, (10, 12, 18), panel, border_radius=10)
        pygame.draw.rect(screen, (212, 91, 18), panel, 2, border_radius=10)
        pygame.draw.rect(screen, (55, 30, 18), panel.inflate(-8, -8), 1, border_radius=8)
        # top accent line
        pygame.draw.line(screen, (255, 140, 70), (panel.x + 18, panel.y + 48), (panel.right - 18, panel.y + 48), 1)
        heading = _engine_ui.render_fitted(title_font, labels["load_title" if load_mode else "save_title"].upper(),
                                            (245, 242, 238), panel.width - 180)
        screen.blit(heading, (panel.x + 20, panel.y + 12))
        accent = detail_font.render("ATOF", True, (255, 150, 90))
        screen.blit(accent, (panel.right - accent.get_width() - 20, panel.y + 24))

        for i, (row, slot) in enumerate(zip(rows, slots)):
            selected_row = i == selected
            base = (34, 24, 20) if selected_row else (18, 20, 28)
            pygame.draw.rect(screen, base, row, border_radius=6)
            pygame.draw.rect(screen, (90, 45, 24) if selected_row else (42, 48, 62), row, 1, border_radius=6)
            if selected_row:
                pygame.draw.rect(screen, (212, 91, 18), (row.x, row.y + 4, 4, row.height - 8), border_radius=2)
                pygame.draw.rect(screen, (255, 140, 70), (row.x + 1, row.y + 6, 2, row.height - 12), border_radius=2)
            label = (labels["auto"] if i == 0 else f'{labels["slot"]} {i}').upper()
            label_color = (255, 186, 140) if (selected_row and i == 0) else ((245, 242, 238) if selected_row else (210, 216, 226))
            label_surf = _engine_ui.render_fitted(detail_font, label, label_color,
                                                   min(172, row.width // 3) - (28 if i == 0 else 14))
            if i == 0:
                lock = pygame.Rect(row.x + 10, row.centery - 2, 10, 9)
                pygame.draw.arc(screen, (255, 150, 90), (lock.x + 2, lock.y - 7, 6, 10), 0, math.pi, 2)
                pygame.draw.rect(screen, (255, 150, 90), lock, 1, border_radius=2)
            screen.blit(label_surf, (row.x + (28 if i == 0 else 14), row.centery - label_surf.get_height() // 2))
            center_x = row.x + min(200, row.width // 3)
            right_width = min(170, row.width // 3)
            if slot["empty"]:
                detail = _engine_ui.render_fitted(detail_font, labels["empty"], (120, 128, 142),
                                                   max(40, row.width - right_width - (center_x - row.x) - 16))
                detail_x = center_x + max(0, (row.right - right_width - center_x - detail.get_width()) // 2)
                screen.blit(detail, (detail_x, row.centery - detail.get_height() // 2))
            else:
                avail_w = max(40, row.right - right_width - center_x - 16)
                mission_title = localize_mission_title(slot["mission"], SUPPORTED_LANGUAGES[language_index])
                mission = _fit_save_text(body_font, mission_title or labels["free"], avail_w)
                detail = body_font.render(mission, True, (242, 244, 248))
                detail_x = center_x + max(0, (avail_w - detail.get_width()) // 2)
                screen.blit(detail, (detail_x, row.centery - detail.get_height() // 2))
                cash = detail_font.render(f"${slot['money']}", True, (120, 255, 170))
                stamp = str(slot["saved_at"]).replace("T", " ")
                try:
                    from datetime import datetime as _dt
                    stamp = _dt.fromisoformat(stamp).strftime("%d.%m.%Y %H:%M")
                except ValueError:
                    pass
                date = detail_font.render(stamp, True, (170, 182, 198))
                screen.blit(cash, (row.right - 14 - cash.get_width(), row.y + 5))
                screen.blit(date, (row.right - 14 - date.get_width(), row.y + 6 + cash.get_height()))

        footer = pygame.Rect(panel.x + 16, panel.bottom - 42, panel.width - 32, 30)
        pygame.draw.rect(screen, (16, 18, 24), footer, border_radius=6)
        pygame.draw.rect(screen, (60, 34, 22), footer, 1, border_radius=6)
        auto_hint = f'  [X] {labels["clear_auto"]}' if (slots and not slots[0]["empty"]) else ""
        if load_mode:
            legend = f'[↑/↓] {labels["choose"]}  [Enter] {labels["load"]}{auto_hint}  [Esc] {labels["back"]}'
        else:
            legend = f'[↑/↓] {labels["choose"]}  [Enter] {labels["save"]}  [X/Del] {labels["delete"]}{auto_hint}  [Esc] {labels["back"]}'
        legend = _fit_save_text(detail_font, legend, footer.width - 16)
        hint = detail_font.render(legend, True, (210, 190, 175))
        screen.blit(hint, (footer.x + 8, footer.centery - hint.get_height() // 2))
        if confirmation:
            dim = pygame.Surface(panel.size, pygame.SRCALPHA)
            dim.fill((0, 0, 0, 130))
            screen.blit(dim, panel.topleft)
            action, slot = confirmation
            if action == "delete_autosave":
                message = labels["confirm_auto"]
            elif action == "delete":
                message = labels["confirm_delete"].format(slot=slot)
            else:
                message = labels["confirm_overwrite"].format(slot=slot)
            dialog = pygame.Rect(0, 0, min(panel.width - 28, 500), 100)
            dialog.center = panel.center
            pygame.draw.rect(screen, (14, 16, 22), dialog, border_radius=8)
            pygame.draw.rect(screen, (212, 91, 18), dialog, 2, border_radius=8)
            pygame.draw.rect(screen, (70, 35, 18), dialog.inflate(-6, -6), 1, border_radius=6)
            for value, y, color in (
                (message, dialog.y + 18, (242, 244, 248)),
                (f'[Enter] {labels["yes"]}    [Esc] {labels["no"]}', dialog.y + 56, (255, 176, 120)),
            ):
                surface = _engine_ui.render_fitted(body_font, value, color, dialog.width - 20)
                screen.blit(surface, surface.get_rect(midtop=(dialog.centerx, y)))
        pygame.display.flip()
        clock.tick(FPS)


def pause_menu(screen, font, small_font, settings, trans_dict, languages, controls=None, stats=None, on_change=None, game_state=None):
    pygame.mouse.set_visible(True)
    sel = 0
    clock = pygame.time.Clock()
    last_hovered = None
    needs_fade_in = False
    backdrop = _engine_ui.capture_blurred_backdrop(screen)
    backdrop_size = screen.get_size()
    header_font = load_display_font(46)
    try:
        hint_font = pygame.font.Font(str(_resolve_font_path("regular")), 20)
    except Exception:
        hint_font = small_font

    def activate_option(index, translations):
        nonlocal needs_fade_in
        if index == 0:
            return "CONTINUE"
        if index == 1:
            fade_menu_out(screen)
            stats_result = stats_dialog(screen, font, small_font, translations, stats, controls, fade_in=True)
            if stats_result == "EXIT":
                return "EXIT"
            needs_fade_in = True
            return None
        if index == 2:
            fade_menu_out(screen)
            settings_result = settings_sub_menu(screen, font, settings, trans_dict, languages, controls, on_change, fade_in=True)
            if settings_result in ("EXIT", "VIDEO_CHANGED"):
                return settings_result
            needs_fade_in = True
            return None
        elif index == 3 and confirm_dialog(screen, font, small_font, translations, controls):
            return "MENU"
        return None

    while True:
        t = trans_dict[languages[settings['lang_idx']]]
        options = [t["resume"], t["stats"], t["settings"], t["menu"]]
        width, height = screen.get_size()
        if (width, height) != backdrop_size:
            backdrop = _engine_ui.get_menu_backdrop((width, height))
            backdrop_size = (width, height)

        screen.blit(backdrop, (0, 0))
        _engine_ui.draw_menu_glow_orbs(screen, pygame.time.get_ticks() / 1000.0)

        # Header
        hx, hy = 56, max(54, height // 8)
        header_shadow = header_font.render("ATOF", True, (8, 8, 12))
        header_surf = header_font.render("ATOF", True, (242, 120, 32))
        screen.blit(header_shadow, (hx + 2, hy + 3))
        screen.blit(header_surf, (hx, hy))
        pygame.draw.rect(screen, _engine_ui.MENU_ACCENT, (hx, hy + header_surf.get_height() + 4, 88, 4), border_radius=2)

        btn_w = max(280, min(460, width - 112))
        btn_h = min(64, max(48, (height - 260) // len(options)))
        btn_step = btn_h + 14
        first_y = hy + header_surf.get_height() + 44
        m_pos = pygame.mouse.get_pos()
        rects = [
            pygame.Rect(hx, first_y + i * btn_step, btn_w, btn_h)
            for i in range(len(options))
        ]

        for event in pygame.event.get():
            if controls is not None:
                controls.process_event(event)
            if event.type == pygame.QUIT: return "EXIT"
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    play_menu_sound("click")
                    return "CONTINUE"
                if event.key == pygame.K_UP:
                    sel = (sel - 1) % len(options)
                    play_menu_sound("hover")
                if event.key == pygame.K_DOWN:
                    sel = (sel + 1) % len(options)
                    play_menu_sound("hover")
                if event.key == pygame.K_RETURN:
                    play_menu_sound("click")
                    result = activate_option(sel, t)
                    if result is not None:
                        return result

            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for i, r in enumerate(rects):
                    if r.collidepoint(event.pos):
                        play_menu_sound("click")
                        result = activate_option(i, t)
                        if result is not None:
                            return result

        for i, opt in enumerate(options):
            if rects[i].collidepoint(m_pos):
                if last_hovered != i:
                    play_menu_sound("hover")
                last_hovered = i
                sel = i
            active = i == sel
            color = (255, 206, 128) if active else (238, 242, 248)
            label_surf = _engine_ui.render_fitted(font, opt, color, btn_w - 48)
            _engine_ui.draw_gta_menu_button(
                screen, rects[i], label_surf, active=active, radius=10, left_pad=26
            )
        if not any(rect.collidepoint(m_pos) for rect in rects):
            last_hovered = None

        # Optional sleek GTA-style session stats card on the right
        if isinstance(stats, dict) and width >= 920:
            card_w = min(330, width - (hx + btn_w + 80))
            if card_w >= 210:
                card_rect = pygame.Rect(width - card_w - 56, first_y, card_w, 214)
                _engine_ui.draw_glass_panel(
                    screen,
                    card_rect,
                    alpha=178,
                    radius=12,
                    border_color=(120, 140, 170, 90),
                    inner_border_color=(255, 255, 255, 20),
                    accent=_engine_ui.MENU_ACCENT,
                    accent_width=3,
                )
                sy = card_rect.y + 20
                st_title = small_font.render(t.get("stats", "Stats"), True, (255, 206, 128))
                screen.blit(st_title, (card_rect.x + 22, sy))
                sy += st_title.get_height() + 14
                for label_text in (
                    t.get("stats_money", "{money} ₭").format(money=stats.get("money", 0)),
                    t.get("stats_honor", "Honor: {value}").format(value=int(stats.get("honor", 0))),
                    t.get("stats_respect", "Respect: {value}").format(value=int(stats.get("respect", 0))),
                ):
                    ls = _engine_ui.render_fitted(hint_font, label_text, (226, 232, 240), card_rect.width - 42)
                    screen.blit(ls, (card_rect.x + 22, sy))
                    sy += ls.get_height() + 14

        # Subtle bottom hint line
        hint_surf = hint_font.render("↑ / ↓   ·   Enter   ·   Esc", True, (165, 178, 198))
        screen.blit(hint_surf, (hx, height - 38))

        if needs_fade_in:
            fade_menu_in(screen)
            needs_fade_in = False
        else:
            pygame.display.flip()
        clock.tick(FPS)


# noinspection DuplicatedCode
def _audio_settings_menu(screen, font, settings, trans_dict, languages, controls=None, on_change=None, fade_in=False):
    needs_fade_in = fade_in
    volume_keys = ("music_volume", "npc_volume", "crash_volume", "button_volume", "footsteps_volume")
    title_keys = ("music_vol", "npc_vol", "crash_vol", "button_vol", "footsteps_vol")
    selected_index = 0
    last_hovered = None
    mouse_control_active = False
    clock = pygame.time.Clock()

    def adjust_volume(index, direction):
        key = volume_keys[index]
        settings[key] = max(0, min(100, settings[key] + direction * 5))
        configure_audio(settings)
        if on_change is not None:
            on_change(settings)
        play_menu_sound("click")

    while True:
        language = languages[settings["lang_idx"]]
        text = trans_dict.get(language, {})
        screen_width, screen_height = screen.get_size()
        row_step = min(82, max(54, (screen_height - 210) // len(volume_keys)))
        row_height = min(64, row_step - 6)
        first_y = (screen_height - (row_step * (len(volume_keys) - 1) + row_height)) // 2
        row_rects = [
            pygame.Rect(40, first_y + index * row_step, screen_width - 80, row_height)
            for index in range(len(volume_keys))
        ]
        decrease_rects = [
            pygame.Rect(rect.x + 10, rect.y + (row_height - 54) // 2, 60, 54)
            for rect in row_rects
        ]
        increase_rects = [
            pygame.Rect(rect.x + 80, rect.y + (row_height - 54) // 2, 60, 54)
            for rect in row_rects
        ]
        back_rect = pygame.Rect(screen_width // 2 - 110, screen_height - 105, 220, 50)
        mouse_pos = pygame.mouse.get_pos()

        for event in pygame.event.get():
            if controls is not None:
                controls.process_event(event)
            if event.type == pygame.MOUSEMOTION:
                mouse_control_active = True
            elif event.type == pygame.KEYDOWN:
                mouse_control_active = False
            elif event.type == pygame.MOUSEBUTTONDOWN:
                mouse_control_active = True
            if event.type == pygame.QUIT:
                return "EXIT"
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    play_menu_sound("click")
                    fade_menu_out(screen)
                    return "BACK"
                if event.key == pygame.K_UP:
                    selected_index = (selected_index - 1) % len(volume_keys)
                    play_menu_sound("hover")
                elif event.key == pygame.K_DOWN:
                    selected_index = (selected_index + 1) % len(volume_keys)
                    play_menu_sound("hover")
                elif event.key == pygame.K_LEFT:
                    adjust_volume(selected_index, -1)
                elif event.key in (pygame.K_RIGHT, pygame.K_RETURN):
                    adjust_volume(selected_index, 1)
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if back_rect.collidepoint(event.pos):
                    play_menu_sound("click")
                    fade_menu_out(screen)
                    return "BACK"
                for index, rect in enumerate(row_rects):
                    if decrease_rects[index].collidepoint(event.pos):
                        selected_index = index
                        adjust_volume(index, -1)
                        break
                    if increase_rects[index].collidepoint(event.pos):
                        selected_index = index
                        adjust_volume(index, 1)
                        break
                    if rect.collidepoint(event.pos):
                        selected_index = index
                        break

        screen.blit(_engine_ui.get_menu_backdrop((screen_width, screen_height)), (0, 0))
        page_title = load_display_font(34).render(text.get("volume", "Volume"), True, (255, 255, 255))
        screen.blit(page_title, page_title.get_rect(center=(screen_width // 2, 36)))
        pygame.draw.rect(screen, _engine_ui.MENU_ACCENT, (screen_width // 2 - 44, 62, 88, 3), border_radius=2)

        for index, rect in enumerate(row_rects):
            hovered = mouse_control_active and rect.collidepoint(mouse_pos)
            if hovered and last_hovered != index:
                play_menu_sound("hover")
            if hovered:
                selected_index = index
                last_hovered = index
            active = index == selected_index
            card = pygame.Surface((max(1, rect.width), max(1, rect.height)), pygame.SRCALPHA)
            card.fill((36, 28, 24, 224) if active else (16, 20, 30, 175))
            screen.blit(card, rect.topleft)
            pygame.draw.rect(
                screen,
                (*_engine_ui.MENU_ACCENT_BRIGHT, 165) if active else (115, 132, 160, 76),
                rect,
                1,
                border_radius=10,
            )
            if active:
                pygame.draw.rect(
                    screen,
                    _engine_ui.MENU_ACCENT_BRIGHT,
                    (rect.x, rect.y + 6, 5, max(8, rect.height - 12)),
                    border_radius=3,
                )

            label = text.get(title_keys[index], "Volume")
            rendered_label = font.render(label, True, (255, 206, 128) if active else (238, 242, 248))
            screen.blit(
                rendered_label,
                (rect.x + 300, rect.y + (row_height - rendered_label.get_height()) // 2),
            )

            value = font.render(f"{settings[volume_keys[index]]}%", True, (255, 255, 255))
            screen.blit(value, value.get_rect(center=(rect.x + 220, rect.centery)))

            for button_rect, symbol in (
                (decrease_rects[index], "−"),
                (increase_rects[index], "+"),
            ):
                button_hovered = button_rect.collidepoint(mouse_pos)
                button_color = _engine_ui.MENU_ACCENT if button_hovered else (36, 42, 58)
                pygame.draw.rect(screen, button_color, button_rect, border_radius=8)
                pygame.draw.rect(
                    screen,
                    _engine_ui.MENU_ACCENT_BRIGHT if button_hovered else (115, 132, 160),
                    button_rect,
                    1,
                    border_radius=8,
                )
                rendered_symbol = font.render(symbol, True, (255, 255, 255))
                screen.blit(rendered_symbol, rendered_symbol.get_rect(center=button_rect.center))

        if not any(rect.collidepoint(mouse_pos) for rect in row_rects):
            last_hovered = None
        back_hovered = back_rect.collidepoint(mouse_pos)
        rendered_back = font.render(
            text.get("back", "Back"), True, (255, 206, 128) if back_hovered else (238, 242, 248)
        )
        _engine_ui.draw_gta_menu_button(
            screen, back_rect, rendered_back, active=back_hovered, radius=10, left_pad=28
        )
        if needs_fade_in:
            fade_menu_in(screen)
            needs_fade_in = False
        else:
            pygame.display.flip()
        clock.tick(FPS)


# noinspection DuplicatedCode
def _video_settings_menu(screen, font, settings, trans_dict, languages, controls=None, on_change=None, fade_in=False):
    needs_fade_in = fade_in
    fps_values = (0, 30, 60, 75, 90, 120, 144, 165, 240)
    resolutions = _available_resolutions(settings)
    selected_index = 1
    changed = False
    mouse_control_active = False
    last_hovered = None
    clock = pygame.time.Clock()

    def adjust(direction):
        nonlocal changed
        if selected_index == 1:
            current = (settings["video_width"], settings["video_height"])
            try:
                current_index = resolutions.index(current)
            except ValueError:
                current_index = 0
            settings["video_width"], settings["video_height"] = resolutions[
                (current_index + direction) % len(resolutions)
            ]
        elif selected_index == 2:
            current_index = fps_values.index(settings.get("fps_limit", 60))
            settings["fps_limit"] = fps_values[(current_index + direction) % len(fps_values)]
        else:
            return
        changed = True
        if on_change is not None:
            on_change(settings)
        play_menu_sound("click")

    while True:
        language = languages[settings["lang_idx"]]
        text = trans_dict.get(language, {})
        screen_width, screen_height = screen.get_size()
        row_step = min(112, max(78, (screen_height - 180) // 4))
        row_height = min(64, row_step - 8)
        first_y = max(62, (screen_height - (row_step * 3 + row_height)) // 2)
        row_rects = [
            pygame.Rect(40, first_y + index * row_step, screen_width - 80, row_height)
            for index in range(4)
        ]
        back_rect = pygame.Rect(screen_width // 2 - 110, screen_height - 90, 220, 48)
        mouse_pos = pygame.mouse.get_pos()

        for event in pygame.event.get():
            if controls is not None:
                controls.process_event(event)
            if event.type == pygame.MOUSEMOTION:
                mouse_control_active = True
            elif event.type == pygame.KEYDOWN:
                mouse_control_active = False
            elif event.type == pygame.MOUSEBUTTONDOWN:
                mouse_control_active = True
            if event.type == pygame.QUIT:
                return "EXIT"
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    play_menu_sound("click")
                    fade_menu_out(screen)
                    return "VIDEO_CHANGED" if changed else "BACK"
                if event.key == pygame.K_UP:
                    selected_index = (selected_index - 1) % 4
                    play_menu_sound("hover")
                elif event.key == pygame.K_DOWN:
                    selected_index = (selected_index + 1) % 4
                    play_menu_sound("hover")
                elif event.key in (pygame.K_LEFT, pygame.K_RIGHT) and 0 < selected_index < 3:
                    adjust(-1 if event.key == pygame.K_LEFT else 1)
                elif event.key == pygame.K_RETURN:
                    if selected_index == 3:
                        return "VIDEO_CHANGED" if changed else "BACK"
                    adjust(1)
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if back_rect.collidepoint(event.pos):
                    play_menu_sound("click")
                    fade_menu_out(screen)
                    return "VIDEO_CHANGED" if changed else "BACK"
                for index, rect in enumerate(row_rects):
                    if rect.collidepoint(event.pos):
                        selected_index = index
                        if index == 3:
                            fade_menu_out(screen)
                            return "VIDEO_CHANGED" if changed else "BACK"
                        adjust(1)
                        break

        screen.blit(_engine_ui.get_menu_backdrop((screen_width, screen_height)), (0, 0))
        page_title = load_display_font(34).render(text.get("video", "Video"), True, (255, 255, 255))
        screen.blit(page_title, page_title.get_rect(center=(screen_width // 2, 36)))
        pygame.draw.rect(screen, _engine_ui.MENU_ACCENT, (screen_width // 2 - 44, 62, 88, 3), border_radius=2)
        values = (
            text.get("window_mode_value", "Resizable"),
            f'{settings["video_width"]} × {settings["video_height"]}',
            text.get("fps_unlimited", "Unlimited")
            if settings.get("fps_limit", 60) == 0
            else f'{settings.get("fps_limit", 60)} FPS',
        )
        labels = (
            text.get("window_mode", "Window mode"),
            text.get("resolution", "Resolution"),
            text.get("fps_limit", "Frame rate limit"),
            text.get("back", "Back"),
        )
        for index, rect in enumerate(row_rects):
            hovered = mouse_control_active and rect.collidepoint(mouse_pos)
            if hovered and last_hovered != index:
                play_menu_sound("hover")
            if hovered:
                selected_index = index
                last_hovered = index
            active = index == selected_index
            card = pygame.Surface((max(1, rect.width), max(1, rect.height)), pygame.SRCALPHA)
            card.fill((36, 28, 24, 224) if active else (16, 20, 30, 175))
            screen.blit(card, rect.topleft)
            pygame.draw.rect(
                screen,
                (*_engine_ui.MENU_ACCENT_BRIGHT, 165) if active else (115, 132, 160, 76),
                rect,
                1,
                border_radius=10,
            )
            if active:
                pygame.draw.rect(
                    screen,
                    _engine_ui.MENU_ACCENT_BRIGHT,
                    (rect.x, rect.y + 6, 5, max(8, rect.height - 12)),
                    border_radius=3,
                )
            label = font.render(labels[index], True, (255, 206, 128) if active else (238, 242, 248))
            screen.blit(label, (rect.x + 24, rect.centery - label.get_height() // 2))
            if index < 3:
                value = font.render(values[index], True, (255, 255, 255))
                value_x = rect.x + min(430, rect.width // 2)
                screen.blit(value, value.get_rect(midleft=(value_x, rect.centery)))
        if not any(rect.collidepoint(mouse_pos) for rect in row_rects):
            last_hovered = None

        back_hovered = back_rect.collidepoint(mouse_pos)
        rendered_back = font.render(
            text.get("back", "Back"), True, (255, 206, 128) if back_hovered else (238, 242, 248)
        )
        _engine_ui.draw_gta_menu_button(
            screen, back_rect, rendered_back, active=back_hovered, radius=10, left_pad=28
        )
        if needs_fade_in:
            fade_menu_in(screen)
            needs_fade_in = False
        else:
            pygame.display.flip()
        clock.tick(FPS)


# noinspection DuplicatedCode
def _controls_settings_menu(screen, font, settings, trans_dict, languages, controls=None, on_change=None, fade_in=False):
    needs_fade_in = fade_in
    clock_menu = pygame.time.Clock()
    actions = [
        ("up", "controls_up", "Up / Forward"),
        ("down", "controls_down", "Down / Brake"),
        ("left", "controls_left", "Left"),
        ("right", "controls_right", "Right"),
        ("interact", "controls_interact", "Interact (E)"),
        ("enter_vehicle", "controls_enter_vehicle", "Enter/Exit vehicle (F)"),
        ("reload", "controls_reload", "Reload (R)"),
        ("sprint", "controls_sprint", "Sprint (Shift)"),
        ("map", "controls_map", "Map (Tab)"),
        ("phone", "controls_phone", "Phone (P)"),
        ("handbrake", "controls_handbrake", "Handbrake (Space)"),
        ("quick_nav", "controls_quick_nav", "Quick locations (K)"),
        ("journal", "controls_journal", "Journal (J)"),
    ]
    defaults = {
        "up": pygame.K_w, "down": pygame.K_s, "left": pygame.K_a, "right": pygame.K_d,
        "interact": pygame.K_e, "enter_vehicle": pygame.K_f, "reload": pygame.K_r,
        "sprint": pygame.K_LSHIFT, "map": pygame.K_TAB, "phone": pygame.K_p, "handbrake": pygame.K_SPACE,
        "quick_nav": pygame.K_k, "journal": pygame.K_j,
    }
    if "keys" not in settings or not isinstance(settings["keys"], dict):
        settings["keys"] = {}
    for k,v in defaults.items():
        settings["keys"].setdefault(k, v)
    selected = 0
    waiting = False
    while True:
        language = languages[settings["lang_idx"]]
        text = trans_dict.get(language, {})
        cw, ch = screen.get_size()
        screen.blit(_engine_ui.get_menu_backdrop((cw, ch)), (0, 0))
        title = load_display_font(34).render(text.get("controls", "Controls"), True, (255, 206, 128))
        screen.blit(title, (56, 26))
        pygame.draw.rect(screen, _engine_ui.MENU_ACCENT, (56, 70, 88, 3), border_radius=2)
        hint = _cached_ui_font(None, 20).render(text.get("controls_hint", "Enter: rebind, Esc: back"), True, (165, 178, 198))
        screen.blit(hint, (56, 82))
        rects = []
        row_w = min(680, cw - 112)
        for i, (action, label_key, label_default) in enumerate(actions):
            keycode = settings["keys"].get(action, defaults[action])
            try:
                keyname = pygame.key.name(int(keycode))
            except Exception:
                keyname = str(keycode)
            label = text.get(label_key, label_default)
            active = i == selected
            line = f"{label}: [{keyname}]"
            color = (255, 206, 128) if active else (238, 242, 248)
            if waiting and active:
                line = f"{label}: ..."
                color = (255, 224, 130)
            row_rect = pygame.Rect(56, 120 + i * 38, row_w, 33)
            rendered = _engine_ui.render_fitted(_cached_ui_font(None, 24), line, color, row_w - 40)
            _engine_ui.draw_gta_menu_button(
                screen, row_rect, rendered, active=active, radius=8, left_pad=18
            )
            rects.append(row_rect)
        if needs_fade_in:
            fade_menu_in(screen)
            needs_fade_in = False
        else:
            pygame.display.flip()
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return "EXIT"
            if waiting:
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        waiting = False
                    else:
                        new_key = event.key
                        action = actions[selected][0]
                        # conflict handling: swap if used by another action
                        conflict = None
                        for other,_ in actions:
                            if other != action and int(settings["keys"].get(other, defaults.get(other,0))) == int(new_key):
                                conflict = other
                                break
                        old_key = settings["keys"].get(action, defaults[action])
                        if conflict:
                            settings["keys"][conflict] = old_key
                        settings["keys"][action] = new_key
                        if on_change is not None:
                            on_change(settings)
                        waiting = False
                continue
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    fade_menu_out(screen)
                    return "BACK"
                elif event.key == pygame.K_UP:
                    selected = (selected - 1) % len(actions)
                elif event.key == pygame.K_DOWN:
                    selected = (selected + 1) % len(actions)
                elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    waiting = True
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for i,r in enumerate(rects):
                    if r.collidepoint(event.pos):
                        selected = i
                        waiting = True
        clock_menu.tick(FPS)


def settings_sub_menu(screen, font, settings, trans_dict, languages, controls=None, on_change=None, fade_in=False):
    selected_index = 0
    clock = pygame.time.Clock()
    last_hovered = None
    mouse_control_active = False
    needs_fade_in = fade_in

    def apply_change():
        configure_audio(settings)
        if on_change is not None:
            on_change(settings)
        play_menu_sound("click")

    while True:
        language = languages[settings["lang_idx"]]
        text = trans_dict.get(language, {})
        autosave_option = _engine_ui.autosave_label(language, settings.get("autosave_enabled", True))
        options = [
            text.get("volume", "Volume"),
            f'{text.get("lang", "Language")}: < {language} >',
            text.get("controls", "Controls"),
            text.get("video", "Video"),
            autosave_option,
            text.get("back", "Back"),
        ]
        screen_width, screen_height = screen.get_size()
        screen.blit(_engine_ui.get_menu_backdrop((screen_width, screen_height)), (0, 0))
        _engine_ui.draw_menu_glow_orbs(screen, pygame.time.get_ticks() / 1000.0)
        settings_title = load_display_font(40).render(
            text.get("settings", "Settings"), True, (255, 255, 255)
        )
        screen.blit(settings_title, (56, 36))
        pygame.draw.rect(
            screen,
            _engine_ui.MENU_ACCENT,
            (56, 36 + settings_title.get_height() + 6, 88, 4),
            border_radius=2,
        )
        rects = _engine_ui.menu_rows(
            (screen_width, screen_height), len(options), top=125, bottom=56, max_width=640, max_height=66
        )
        for row in rects:
            row.x = 56
            row.width = max(1, min(640, screen_width - 112))
        mouse_pos = pygame.mouse.get_pos()

        for event in pygame.event.get():
            if event.type == pygame.MOUSEMOTION:
                mouse_control_active = True
            elif event.type == pygame.KEYDOWN:
                mouse_control_active = False
            elif event.type == pygame.MOUSEBUTTONDOWN:
                mouse_control_active = True
            if controls is not None:
                controls.process_event(event)
            if event.type == pygame.QUIT:
                return "EXIT"
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    play_menu_sound("click")
                    fade_menu_out(screen)
                    return "BACK"
                if event.key == pygame.K_UP:
                    selected_index = (selected_index - 1) % len(options)
                    play_menu_sound("hover")
                elif event.key == pygame.K_DOWN:
                    selected_index = (selected_index + 1) % len(options)
                    play_menu_sound("hover")
                elif event.key in (pygame.K_LEFT, pygame.K_RIGHT) and selected_index == 1:
                    direction = -1 if event.key == pygame.K_LEFT else 1
                    settings["lang_idx"] = (settings["lang_idx"] + direction) % len(languages)
                    apply_change()
                elif event.key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_RETURN) and selected_index == 4:
                    settings["autosave_enabled"] = not settings.get("autosave_enabled", True)
                    apply_change()
                elif event.key == pygame.K_RETURN:
                    if selected_index == 0:
                        fade_menu_out(screen)
                        result = _audio_settings_menu(
                            screen, font, settings, trans_dict, languages, controls, on_change, fade_in=True
                        )
                        needs_fade_in = True
                        if result == "EXIT":
                            return "EXIT"
                    elif selected_index == 1:
                        settings["lang_idx"] = (settings["lang_idx"] + 1) % len(languages)
                        apply_change()
                    elif selected_index == 2:
                        fade_menu_out(screen)
                        result = _controls_settings_menu(
                            screen, font, settings, trans_dict, languages, controls, on_change, fade_in=True
                        )
                        needs_fade_in = True
                        if result == "EXIT":
                            return "EXIT"
                    elif selected_index == 3:
                        fade_menu_out(screen)
                        result = _video_settings_menu(
                            screen, font, settings, trans_dict, languages, controls, on_change, fade_in=True
                        )
                        if result in ("EXIT", "VIDEO_CHANGED"):
                            return result
                        needs_fade_in = True
                    else:
                        play_menu_sound("click")
                        fade_menu_out(screen)
                        return "BACK"

            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for index, rect in enumerate(rects):
                    if not rect.collidepoint(event.pos):
                        continue
                    selected_index = index
                    if index == 0:
                        fade_menu_out(screen)
                        result = _audio_settings_menu(
                            screen, font, settings, trans_dict, languages, controls, on_change, fade_in=True
                        )
                        needs_fade_in = True
                        if result == "EXIT":
                            return "EXIT"
                    elif index == 1:
                        settings["lang_idx"] = (settings["lang_idx"] + 1) % len(languages)
                        apply_change()
                    elif index == 2:
                        fade_menu_out(screen)
                        result = _controls_settings_menu(
                            screen, font, settings, trans_dict, languages, controls, on_change, fade_in=True
                        )
                        needs_fade_in = True
                        if result == "EXIT":
                            return "EXIT"
                    elif index == 3:
                        fade_menu_out(screen)
                        result = _video_settings_menu(
                            screen, font, settings, trans_dict, languages, controls, on_change, fade_in=True
                        )
                        if result in ("EXIT", "VIDEO_CHANGED"):
                            return result
                        needs_fade_in = True
                    elif index == 4:
                        settings["autosave_enabled"] = not settings.get("autosave_enabled", True)
                        apply_change()
                    else:
                        play_menu_sound("click")
                        fade_menu_out(screen)
                        return "BACK"
                    break

        for index, option in enumerate(options):
            hovered = mouse_control_active and rects[index].collidepoint(mouse_pos)
            if hovered and last_hovered != index:
                play_menu_sound("hover")
            if hovered:
                selected_index = index
                last_hovered = index
            active = index == selected_index
            color = (255, 206, 128) if active else (238, 242, 248)
            rendered = _engine_ui.render_fitted(font, option, color, rects[index].width - 48)
            _engine_ui.draw_gta_menu_button(
                screen, rects[index], rendered, active=active, radius=10, left_pad=26
            )
        if not any(rect.collidepoint(mouse_pos) for rect in rects):
            last_hovered = None

        studio_credit = _cached_ui_font(None, 16, bold=True).render(
            "Nayra Studio", True, (150, 162, 182)
        )
        screen.blit(studio_credit, studio_credit.get_rect(center=(screen_width // 2, screen_height - 22)))

        if needs_fade_in:
            fade_menu_in(screen)
            needs_fade_in = False
        else:
            pygame.display.flip()
        clock.tick(FPS)


def confirm_dialog(screen, font, small_font, t, controls=None):
    # Add a brief delay before opening the dialog.
    pygame.time.delay(150)

    q_txt = t.get("confirm_q", "Вийти?")
    w_txt = t.get("confirm_w", "Дані буде втрачено")

    selected = 1  # 0 means Yes; 1 means No.
    clock = pygame.time.Clock()
    pygame.mouse.set_visible(True)
    last_hovered = None
    backdrop = _engine_ui.capture_blurred_backdrop(screen)

    while True:
        screen_width, screen_height = screen.get_size()
        m_pos = pygame.mouse.get_pos()
        m_click = pygame.mouse.get_pressed()[0]  # Left mouse button.

        screen.blit(backdrop, (0, 0))

        # 1. Frosted glass modal card
        dr = pygame.Rect(screen_width // 2 - 280, screen_height // 2 - 120, 560, 240)
        _engine_ui.draw_glass_panel(
            screen,
            dr,
            alpha=225,
            radius=16,
            border_color=(140, 158, 184, 120),
            inner_border_color=(255, 255, 255, 28),
            accent=_engine_ui.MENU_ACCENT,
            accent_width=4,
        )

        # 2. Title and subtitle
        q_surf = _engine_ui.render_fitted(font, q_txt, (244, 247, 252), dr.width - 64)
        w_surf = _engine_ui.render_fitted(small_font, w_txt, (176, 188, 206), dr.width - 64)
        screen.blit(q_surf, (screen_width // 2 - q_surf.get_width() // 2, dr.y + 38))
        screen.blit(w_surf, (screen_width // 2 - w_surf.get_width() // 2, dr.y + 92))

        # 3. Modern pill buttons
        by = pygame.Rect(screen_width // 2 - 156, dr.bottom - 76, 140, 48)  # Yes
        bn = pygame.Rect(screen_width // 2 + 16, dr.bottom - 76, 140, 48)   # No

        hovered = 0 if by.collidepoint(m_pos) else 1 if bn.collidepoint(m_pos) else None
        if hovered != last_hovered:
            if hovered is not None:
                play_menu_sound("hover")
            last_hovered = hovered
        if hovered is not None:
            selected = hovered
            if m_click:
                play_menu_sound("click")
                return selected == 0

        for idx, (rect, label_key, fallback, active_fill, active_border) in enumerate((
            (by, "yes", "YES", (212, 91, 18), (255, 178, 86)),
            (bn, "no", "NO", (52, 60, 78), (210, 220, 236)),
        )):
            is_sel = selected == idx
            pygame.draw.rect(
                screen,
                active_fill if is_sel else (26, 31, 44),
                rect,
                border_radius=12,
            )
            pygame.draw.rect(
                screen,
                active_border if is_sel else (96, 110, 134),
                rect,
                2 if is_sel else 1,
                border_radius=12,
            )
            lbl = small_font.render(t.get(label_key, fallback), True, (255, 255, 255))
            screen.blit(lbl, lbl.get_rect(center=rect.center))

        pygame.display.flip()

        # 5. Handle keyboard events.
        for event in pygame.event.get():
            if controls is not None:
                controls.process_event(event)
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.KEYDOWN:
                if event.key in [pygame.K_LEFT, pygame.K_RIGHT] or (
                    controls is not None and (
                        controls.matches(event, pygame.K_a) or controls.matches(event, pygame.K_d)
                    )
                ):
                    selected = 1 - selected
                    play_menu_sound("hover")
                if event.key == pygame.K_RETURN:
                    play_menu_sound("click")
                    return selected == 0
                if event.key == pygame.K_ESCAPE:
                    play_menu_sound("click")
                    return False

        clock.tick(FPS)
def draw_debug_coords(screen, target, mode_label, fps=None):
    """Draw the target's world coordinates and frame rate for debugging."""
    if target is None:
        return
    position = getattr(target, "pos", None)
    if not isinstance(position, pygame.Vector2):
        return
    try:
        debug_f = _cached_ui_font("Consolas", 20, bold=True)
    except pygame.error:
        debug_f = _cached_ui_font(None, 20)

    curr_x, curr_y = map(int, position)

    fps_text = f" | FPS: {fps:.0f}" if fps is not None else ""
    debug_text = f"X: {curr_x} Y: {curr_y} | MODE: {mode_label}{fps_text}"
    txt_surf = debug_f.render(debug_text, True, (255, 255, 0))

    # Text background.
    bg_rect = pygame.Rect(10, 10, txt_surf.get_width() + 10, 30)
    bg_surf = pygame.Surface((bg_rect.width, bg_rect.height), pygame.SRCALPHA)
    bg_surf.fill((0, 0, 0, 180))

    screen.blit(bg_surf, (10, 10))
    screen.blit(txt_surf, (15, 15))


def full_screen_map(
    screen,
    map_img,
    target,
    world_w,
    world_h,
    house_pos=_constants.HOUSE_CITY_ENTRY_POS,
    controls=None,
    gps: GPS | None = None,
    labels: Mapping[str, str] | None = None,
    gunshop_pos=None,
    garage_pos=None,
    mission_markers=None,
    mission_labels: Mapping[str, str] | None = None,
    show_legend: bool = True,
):
    """Draw the zoomable full-screen map and its icons.

    Markers and the legend share one shape-coded vocabulary from
    ``engine_ui_polish`` so the player never has to learn two symbol sets.
    """
    house_icon = _get_house_icon()

    screen_width, screen_height = screen.get_size()
    map_zoom = 1.5
    scaled_w = int(screen_width * map_zoom)
    scaled_h = int(screen_height * map_zoom)
    map_off_x = int((0.5 - target.pos.x / world_w) * scaled_w)
    map_off_y = int((0.5 - target.pos.y / world_h) * scaled_h)
    clock = pygame.time.Clock()
    running = True
    labels = labels or {}

    def map_key_hit(event, key):
        return controls.matches(event, key) if controls is not None else event.key == key

    while running:
        screen.fill((20, 20, 20))
        scaled_w = int(screen_width * map_zoom)
        scaled_h = int(screen_height * map_zoom)
        map_rect = pygame.Rect(0, 0, scaled_w, scaled_h)
        map_rect.center = (screen_width // 2 + map_off_x, screen_height // 2 + map_off_y)
        for event in pygame.event.get():
            if controls is not None:
                controls.process_event(event)
            if event.type == pygame.QUIT:
                pygame.quit()
                raise SystemExit
            if event.type == pygame.MOUSEWHEEL:
                map_zoom += event.y * 0.1
                map_zoom = max(1.0, min(5.0, map_zoom))
            if event.type == pygame.MOUSEBUTTONDOWN and gps is not None:
                if event.button == 1 and map_rect.collidepoint(event.pos):
                    map_x = (event.pos[0] - map_rect.left) / scaled_w
                    map_y = (event.pos[1] - map_rect.top) / scaled_h
                    gps.set_destination(
                        (
                            max(0.0, min(float(world_w), map_x * world_w)),
                            max(0.0, min(float(world_h), map_y * world_h)),
                        )
                    )
                    play_menu_sound("click")
                elif event.button == 3:
                    gps.clear_destination()
                    play_menu_sound("click")
            if event.type == pygame.KEYDOWN:
                if event.key in [pygame.K_TAB, pygame.K_ESCAPE]:
                    running = False
                elif gps is not None and event.key in (pygame.K_DELETE, pygame.K_BACKSPACE):
                    gps.clear_destination()
                    play_menu_sound("click")
                elif gps is not None and map_key_hit(event, pygame.K_g) and gunshop_pos is not None:
                    gps.set_destination((float(gunshop_pos[0]), float(gunshop_pos[1])))
                    play_menu_sound("click")
                elif gps is not None and map_key_hit(event, pygame.K_h) and house_pos is not None:
                    gps.set_destination((float(house_pos[0]), float(house_pos[1])))
                    play_menu_sound("click")

        scaled_w, scaled_h = int(screen_width * map_zoom), int(screen_height * map_zoom)
        keys = controls if controls is not None else pygame.key.get_pressed()
        move_speed = 15 / map_zoom

        if keys[pygame.K_LEFT] or keys[pygame.K_a]:  map_off_x += move_speed
        if keys[pygame.K_RIGHT] or keys[pygame.K_d]: map_off_x -= move_speed
        if keys[pygame.K_UP] or keys[pygame.K_w]:    map_off_y += move_speed
        if keys[pygame.K_DOWN] or keys[pygame.K_s]:  map_off_y -= move_speed

        limit_x, limit_y = (scaled_w - screen_width) // 2, (scaled_h - screen_height) // 2
        if limit_x > 0:
            map_off_x = max(-limit_x, min(limit_x, map_off_x))
        else:
            map_off_x = 0
        if limit_y > 0:
            map_off_y = max(-limit_y, min(limit_y, map_off_y))
        else:
            map_off_y = 0

        map_rect = pygame.Rect(0, 0, scaled_w, scaled_h)
        map_rect.center = (screen_width // 2 + map_off_x, screen_height // 2 + map_off_y)

        temp_map = pygame.transform.scale(map_img, (scaled_w, scaled_h))
        screen.blit(temp_map, map_rect.topleft)

        def world_to_map(wx, wy):
            mx = (wx / world_w) * scaled_w + map_rect.left
            my = (wy / world_h) * scaled_h + map_rect.top
            return int(mx), int(my)

        # House icon.
        if house_pos is not None:
            hx, hy = world_to_map(house_pos[0], house_pos[1])
            if house_icon is not None:
                i_size = int(24 * map_zoom)
                s_haus = pygame.transform.scale(house_icon, (i_size, i_size))
                screen.blit(s_haus, (hx - i_size // 2, hy - i_size // 2))
            else:
                pygame.draw.circle(screen, (0, 0, 255), (hx, hy), int(10 * map_zoom))

        # POI markers — silhouettes are shared with the radar overlay + legend.
        if gunshop_pos is not None:
            gx, gy = world_to_map(gunshop_pos[0], gunshop_pos[1])
            _ui_polish.draw_marker_glyph(screen, (gx, gy), "gunshop",
                                         radius=max(8, int(10 * map_zoom)))
        if garage_pos is not None:
            gx2, gy2 = world_to_map(garage_pos[0], garage_pos[1])
            _ui_polish.draw_marker_glyph(screen, (gx2, gy2), "garage",
                                         radius=max(8, int(10 * map_zoom)))

        # Player marker.
        px, py = world_to_map(target.pos.x, target.pos.y)
        _ui_polish.draw_marker_glyph(screen, (px, py), "player",
                                     radius=max(6, int(8 * map_zoom)))

        distance: float | None = None
        destination: tuple[float, float] | None = None
        if gps is not None:
            distance = gps.distance_to((target.pos.x, target.pos.y))
            destination = gps.destination
        if destination is not None:
            dx, dy = world_to_map(*destination)
            _draw_gps_marker(screen, (dx, dy), max(6, int(10 * map_zoom)))

        # Optional story/mission markers (overlay hook; no-op without content).
        if mission_markers:
            try:
                import ui_story as _ui_story

                _ui_story.draw_mission_markers_full_map(
                    screen,
                    mission_markers,
                    world_to_map,
                    mission_labels or labels,
                    map_zoom=map_zoom,
                )
            except Exception:
                _log.debug("story full-map markers render failed", exc_info=True)

        text_labels = labels or {}
        if distance is not None:
            distance_text = text_labels.get("gps_distance", "Distance: {distance}").format(
                distance=_format_gps_distance(distance)
            )
            distance_font = _cached_ui_font(None, 30)
            rendered_distance = distance_font.render(distance_text, True, (255, 215, 0))
            screen.blit(rendered_distance, (20, 20))

        if gps is not None:
            hint_font = _cached_ui_font(None, 22)
            hints = []
            set_hint = text_labels.get("gps_set")
            clear_hint = text_labels.get("gps_clear")
            gunshop_hint = text_labels.get("gps_gunshop") if gunshop_pos is not None else None
            house_hint = text_labels.get("gps_house") if house_pos is not None else None
            if set_hint:
                hints.append(set_hint)
            if gunshop_hint:
                hints.append(gunshop_hint)
            if house_hint:
                hints.append(house_hint)
            if clear_hint:
                hints.append(clear_hint)
            for i, hint in enumerate(hints):
                surf = hint_font.render(hint, True, (240, 240, 240))
                bg = pygame.Surface((surf.get_width() + 12, surf.get_height() + 6), pygame.SRCALPHA)
                bg.fill((0, 0, 0, 150))
                y = 60 + i * 28
                screen.blit(bg, (20, y))
                screen.blit(surf, (26, y + 3))

        # Legend uses the exact glyphs drawn above (never a second vocabulary).
        try:
            _ui_polish.draw_map_legend(screen, text_labels, visible=show_legend)
        except Exception:
            _log.debug("full-map legend render failed", exc_info=True)

        pygame.display.flip()
        clock.tick(FPS)

def _interaction_text(language, key):
    labels = _INTERACTION_TEXTS.get(language, _INTERACTION_TEXTS["English"])
    return labels[key]


def _get_mission_objective_text(night_delivery, language: str) -> str | None:
    """Return the localized objective for the current mission stage."""
    from mission_i18n import OBJECTIVES

    if night_delivery is None or night_delivery.done:
        return None
    stages = {
        night_delivery.STAGE_PICKUP_UZI: 0,
        night_delivery.STAGE_DRIVE: 1,
        night_delivery.STAGE_AMBUSH: 2,
        night_delivery.STAGE_CHASE: 3,
    }
    index = stages.get(night_delivery.stage)
    if index is None:
        return None
    return OBJECTIVES.get(language, OBJECTIVES["English"])[index]


_PROMPT_TEXT_COLOR = (245, 248, 252)
_PROMPT_STROKE_COLOR = (5, 9, 14)
_PROMPT_KEYCAP_COLOR = (235, 242, 248)
_PROMPT_ACCENT_COLOR = (212, 91, 18)


def _render_stroked_text(font, text, color, stroke_color=_PROMPT_STROKE_COLOR, stroke=2):
    """Render text with a thin dark outline so it stays legible on glass panels.

    Returns ``(surface, pad)`` where *pad* is the transparent margin added
    around the original glyph bounds.  Subtract it when positioning the
    surface so the visible text still lands where the caller expects it.
    """
    base = font.render(text, True, color)
    stroke = max(0, int(stroke))
    if stroke == 0:
        return base, 0
    outline = font.render(text, True, stroke_color)
    pad = stroke + 1
    surf = pygame.Surface(
        (base.get_width() + pad * 2, base.get_height() + pad * 2), pygame.SRCALPHA
    )
    for dx, dy in (
        (-stroke, 0),
        (stroke, 0),
        (0, -stroke),
        (0, stroke),
        (-stroke, -stroke),
        (stroke, -stroke),
        (-stroke, stroke),
        (stroke, stroke),
    ):
        surf.blit(outline, (pad + dx, pad + dy))
    surf.blit(base, (pad, pad))
    return surf, pad


def draw_interaction_prompt(
    screen, key, label, left_margin=20, bottom_margin=65, alpha=255
):
    """Show a high-contrast contextual action prompt on the lower-left side.

    The prompt is composed on its own transparent canvas so the near-opaque
    glass plate, its shadow and the text look identical over any world
    texture.  ``alpha`` only fades the finished composition, which keeps the
    existing fade-in/out API and returned screen-space rectangles intact.
    """
    alpha = max(0, min(255, int(alpha)))
    if alpha <= 0:
        return None

    font = _cached_ui_font(None, 23, weight="medium")
    key_font = _cached_ui_font(None, 22, weight="semibold")
    label_surface, label_pad = _render_stroked_text(font, label, _PROMPT_TEXT_COLOR)
    key_surface = key_font.render(key, True, (18, 16, 14))

    key_size = 36
    panel_height = 50
    panel_width = label_surface.get_width() + key_size + 32
    panel = pygame.Rect(
        left_margin,
        screen.get_height() - bottom_margin - panel_height,
        panel_width,
        panel_height,
    )

    # Extra room around the panel for the soft drop shadow.  Everything below
    # is local to this canvas; the returned rectangles are converted back to
    # screen space before being handed to the caller.
    pad = 10
    canvas = pygame.Surface(
        (panel_width + pad * 2, panel_height + pad * 2), pygame.SRCALPHA
    )
    local_panel = pygame.Rect(pad, pad, panel_width, panel_height)

    # Layered shadow separates the plate from bright asphalt as well as dark
    # interiors, so it never looks like a bare white/black strip.
    for grow, shade in ((12, 45), (8, 75), (4, 115)):
        shadow_rect = local_panel.inflate(grow, grow)
        shadow_rect.y += 2
        pygame.draw.rect(canvas, (0, 0, 0, shade), shadow_rect, border_radius=16)

    # Solid dark edge plus a nearly opaque glass body: the background cannot
    # bleed through and wash out the label text anymore.
    pygame.draw.rect(canvas, (2, 5, 9, 255), local_panel, border_radius=13)
    body = local_panel.inflate(-2, -2)
    pygame.draw.rect(canvas, (10, 16, 24, 248), body, border_radius=12)

    # Subtle ATOF glass sheen, clipped to the plate so it never leaks out.
    sheen = pygame.Surface((body.width, body.height), pygame.SRCALPHA)
    pygame.draw.ellipse(
        sheen,
        (255, 255, 255, 20),
        (-20, -int(body.height * 0.6), int(body.width * 0.8), int(body.height * 1.1)),
    )
    pygame.draw.rect(
        sheen,
        (255, 255, 255, 12),
        (0, 0, body.width, body.height // 2),
        border_radius=12,
    )
    canvas.blit(sheen, body.topleft)

    # Cool inner rim and the signature orange accent keep the glass language.
    pygame.draw.rect(
        canvas, (150, 178, 208, 120), body.inflate(-2, -2), 1, border_radius=11
    )
    accent = pygame.Rect(body.left + 3, body.top + 8, 4, body.height - 16)
    pygame.draw.rect(canvas, (*_PROMPT_ACCENT_COLOR, 255), accent, border_radius=2)

    # Keycap: dark bezel and drop shadow, warm cap, dark glyph and orange ring.
    local_key = pygame.Rect(
        body.left + 12, body.centery - key_size // 2, key_size, key_size
    )
    key_shadow = local_key.copy()
    key_shadow.y += 2
    pygame.draw.rect(canvas, (0, 0, 0, 150), key_shadow, border_radius=10)
    pygame.draw.rect(canvas, (6, 10, 15, 255), local_key.inflate(4, 4), border_radius=10)
    pygame.draw.rect(canvas, (*_PROMPT_KEYCAP_COLOR, 255), local_key, border_radius=8)
    pygame.draw.rect(canvas, (*_PROMPT_ACCENT_COLOR, 255), local_key, 2, border_radius=8)
    pygame.draw.rect(
        canvas, (255, 255, 255, 180), local_key.inflate(-8, -8), 1, border_radius=5
    )
    canvas.blit(
        key_surface,
        key_surface.get_rect(center=(local_key.centerx, local_key.centery + 1)),
    )

    # Bright outlined label.  The dark stroke is what stops white-on-glass
    # from washing out over bright world tiles.
    label_x = local_key.right + 10
    label_y = body.centery
    canvas.blit(
        label_surface,
        (label_x - label_pad, label_y - label_surface.get_height() // 2),
    )

    if alpha < 255:
        canvas.set_alpha(alpha)
    screen.blit(canvas, (panel.x - pad, panel.y - pad))

    base_width = label_surface.get_width() - label_pad * 2
    base_height = label_surface.get_height() - label_pad * 2
    key_rect = pygame.Rect(
        panel.x + local_key.x - pad,
        panel.y + local_key.y - pad,
        key_size,
        key_size,
    )
    label_rect = pygame.Rect(
        panel.x + label_x - pad,
        panel.y + label_y - base_height // 2 - pad,
        base_width,
        base_height,
    )
    return panel, key_rect, label_rect


def draw_return_to_companion_prompt(
    screen,
    companion_name: str,
    language: str = "uk",
    alpha: int = 255,
    accent_color: tuple[int, int, int] = (255, 140, 50),  # #FF8C32
) -> pygame.Rect | None:
    """Draw a 'Return to [Companion]' prompt at bottom center of screen.
    
    The companion name is rendered in accent_color (orange/copper #FF8C32),
    the rest of the text is white. Used when player is too far from companion.
    
    Args:
        screen: Target surface
        companion_name: Localized name of the companion (e.g., "Мідь" / "Copper")
        language: "uk" for Ukrainian, "en" for English
        alpha: Fade alpha (0-255)
        accent_color: Color for companion name (default #FF8C32)
    
    Returns:
        pygame.Rect of the drawn panel, or None if alpha <= 0
    """
    alpha = max(0, min(255, int(alpha)))
    if alpha <= 0:
        return None
    
    # Localized text templates
    if language.lower().startswith(("укр", "uk")):
        template = "Поверніться до {name}"
    else:
        template = "Return to {name}"
    
    font = _cached_ui_font(None, 26, weight="semibold")
    
    prefix, _, suffix = template.partition("{name}")
    parts = []
    text_width = 0
    for text, color in ((prefix, (245, 248, 252)), (companion_name, accent_color),
                        (suffix, (245, 248, 252))):
        if not text:
            continue
        surface, pad = _render_stroked_text(font, text, color)
        parts.append((surface, text_width - pad))
        text_width += font.size(text)[0]
    total_width = text_width + 48
    panel_height = 56
    
    screen_width, screen_height = screen.get_size()
    panel = pygame.Rect(
        (screen_width - total_width) // 2,
        screen_height - 100 - panel_height,
        total_width,
        panel_height,
    )
    
    pad = 10
    canvas = pygame.Surface(
        (total_width + pad * 2, panel_height + pad * 2), pygame.SRCALPHA
    )
    local_panel = pygame.Rect(pad, pad, total_width, panel_height)
    
    # Shadow
    for grow, shade in ((12, 45), (8, 75), (4, 115)):
        shadow_rect = local_panel.inflate(grow, grow)
        shadow_rect.y += 2
        pygame.draw.rect(canvas, (0, 0, 0, shade), shadow_rect, border_radius=16)
    
    # Panel background
    pygame.draw.rect(canvas, (2, 5, 9, 255), local_panel, border_radius=13)
    body = local_panel.inflate(-2, -2)
    pygame.draw.rect(canvas, (10, 16, 24, 248), body, border_radius=12)
    
    # Sheen
    sheen = pygame.Surface((body.width, body.height), pygame.SRCALPHA)
    pygame.draw.ellipse(
        sheen,
        (255, 255, 255, 20),
        (-20, -int(body.height * 0.6), int(body.width * 0.8), int(body.height * 1.1)),
    )
    pygame.draw.rect(
        sheen,
        (255, 255, 255, 12),
        (0, 0, body.width, body.height // 2),
        border_radius=12,
    )
    canvas.blit(sheen, body.topleft)
    
    # Inner rim and accent
    pygame.draw.rect(
        canvas, (150, 178, 208, 120), body.inflate(-2, -2), 1, border_radius=11
    )
    accent = pygame.Rect(body.left + 3, body.top + 8, 4, body.height - 16)
    pygame.draw.rect(canvas, (*accent_color, 255), accent, border_radius=2)
    
    # Position each outlined part by its glyph width, excluding its padding.
    x = body.left + 24
    for surface, offset in parts:
        canvas.blit(surface, (x + offset, body.centery - surface.get_height() // 2))

    if alpha < 255:
        canvas.set_alpha(alpha)
    screen.blit(canvas, (panel.x - pad, panel.y - pad))
    
    return panel


def _radio_panel_rect(screen_width, status_size, hint_size):
    """Keep the radio panel below the mission objective panel."""
    width = min(screen_width - 40, max(status_size[0], hint_size[0]) + 28)
    return pygame.Rect(16, 80, width, status_size[1] + hint_size[1] + 16)


def draw_mission_objective(
    screen,
    objective_text: str,
    language: str = "uk",
    font_size: int = 22,
    alpha: int = 255,
) -> pygame.Rect | None:
    """Draw the current mission objective as a neat panel at top-left of screen.
    
    Args:
        screen: Target surface
        objective_text: The objective text to display (e.g., "Ціль: Підійдіть до Міді")
        language: Language code for font selection
        font_size: Font size for the text
        alpha: Fade alpha (0-255)
    
    Returns:
        pygame.Rect of the drawn panel, or None if no objective or alpha <= 0
    """
    if not objective_text:
        return None
    
    alpha = max(0, min(255, int(alpha)))
    if alpha <= 0:
        return None
    
    font = _cached_ui_font(None, font_size, weight="semibold")
    
    # Render text with stroke for readability
    text_surf, _ = _render_stroked_text(font, objective_text, (245, 248, 252))
    
    # Panel dimensions with padding
    padding_x, padding_y = 16, 10
    panel_width = text_surf.get_width() + padding_x * 2
    panel_height = text_surf.get_height() + padding_y * 2
    
    # Position at top-left with margin
    margin = 20
    panel = pygame.Rect(margin, margin, panel_width, panel_height)
    
    # Create panel surface with transparency
    canvas = pygame.Surface((panel_width, panel_height), pygame.SRCALPHA)
    
    # Shadow
    for grow, shade in ((8, 40), (4, 60)):
        shadow_rect = pygame.Rect(grow, grow + 2, panel_width - grow * 2, panel_height - grow * 2)
        pygame.draw.rect(canvas, (0, 0, 0, shade), shadow_rect, border_radius=10)
    
    # Panel background
    pygame.draw.rect(canvas, (2, 5, 9, 230), (0, 0, panel_width, panel_height), border_radius=10)
    body = pygame.Rect(1, 1, panel_width - 2, panel_height - 2)
    pygame.draw.rect(canvas, (10, 16, 24, 240), body, border_radius=9)
    
    # Accent line on left
    accent_color = (212, 91, 18)  # Orange/bronze
    pygame.draw.rect(canvas, (*accent_color, 255), (3, 8, 4, panel_height - 16), border_radius=2)
    
    # Sheen
    sheen = pygame.Surface((body.width, body.height), pygame.SRCALPHA)
    pygame.draw.ellipse(
        sheen,
        (255, 255, 255, 15),
        (-20, -int(body.height * 0.5), int(body.width * 0.7), int(body.height * 1.0)),
    )
    canvas.blit(sheen, body.topleft)
    
    # Blit text centered
    text_x = (panel_width - text_surf.get_width()) // 2
    text_y = (panel_height - text_surf.get_height()) // 2
    canvas.blit(text_surf, (text_x, text_y))
    
    if alpha < 255:
        canvas.set_alpha(alpha)
    
    screen.blit(canvas, panel.topleft)
    return panel


def fridge_menu_layout(screen_size):
    """Return the fridge panel and its three clickable food rows."""
    screen_width, screen_height = screen_size
    panel_width = min(360, screen_width - 24)
    panel_height = min(290, screen_height - 24)
    # Keep the fridge to the left of screen center with a 50 px visual gap.
    preferred_left = screen_width // 2 - 50 - panel_width
    left = min(max(12, preferred_left), screen_width - panel_width - 12)
    top = min(max(12, screen_height // 2 + 20), screen_height - panel_height - 12)
    panel = pygame.Rect(left, top, panel_width, panel_height)
    row_height = 46
    row_rects = tuple(
        pygame.Rect(panel.x + 16, panel.y + 91 + index * 52, panel.width - 32, row_height)
        for index in range(len(FRIDGE_FOODS))
    )
    close_rect = pygame.Rect(panel.x + 12, panel.y + 12, 28, 28)
    return panel, row_rects, close_rect


def draw_fridge_menu(screen, language, hunger, stock, selected=0):
    labels = _INTERACTION_TEXTS.get(language, _INTERACTION_TEXTS["English"])
    panel, rows, close_rect = fridge_menu_layout(screen.get_size())
    pygame.draw.rect(screen, (8, 5, 3), panel.inflate(8, 8), border_radius=20)
    pygame.draw.rect(screen, (28, 20, 14), panel, border_radius=18)
    pygame.draw.rect(screen, (205, 106, 39), panel, 2, border_radius=18)

    title_font = load_display_font(30)
    body_font = _cached_ui_font(None, 21)
    detail_font = _cached_ui_font(None, 17)
    key_font = _cached_ui_font(None, 20, bold=True)
    title = title_font.render(labels["fridge_title"], True, (255, 233, 204))
    screen.blit(title, (panel.x + 52, panel.y + 15))
    pygame.draw.rect(screen, (69, 39, 22), close_rect, border_radius=7)
    pygame.draw.rect(screen, (174, 94, 38), close_rect, 1, border_radius=7)
    close_surface = title_font.render("×", True, (255, 166, 74))
    screen.blit(close_surface, close_surface.get_rect(center=close_rect.center))
    satiety = body_font.render(
        labels["fridge_satiety"].format(value=round(hunger)),
        True,
        (234, 174, 111),
    )
    screen.blit(satiety, (panel.x + 20, panel.y + 52))

    for index, ((food_key, restore), row) in enumerate(zip(FRIDGE_FOODS, rows)):
        available = stock[index] > 0 and hunger < 100
        selected_row = index == selected
        row_color = (93, 51, 25) if selected_row else (39, 29, 22)
        text_color = (255, 240, 220) if available else (145, 127, 109)
        pygame.draw.rect(screen, row_color, row, border_radius=9)
        pygame.draw.rect(
            screen,
            (243, 140, 53) if selected_row else (104, 71, 47),
            row,
            1,
            border_radius=9,
        )
        key_rect = pygame.Rect(row.x + 8, row.y + 7, 32, 32)
        pygame.draw.rect(screen, (23, 16, 11), key_rect, border_radius=6)
        pygame.draw.rect(screen, (133, 78, 39), key_rect, 1, border_radius=6)
        key_surface = key_font.render(str(index + 1), True, (248, 158, 72))
        screen.blit(key_surface, key_surface.get_rect(center=key_rect.center))
        name = body_font.render(labels[food_key], True, text_color)
        detail = detail_font.render(
            labels["fridge_item_detail"].format(value=restore, stock=stock[index]),
            True,
            (205, 169, 137) if available else (123, 106, 91),
        )
        screen.blit(name, (row.x + 49, row.y + 3))
        screen.blit(detail, (row.x + 49, row.y + 25))

def consume_fridge_food(survival, stock, index):
    """Consume one available serving and return the actual satiety restored."""
    if not 0 <= index < len(FRIDGE_FOODS) or stock[index] <= 0:
        return 0
    if survival.hunger >= 100:
        return 0
    _food_key, restoration = FRIDGE_FOODS[index]
    restored = min(restoration, 100 - survival.hunger)
    survival.hunger += restored
    stock[index] -= 1
    return restored

class _IdleKeys:
    """Key reader used while a mission dialogue owns input."""

    def __getitem__(self, _key):
        return False


_MISSION_IDLE_KEYS = _IdleKeys()

CITY_CAMERA_ZOOM = 1.25  # a slight focus boost, ~25% of the interior close-up feel

INTERIOR_CAMERA_ZOOM = 4.0
_INTERIOR_SCALED_CACHE: dict[tuple[int, float], pygame.Surface] = {}


def interior_camera(actor_pos, image_size, screen_size, zoom=INTERIOR_CAMERA_ZOOM):
    """Clamped camera that keeps the actor tightly centered in an interior map."""
    scaled_w = max(1, int(image_size[0] * zoom))
    scaled_h = max(1, int(image_size[1] * zoom))
    screen_w, screen_h = screen_size
    cam_x = float(actor_pos[0]) * zoom - screen_w / 2
    cam_y = float(actor_pos[1]) * zoom - screen_h / 2
    if scaled_w > screen_w:
        cam_x = max(0.0, min(cam_x, scaled_w - screen_w))
    else:
        cam_x = (scaled_w - screen_w) / 2
    if scaled_h > screen_h:
        cam_y = max(0.0, min(cam_y, scaled_h - screen_h))
    else:
        cam_y = (scaled_h - screen_h) / 2
    return cam_x, cam_y, (scaled_w, scaled_h)


def _interior_scaled_surface(visual, zoom):
    key = (id(visual), zoom)
    surface = _INTERIOR_SCALED_CACHE.get(key)
    if surface is None:
        size = (
            max(1, int(visual.get_width() * zoom)),
            max(1, int(visual.get_height() * zoom)),
        )
        surface = pygame.transform.smoothscale(visual, size)
        _INTERIOR_SCALED_CACHE[key] = surface
    return surface


def draw_interior_scene(screen, visual, actor, zoom=INTERIOR_CAMERA_ZOOM, other_actor=None):
    """Draw an interior map zoomed in and centered on the actor."""
    screen.fill((10, 10, 10))
    cam_x, cam_y, _scaled = interior_camera(
        actor.pos, visual.get_size(), screen.get_size(), zoom
    )
    screen.blit(_interior_scaled_surface(visual, zoom), (-cam_x, -cam_y))
    actors = [actor] if other_actor is None or other_actor.in_car else sorted(
        (other_actor, actor), key=lambda item: item.pos.y
    )
    for item in actors:
        item.draw(screen, item.pos.x * (zoom - 1) - cam_x,
                  item.pos.y * (zoom - 1) - cam_y, zoom)


def draw_house_scene(screen, house_visual, house_info, atom_h, small_font, t, companion=None):
    """Draw the house interior focused closely on Atom."""
    draw_interior_scene(screen, house_visual, atom_h, other_actor=companion)


def _safe_car_exit_position(atom, car, col_mask=None, other_cars=(), avoid_positions=()):
    """Find space for a pedestrian outside the car and all nearby obstacles."""
    if car is None:
        return None
    forward = pygame.Vector2(1, 0).rotate(-car.angle + 180)
    side = pygame.Vector2(-forward.y, forward.x)
    offsets = []
    for distance in (48, 58, 70, 90, 110):
        offsets.extend((side * distance, -side * distance))
    for distance in (58, 75, 95):
        offsets.extend((forward * distance, -forward * distance))

    radius = 9.0
    samples = [(0, 0)] + [
        (round(math.cos(i * math.tau / 8) * radius),
         round(math.sin(i * math.tau / 8) * radius))
        for i in range(8)
    ]
    obstacles = [car] + [v for v in (other_cars or ()) if v is not car]

    def clear(candidate):
        if col_mask is not None:
            for dx, dy in samples:
                point = (round(candidate.x) + dx, round(candidate.y) + dy)
                if not col_mask.get_rect().collidepoint(point) or _is_solid_pixel(col_mask.get_at(point)):
                    return False
        for vehicle in obstacles:
            if not getattr(vehicle, "is_alive", True):
                continue
            local = (candidate - pygame.Vector2(vehicle.pos)).rotate(-getattr(vehicle, "angle", 0))
            dx = max(abs(local.x) - 46, 0)
            dy = max(abs(local.y) - 22, 0)
            if dx * dx + dy * dy < radius * radius:
                return False
        return all(candidate.distance_squared_to(pos) >= (radius * 2) ** 2
                   for pos in avoid_positions)

    return next((pygame.Vector2(car.pos) + offset for offset in offsets
                 if clear(pygame.Vector2(car.pos) + offset)), None)


def handle_car_logic(atom, car, in_car, col_mask=None, other_cars=()):
    """Handle entering and leaving the car with the F key."""
    if not in_car and atom.pos.distance_to(car.pos) < 100:
        return True # The player enters the car.
    elif in_car:
        exit_position = _safe_car_exit_position(
            atom, car, col_mask=col_mask, other_cars=other_cars
        )
        if exit_position is None:
            return True
        atom.pos.update(exit_position)
        atom.is_moving = False
        return False # The player leaves the car.
    return in_car


_GARAGE_VEHICLE_IMAGE_CACHE = {}
_GARAGE_VEHICLE_NAMES = {
    "sport": "Tornado Special",
    "stolen-sedan": "NTK-2107 Classic (Zhiguli)",
    "stolen-police": "Tornado 2025 Police",
    "pursuit": "Tornado 2025 Police",
    "sedan": "NTK-2107 Classic",
    "heavy": "Heavy Vehicle",
}


def _garage_vehicle_image(vehicle_class):
    vehicle_class = str(vehicle_class or "sport")
    if vehicle_class in _GARAGE_VEHICLE_IMAGE_CACHE:
        return _GARAGE_VEHICLE_IMAGE_CACHE[vehicle_class]
    if vehicle_class in ("stolen-police", "pursuit"):
        image = traffic.get_police_car_image()
    elif vehicle_class in ("stolen-sedan", "sedan"):
        image = traffic.get_traffic_car_image()
    else:
        try:
            image = pygame.transform.scale(
                load_image("cars/tornado/tornado_special.png", alpha=True),
                (96, 48),
            )
        except (pygame.error, OSError):
            image = pygame.Surface((96, 48), pygame.SRCALPHA)
            image.fill((0, 0, 255, 255))
    _GARAGE_VEHICLE_IMAGE_CACHE[vehicle_class] = image
    return image


def _garage_vehicle_name(vehicle):
    vehicle_class = str(vehicle.get("vehicle_class", "sport"))
    return (
        vehicle.get("model_name")
        or _GARAGE_VEHICLE_NAMES.get(vehicle_class)
        or vehicle.get("name")
        or "Vehicle"
    )


def _garage_key_action(event, keyboard):
    if event.key == pygame.K_LEFT or keyboard.matches(event, pygame.K_a):
        return "previous_vehicle"
    if event.key == pygame.K_RIGHT or keyboard.matches(event, pygame.K_d):
        return "next_vehicle"
    if event.key == pygame.K_UP or keyboard.matches(event, pygame.K_w):
        return "engine_upgrade"
    if event.key == pygame.K_DOWN or keyboard.matches(event, pygame.K_s):
        return "wheel_upgrade"
    if keyboard.matches(event, pygame.K_u):
        return "engine_upgrade"
    if keyboard.matches(event, pygame.K_i) or keyboard.matches(event, pygame.K_r):
        return "wheel_upgrade"
    return None


def _find_safe_spawn(collision_mask, preferred, *, house=False, radius=32):
    """Find the nearest walkable pixel around a preferred house/city spawn."""
    if collision_mask is None:
        return pygame.Vector2(preferred)
    origin_x, origin_y = round(preferred[0]), round(preferred[1])

    def walkable(x, y):
        if not collision_mask.get_rect().collidepoint(x, y):
            return False
        red, green, blue = collision_mask.get_at((x, y))[:3]
        if house:
            return (red, green, blue) != (0, 0, 0)
        return not (red > 200 and green < 50 and blue < 50)

    if walkable(origin_x, origin_y):
        return pygame.Vector2(origin_x, origin_y)

    for distance in range(1, max(1, int(radius)) + 1):
        candidates = set()
        for offset in range(-distance, distance + 1):
            candidates.add((origin_x + offset, origin_y - distance))
            candidates.add((origin_x + offset, origin_y + distance))
            candidates.add((origin_x - distance, origin_y + offset))
            candidates.add((origin_x + distance, origin_y + offset))
        for x, y in sorted(
            candidates,
            key=lambda point: (point[0] - origin_x) ** 2 + (point[1] - origin_y) ** 2,
        ):
            if walkable(x, y):
                return pygame.Vector2(x, y)
    return None


def _safe_house_spawn(house_collision, preferred=HOUSE_ENTRY_SPOT):
    return _find_safe_spawn(house_collision, preferred, house=True)


def _safe_city_spawn(col_mask, preferred=CITY_START_POSITION):
    return _find_safe_spawn(col_mask, preferred)


def _near_house_entry(position):
    return pygame.Vector2(position).distance_squared_to(HOUSE_POS) < _constants.HOUSE_ENTRY_RADIUS ** 2


def check_house_exit(atom_h, house_info):
    px, py = int(atom_h.pos.x), int(atom_h.pos.y)
    if not house_info.get_rect().collidepoint(px, py):
        return False
    return house_info.get_at((px, py))[:3] == (153, 229, 80)


def handle_surface_footsteps(keys, in_car, game_state, pos, col_mask, sounds, channel):
    # Play footsteps only while moving on foot.
    is_moving = any(keys[k] for k in [
        pygame.K_w, pygame.K_a, pygame.K_s, pygame.K_d,
        pygame.K_UP, pygame.K_LEFT, pygame.K_DOWN, pygame.K_RIGHT,
    ])

    if not is_moving or in_car:
        channel.stop()
        return

    target_sound = None

    if game_state == "HOUSE":
        target_sound = sounds['house']  # Use the wood footsteps sound.

    elif game_state == "CITY":
        if col_mask is not None:
            mask_x, mask_y = int(pos.x), int(pos.y)
            if col_mask.get_rect().collidepoint(mask_x, mask_y):
                color = col_mask.get_at((mask_x, mask_y))[:3]
            else:
                color = None
        else:
            color = None

        if color is not None:
            if color == (255, 242, 0):  # Yellow represents asphalt.
                target_sound = sounds['asphalt']
            elif color == (185, 122, 87):  # Brown represents dirt.
                target_sound = sounds['dirt']
            elif color == (27, 56, 0):  # Green represents grass.
                target_sound = sounds['grass']
            else:
                target_sound = sounds['asphalt']  # Use the default asphalt sound.
        else:
            target_sound = sounds['asphalt']

    # Play the selected sound if the channel is idle.
    if target_sound and not channel.get_busy():
        channel.play(target_sound)


def update_combat_system(
    frame_scale, fleeing_drivers, hostile_officers, npc_cars, projectiles,
    atom, car, in_car, col_mask, wanted, honor_and_respect,
    shot_sound=None, vehicle_obstacles=(), shot_noise=None, witnesses=(),
    scanner_visible=None,
):
    """Update all combat-related entities and handle projectile collisions."""
    for driver in fleeing_drivers:
        driver.update(col_mask, frame_scale, vehicle_obstacles)
    fleeing_drivers[:] = [
        driver for driver in fleeing_drivers
        if driver.is_alive or driver.death_timer > 0.0
    ]

    player_position = car.pos if in_car else atom.pos
    officer_dt = frame_scale / 60.0
    for officer in hostile_officers:
        officer.update(
            officer_dt,
            player_position,
            col_mask,
            pursue=bool(wanted.level),
            vehicles=vehicle_obstacles,
            player_in_car=in_car,
            player_car=car if in_car else None,
        )
    for npc in npc_cars:
        if getattr(npc, "is_police", False):
            npc.fire_cooldown = max(0.0, npc.fire_cooldown - frame_scale)

    police_visible = any(
        getattr(npc, "is_police", False)
        and getattr(npc, "is_alive", True)
        and npc.pos.distance_to(player_position) < 1200
        and _has_clear_line_of_sight(player_position, npc.pos, col_mask)
        for npc in npc_cars
    ) or any(
        officer.pos.distance_to(player_position) < 1200
        and _has_clear_line_of_sight(player_position, officer.pos, col_mask)
        for officer in hostile_officers
    )
    if shot_noise is not None:
        noise_position, noise_radius = shot_noise
        noise_position = pygame.Vector2(noise_position)
        heard_by_witness = any(
            getattr(witness, "is_alive", True)
            and getattr(witness, "pos", None) is not None
            and witness.pos.distance_to(noise_position) <= noise_radius
            for witness in (*npc_cars, *hostile_officers, *witnesses)
        )
        if heard_by_witness:
            wanted.raise_level(3, reason="shooting")
    if in_car:
        wanted.report_speeding(abs(car.speed) * 8.0, witnessed=police_visible)
    wanted.update(frame_scale, visible_police=police_visible, scanner_visible=scanner_visible)

    if wanted.level:
        target_position = player_position
        for police in npc_cars:
            if (
                not getattr(police, "is_police", False)
                or getattr(police, "is_uwst", False)
                or not getattr(police, "is_alive", True)
                or police.pos.distance_to(target_position) > 650
                or police.fire_cooldown > 0
            ):
                continue
            projectile = create_projectile(
                police.pos,
                target_position,
                "police",
                speed=15.0,
                damage=12.0,
            )
            if projectile is not None:
                projectiles.append(projectile)
                _play_shot_sound(shot_sound)
                police.fire_cooldown = 75.0

        for officer in hostile_officers:
            dist = officer.pos.distance_to(target_position)
            if (
                not getattr(officer, "is_alive", True)
                or getattr(officer, "is_reloading", False)
                or officer.fire_cooldown > 0
                or dist > 650
                or (col_mask is not None and not _has_clear_line_of_sight(officer.pos, target_position, col_mask))
            ):
                continue
            if hasattr(officer, "wants_to_fire") and not officer.wants_to_fire:
                continue
            projectile = create_projectile(
                officer.pos,
                target_position,
                "police",
                speed=getattr(officer, "WEAPON_PROJECTILE_SPEED", PLAYER_PROJECTILE_SPEED),
                damage=getattr(officer, "WEAPON_DAMAGE", WeaponWheel.WEAPON_STATS["pistol"]["damage"]),
                texture=_player_projectile_texture(),
            )
            if projectile is not None:
                projectiles.append(projectile)
                _play_shot_sound(shot_sound)
                if hasattr(officer, "register_shot"):
                    officer.register_shot()
                else:
                    officer.fire_cooldown = getattr(
                        officer, "WEAPON_FIRE_DELAY", WeaponWheel.WEAPON_STATS["pistol"]["fire_delay"]
                    )

    remaining_projectiles = []
    for projectile in projectiles:
        old_position = pygame.Vector2(projectile.position)
        if not projectile.update(frame_scale):
            continue
        if projectile_hits_wall(old_position, projectile.position, col_mask):
            continue

        if projectile.owner == "player":
            hit_car = next(
                (
                    npc for npc in npc_cars
                    if getattr(npc, "is_alive", True)
                    and npc.pos.distance_squared_to(projectile.position) < 38**2
                ),
                None,
            )
            if hit_car is not None:
                hit_position = pygame.Vector2(hit_car.pos)
                hit_police = getattr(hit_car, "is_police", False)
                hit_car.take_damage(projectile.damage)
                wanted.raise_level(3, reason="assault")
                if not hit_car.is_alive:
                    if hit_police:
                        hostile_officers.append(
                            HostileOfficer(hit_position + pygame.Vector2(35, 0))
                        )
                        honor_and_respect.change(honor=-12, respect=-7)
                    else:
                        fleeing_drivers.append(FleeingDriver(hit_position, atom.pos))
                        honor_and_respect.change(honor=-10, respect=-6)
                continue

            hit_officer = next(
                (
                    officer for officer in hostile_officers
                    if officer.is_alive
                    and officer.pos.distance_squared_to(projectile.position) < 22**2
                ),
                None,
            )
            if hit_officer is not None:
                hit_officer.take_damage(
                    projectile.damage,
                    impact_vector=projectile.position - old_position,
                )
                wanted.raise_level(3, reason="assault")
                continue

            hit_driver = next(
                (
                    driver for driver in fleeing_drivers
                    if driver.is_alive
                    and driver.pos.distance_squared_to(projectile.position) < 18**2
                ),
                None,
            )
            if hit_driver is not None:
                hit_driver.take_damage(
                    projectile.damage,
                    impact_vector=projectile.position - old_position,
                )
                honor_and_respect.change(honor=-25, respect=-20)
                wanted.raise_level(3, reason="assault")
                continue
        elif in_car:
            if car.pos.distance_squared_to(projectile.position) < 42**2:
                car.health = max(0, car.health - projectile.damage)
                if car.health == 0:
                    car.is_broken = True
                continue
        elif atom.pos.distance_squared_to(projectile.position) < 20**2:
            atom.take_damage(projectile.damage)
            continue

        remaining_projectiles.append(projectile)
    projectiles[:] = remaining_projectiles
    hostile_officers[:] = [officer for officer in hostile_officers if officer.is_alive]


def save_session_statistics(money, total_earned, total_spent, game_time, collected_treasures,
                            personal_records, honor_and_respect):
    """Save the last session statistics."""
    save_statistics({
        "money": money,
        "earned": total_earned,
        "spent": total_spent,
        "time": f"{int(game_time / 60):02d}:{int(game_time % 60):02d}",
        "treasures": len(collected_treasures),
        "max_speed_kmh": personal_records["max_speed_kmh"],
        "longest_drift_m": personal_records["longest_drift_m"],
        "distance_without_crash_m": personal_records["distance_without_crash_m"],
        "honor": honor_and_respect.honor,
        "respect": honor_and_respect.respect,
    })


def build_game_state_data(game_state, atom, atom_h, car, weapons, wanted,
                          honor_and_respect, money, total_earned, total_spent, game_time,
                          collected_treasures, distance_since_crash, current_drift_distance,
                          survival=None, garage_cars=None, shop_income_day=0,
                          quest_state=None, night_delivery_state=None):
    """Build the serializable state shared by manual and automatic saves."""
    data = {
        "game_state": game_state,
        "player": {
            "x": atom.pos.x,
            "y": atom.pos.y,
            "angle": atom.angle,
        },
        "hero_health": atom.health,
        "hunger": survival.hunger if survival is not None else 100.0,
        "survival_minute_progress": (
            survival.minutes_into_hour if survival is not None else game_time % 60
        ),
        "ammo": weapons.ammo,
        "reserve_ammo": weapons.reserve_ammo,
        "ammo_by_weapon": dict(weapons.ammo_by_weapon),
        "reserve_ammo_by_weapon": dict(weapons.reserve_ammo_by_weapon),
        "weapon": weapons.selected,
        "carried_firearms": list(getattr(weapons, "carried_firearms", [])),
        "weapon_pickups": sorted(getattr(weapons, "weapon_pickups", set())),
        "carried_knife": bool(getattr(weapons, "carried_knife", False)),
        "home_storage": list(getattr(weapons, "home_storage", [])),
        "car_storage": dict(getattr(weapons, "car_storage", {})),
        "carrying_out": list(getattr(weapons, "carrying_out", [])),
        "honor": honor_and_respect.honor,
        "respect": honor_and_respect.respect,
        "wanted_level": wanted.level,
        "wanted_escape_timer": wanted.escape_timer,
        "wanted_scanner_alert": getattr(wanted, "scanner_alert_enabled", False),
        "wanted_fines": getattr(wanted, "fines", 0),
        "house_player": {
            "x": atom_h.pos.x,
            "y": atom_h.pos.y,
            "angle": atom_h.angle,
        },
        "car": {
            "x": car.pos.x,
            "y": car.pos.y,
            "angle": car.angle,
            "speed": car.speed,
            "health": car.health,
            "is_broken": car.is_broken,
            "vehicle_class": getattr(car, "vehicle_class", "sport"),
            "engine_upgrade": int(getattr(car, "engine_upgrade", 0)),
            "wheel_upgrade": int(getattr(car, "wheel_upgrade", 0)),
        },
        "garage_cars": list(garage_cars or []),
        "money": money,
        "earned": total_earned,
        "spent": total_spent,
        "game_time": game_time,
        "shop_income_day": int(shop_income_day),
        "collected_treasures": sorted(collected_treasures),
        "distance_streak": distance_since_crash,
        "drift_streak": current_drift_distance,
    }
    if quest_state is not None:
        data["quests"] = quest_state
    if night_delivery_state is not None:
        data["night_delivery"] = night_delivery_state
    policy = getattr(wanted, "traffic_patrol_policy", None)
    if policy is not None:
        data.update(policy.to_save_data())
    news = getattr(wanted, "city_news", None)
    if news is not None:
        data["city_news"] = news.to_save_data()
    return data


def save_game_state(game_state, atom, atom_h, car, weapons, wanted,
                    honor_and_respect, money, total_earned, total_spent, game_time,
                    collected_treasures, distance_since_crash, current_drift_distance,
                    survival=None, garage_cars=None, shop_income_day=0,
                    quest_state=None, night_delivery_state=None):
    """Persist the current open-world state."""
    save_game_save(build_game_state_data(
        game_state, atom, atom_h, car, weapons, wanted, honor_and_respect,
        money, total_earned, total_spent, game_time, collected_treasures,
        distance_since_crash, current_drift_distance, survival, garage_cars, shop_income_day,
        quest_state=quest_state, night_delivery_state=night_delivery_state,
    ))


def handle_car_audio(car, in_car, sounds, e_chan, c_chan):
    if getattr(car, 'just_hit', False):
        crash_sound = sounds.get('crash')
        if crash_sound is not None:
            c_chan.play(crash_sound)
        car.just_hit = False

    if not in_car:
        e_chan.stop()
        car._audio_gear = None
        return

    # 1. Engine audio.
    gear = max(1, min(5, int(getattr(car, "current_gear", 1))))
    gear_sounds = sounds.get("engine_gears", {})
    engine_sound = gear_sounds.get(gear, sounds["engine"])
    if not e_chan.get_busy() or getattr(car, "_audio_gear", None) != gear:
        e_chan.play(engine_sound, loops=-1)
        car._audio_gear = gear

    # Adjust volume based on speed.
    vol = min(0.6, 0.2 + (abs(car.speed) / 20.0))
    e_chan.set_volume(vol)

def play_car_horn(sounds, channel) -> None:
    horn = sounds.get("beep")
    if horn is not None:
        channel.play(horn)


def get_ambient_color(game_time_minutes):
    """
    game_time_minutes: Time in minutes, from 0 to 1440.
    Return a cinematic (red, green, blue, alpha) time-of-day grading overlay.
    """
    h = (game_time_minutes / 60.0) % 24.0

    # Deep night (21:30–05:00): rich twilight indigo so headlights & flashes pop.
    if h >= 21.5 or h < 5.0:
        return 14, 18, 46, 152
    # Sunrise / early morning (05:00–08:30): indigo -> warm peach-gold -> clear.
    if 5.0 <= h < 7.0:
        t = (h - 5.0) / 2.0
        s = t * t * (3 - 2 * t)
        return (
            round(14 + (215 - 14) * s),
            round(18 + (132 - 18) * s),
            round(46 + (68 - 46) * s),
            round(152 - 122 * s),
        )
    if 7.0 <= h < 8.5:
        t = (h - 7.0) / 1.5
        s = t * t * (3 - 2 * t)
        return 215, 132, 68, round(30 * (1.0 - s))
    # Clear sunny day (08:30–16:30): very subtle crisp daylight warmth.
    if 8.5 <= h < 16.5:
        return 255, 232, 196, 8
    # Golden hour / sunset (16:30–19:30): signature warm GTA V/VI amber wash.
    if 16.5 <= h < 19.0:
        t = (h - 16.5) / 2.5
        s = t * t * (3 - 2 * t)
        return 232, 124, 44, round(8 + 38 * s)
    # Dusk into night (19:00–21:30): warm sunset -> deep twilight indigo.
    t = (h - 19.0) / 2.5
    s = t * t * (3 - 2 * t)
    return (
        round(232 + (14 - 232) * s),
        round(124 + (18 - 124) * s),
        round(44 + (46 - 44) * s),
        round(46 + (152 - 46) * s),
    )


WEATHER_LABELS = {
    "English": {"clear": "Clear", "rain": "Rain", "fog": "Fog", "snow": "Snow", "ice": "Black ice"},
    "Українська": {"clear": "Ясно", "rain": "Дощ", "fog": "Туман", "snow": "Сніг", "ice": "Ожеледь"},
    "Русский": {"clear": "Ясно", "rain": "Дождь", "fog": "Туман", "snow": "Снег", "ice": "Гололёд"},
    "Español": {"clear": "Despejado", "rain": "Lluvia", "fog": "Niebla", "snow": "Nieve", "ice": "Hielo"},
    "Deutsch": {"clear": "Klar", "rain": "Regen", "fog": "Nebel", "snow": "Schnee", "ice": "Glatteis"},
    "Français": {"clear": "Clair", "rain": "Pluie", "fog": "Brouillard", "snow": "Neige", "ice": "Verglas"},
}


class WeatherSystem:
    """Provide seasonal weather, visual effects, and driving modifiers."""

    CHANGE_INTERVAL = 300.0

    def __init__(self, current_date: date | None = None, rng=None):
        self.current_date = current_date or date.today()
        self.rng = rng or random.Random()
        self.timer = 0.0
        self.weather = self._choose_weather()
        self._rain_drops = [
            {
                "x": self.rng.uniform(0, WIDTH),
                "y": self.rng.uniform(0, HEIGHT),
                "length": self.rng.uniform(10, 24),
                "speed": self.rng.uniform(520, 820),
                "alpha": self.rng.randint(70, 145),
                "width": self.rng.choice((1, 1, 1, 2)),
            }
            for _ in range(230)
        ]
        self._rain_splashes: list[tuple[float, float, float]] = []
        self._flakes = [
            (self.rng.randrange(WIDTH), self.rng.randrange(HEIGHT), self.rng.randrange(2, 5))
            for _ in range(110)
        ]

    @property
    def is_winter(self) -> bool:
        return self.current_date.month in (12, 1, 2)

    @property
    def grip_multiplier(self) -> float:
        return (
            0.48 if self.weather == "ice"
            else 0.68 if self.weather == "rain"
            else 0.82 if self.weather == "snow"
            else 1.0
        )

    def _choose_weather(self) -> str:
        if self.is_winter:
            return self.rng.choice(("snow", "ice"))
        return self.rng.choices(("clear", "rain", "fog"), weights=(5, 3, 2), k=1)[0]

    def update(self, frame_scale: float) -> None:
        seconds = max(0.0, frame_scale) / 60.0
        self.timer += seconds
        if self.weather == "rain":
            width, height = WIDTH, HEIGHT
            for drop in self._rain_drops:
                drop["x"] += 35.0 * seconds
                drop["y"] += drop["speed"] * seconds
                if drop["y"] - drop["length"] > height or drop["x"] > width + 30:
                    drop["x"] = self.rng.uniform(-40, width)
                    drop["y"] = self.rng.uniform(-height * 0.35, -10)
            self._rain_splashes = [
                (x, y + 6.0 * seconds, life - seconds)
                for x, y, life in self._rain_splashes
                if life > seconds
            ]
            for drop in self._rain_drops:
                if drop["y"] >= height and self.rng.random() < 0.018:
                    self._rain_splashes.append(
                        (drop["x"], height - self.rng.uniform(2, 10), 0.18)
                    )
        if self.timer >= self.CHANGE_INTERVAL:
            self.timer = 0.0
            self.weather = self._choose_weather()

    def label(self, language: str) -> str:
        return WEATHER_LABELS.get(language, WEATHER_LABELS["English"]).get(
            self.weather, self.weather.title()
        )

    def draw(self, screen) -> None:
        width, height = screen.get_size()
        if self.weather == "rain":
            overlay = pygame.Surface((width, height), pygame.SRCALPHA)
            for drop in self._rain_drops:
                start = (round(drop["x"]), round(drop["y"]))
                end = (round(drop["x"] - 8), round(drop["y"] - drop["length"]))
                pygame.draw.line(
                    overlay,
                    (150, 190, 225, drop["alpha"]),
                    start,
                    end,
                    drop["width"],
                )
            for x, y, life in self._rain_splashes:
                radius = max(1, round(5 * (1.0 - life / 0.18)))
                pygame.draw.arc(
                    overlay,
                    (180, 210, 235, round(130 * life / 0.18)),
                    pygame.Rect(round(x - radius), round(y - radius / 2), radius * 2, radius),
                    math.pi,
                    math.tau,
                    1,
                )
            screen.blit(overlay, (0, 0))
        elif self.weather == "fog":
            overlay = pygame.Surface((width, height), pygame.SRCALPHA)
            overlay.fill((190, 195, 205, 72))
            screen.blit(overlay, (0, 0))
        elif self.weather == "snow":
            overlay = pygame.Surface((width, height), pygame.SRCALPHA)
            for index, (x, y, radius) in enumerate(self._flakes):
                draw_x = (x + int(self.timer * (12 + index % 8))) % width
                draw_y = (y + int(self.timer * (28 + index % 12))) % height
                pygame.draw.circle(overlay, (245, 245, 255, 190), (draw_x, draw_y), radius)
            screen.blit(overlay, (0, 0))
        elif self.weather == "ice":
            overlay = pygame.Surface((width, height), pygame.SRCALPHA)
            overlay.fill((170, 195, 220, 38))
            screen.blit(overlay, (0, 0))


def fade_screen(screen, fade_out, duration=0.8):
    frame = screen.copy()
    overlay = pygame.Surface(screen.get_size())
    overlay.fill((0, 0, 0))
    clock = pygame.time.Clock()
    elapsed = 0.0
    while elapsed < duration:
        elapsed = min(duration, elapsed + clock.tick(60) / 1000)
        progress = elapsed / duration
        alpha = round(255 * (progress if fade_out else 1 - progress))
        screen.blit(frame, (0, 0))
        overlay.set_alpha(alpha)
        screen.blit(overlay, (0, 0))
        pygame.display.flip()
        pygame.event.pump()
def draw_car_smoke(screen, car, off_x, off_y):
    """Draw the car smoke particles using the camera offset."""
    # Use a temporary surface for alpha blending.
    smoke_surf = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)

    for p in car.smoke_particles:
        x, y, r, alpha, _vy, _life = p

        # Convert world coordinates to screen coordinates.
        screen_x = int(x + off_x)
        screen_y = int(y + off_y)

        # Skip particles that are outside the screen.
        if -r < screen_x < WIDTH + r and -r < screen_y < HEIGHT + r:
            # Choose gray or black smoke based on the car condition.
            # Particle values: x, y, radius, alpha, vertical speed, lifetime.
            # The particle does not store its color.
            # Select the color here based on the car health.

            # Use gray by default for a simple smoke effect.
            color_val = 150
            if car.health < car.max_health * 0.2:
                color_val = 50 # Use black smoke when the car is badly damaged.

            # Draw the particle on the temporary surface.
            pygame.draw.circle(smoke_surf, (color_val, color_val, color_val, int(alpha)), (screen_x, screen_y), int(r))

    # Blit the smoke surface onto the screen.
    screen.blit(smoke_surf, (0, 0))


def apply_car_upgrades(car) -> None:
    """Apply the six engine and wheel levels to a car's driving model."""
    engine_level = max(0, min(5, int(getattr(car, "engine_upgrade", 0))))
    wheel_level = max(0, min(5, int(getattr(car, "wheel_upgrade", 0))))
    car.max_speed = 16.25 + engine_level * 0.8
    car.accel = 0.09 + engine_level * 0.012
    car.handling = 0.82 + wheel_level * 0.025
    car.friction = 0.04 + wheel_level * 0.004


# 1. Phone settings storage.
def get_phone_settings():
    from settings_manager import PHONE_SETTINGS_PATH

    default_settings = {
        "bg_idx": 0,
        "case_idx": 0,
        "owner": "Atom"
    }
    try:
        values = json.loads(PHONE_SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        try:
            values = json.loads(
                (_ASSET_ROOT / "phone_settings.json").read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError):
            values = default_settings
    if not isinstance(values, dict):
        values = default_settings
    try:
        bg_idx = int(values.get("bg_idx", 0))
    except (TypeError, ValueError):
        bg_idx = 0
    try:
        case_idx = int(values.get("case_idx", 0))
    except (TypeError, ValueError):
        case_idx = 0
    return {
        "bg_idx": max(0, min(len(BG_PALETTE) - 1, bg_idx)),
        "case_idx": max(0, min(len(CASE_PALETTE) - 1, case_idx)),
        "owner": str(values.get("owner", "Atom")),
    }


def save_phone_settings(settings):
    from settings_manager import PHONE_SETTINGS_PATH

    try:
        bg_idx = int(settings.get("bg_idx", 0))
    except (TypeError, ValueError):
        bg_idx = 0
    try:
        case_idx = int(settings.get("case_idx", 0))
    except (TypeError, ValueError):
        case_idx = 0
    normalized = {
        "bg_idx": max(0, min(len(BG_PALETTE) - 1, bg_idx)),
        "case_idx": max(0, min(len(CASE_PALETTE) - 1, case_idx)),
        "owner": str(settings.get("owner", "Atom")),
    }
    temporary_path = PHONE_SETTINGS_PATH.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(normalized, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(PHONE_SETTINGS_PATH)


# 2. Color palettes.
BG_PALETTE = [(10, 10, 30), (60, 20, 20), (20, 60, 20), (40, 40, 40), (100, 50, 10)]
CASE_PALETTE = [(30, 30, 30), (200, 200, 200), (0, 120, 255), (255, 215, 0), (255, 0, 100)]


# 3. Phone rendering.
PHONE_TRANSLATIONS = {
    "English": {
        "bank": "Triple1 Bank", "history": "Recent transactions:",
        "start": "Starting balance", "guard": "By the guard", "bridge": "By the bridge",
        "repair": "Repair", "bribe": "Police bribe", "nightstand": "Nightstand", "sofa": "On the sofa",
        "settings_app": "Settings", "weather_app": "Weather", "weather_unknown": "No data",
        "phone_settings": "Phone settings", "phone_color": "Phone color",
        "choose_color": "Press 1–5 to choose", "colors": ["Black", "Silver", "Blue", "Gold", "Pink"],
    },
    "Українська": {
        "bank": "Банк Triple1", "history": "Останні транзакції:",
        "start": "Стартовий баланс", "guard": "Біля охоронця", "bridge": "Коло мосту",
        "repair": "Ремонт", "bribe": "Хабар поліції", "nightstand": "Тумбочка", "sofa": "На дивані",
        "settings_app": "Налаштування", "weather_app": "Погода", "weather_unknown": "Немає даних",
        "phone_settings": "Налаштування телефона", "phone_color": "Колір телефона",
        "choose_color": "Натисни 1–5, щоб вибрати", "colors": ["Чорний", "Сріблястий", "Синій", "Золотий", "Рожевий"],
    },
    "Русский": {
        "bank": "Банк Triple1", "history": "Последние транзакции:",
        "start": "Стартовый баланс", "guard": "У охранника", "bridge": "У моста",
        "repair": "Ремонт", "bribe": "Взятка полиции", "nightstand": "Тумбочка", "sofa": "На диване",
        "settings_app": "Настройки", "weather_app": "Погода", "weather_unknown": "Нет данных",
        "phone_settings": "Настройки телефона", "phone_color": "Цвет телефона",
        "choose_color": "Нажми 1–5 для выбора", "colors": ["Чёрный", "Серебристый", "Синий", "Золотой", "Розовый"],
    },
    "Español": {
        "bank": "Banco Triple1", "history": "Transacciones recientes:",
        "start": "Saldo inicial", "guard": "Junto al guardia", "bridge": "Junto al puente",
        "repair": "Reparación", "bribe": "Soborno policial", "nightstand": "Mesita de noche", "sofa": "En el sofá",
        "settings_app": "Ajustes", "weather_app": "Clima", "weather_unknown": "Sin datos",
        "phone_settings": "Ajustes del teléfono", "phone_color": "Color del teléfono",
        "choose_color": "Pulsa 1–5 para elegir", "colors": ["Negro", "Plateado", "Azul", "Dorado", "Rosa"],
    },
    "Deutsch": {
        "bank": "Triple1 Bank", "history": "Letzte Transaktionen:",
        "start": "Anfangsguthaben", "guard": "Beim Wachmann", "bridge": "Bei der Brücke",
        "repair": "Reparatur", "bribe": "Polizei-Bestechung", "nightstand": "Nachttisch", "sofa": "Auf dem Sofa",
        "settings_app": "Einstellungen", "weather_app": "Wetter", "weather_unknown": "Keine Daten",
        "phone_settings": "Telefoneinstellungen", "phone_color": "Telefonfarbe",
        "choose_color": "1–5 zum Auswählen", "colors": ["Schwarz", "Silber", "Blau", "Gold", "Pink"],
    },
    "Français": {
        "bank": "Banque Triple1", "history": "Transactions récentes :",
        "start": "Solde initial", "guard": "Près du garde", "bridge": "Près du pont",
        "repair": "Réparation", "bribe": "Pot-de-vin policier", "nightstand": "Table de chevet", "sofa": "Sur le canapé",
        "settings_app": "Réglages", "weather_app": "Météo", "weather_unknown": "Aucune donnée",
        "phone_settings": "Réglages du téléphone", "phone_color": "Couleur du téléphone",
        "choose_color": "Appuie sur 1–5", "colors": ["Noir", "Argent", "Bleu", "Or", "Rose"],
    },
}


def draw_mobile_phone(screen, money, game_time, font_small, current_app, phone_settings,
                      phone_y_offset, money_history, language="English",
                      weather_label=""):
    width, height = screen.get_size()
    labels = PHONE_TRANSLATIONS.get(language, PHONE_TRANSLATIONS["English"])
    p_w, p_h = 220, 400

    # Calculate the phone position; p_y changes during the slide animation.
    p_x = 20
    p_y = height - p_h - 20 + phone_y_offset

    # 1. Phone body and display.
    case_col = CASE_PALETTE[phone_settings["case_idx"]]
    pygame.draw.rect(screen, case_col, (p_x, p_y, p_w, p_h), border_radius=25)

    # Keep the display aligned with p_y.
    display_rect = pygame.Rect(p_x + 10, p_y + 10, p_w - 20, p_h - 20)
    pygame.draw.rect(screen, BG_PALETTE[phone_settings["bg_idx"]], display_rect, border_radius=15)

    # 2. Status bar (battery and signal).
    signal_bars = 4 if 480 < game_time < 1200 else 2
    for i in range(4):
        bar_h = 5 + (i * 3)
        color = (255, 255, 255) if i < signal_bars else (80, 80, 80)
        # Position these elements relative to display_rect.y, including the offset.
        pygame.draw.rect(screen, color, (display_rect.x + 10 + (i * 5), display_rect.y + 12, 3, bar_h))

    # Battery indicator.
    pygame.draw.rect(screen, (255, 255, 255), (display_rect.right - 35, display_rect.y + 7, 25, 12), 1)
    bat_color = (0, 255, 0) if signal_bars > 2 else (255, 50, 50)
    pygame.draw.rect(screen, bat_color, (display_rect.right - 33, display_rect.y + 9, 18, 8))

    # 3. Apps.
    if current_app == 0:
        icon_x, icon_y = display_rect.x + 20, display_rect.y + 50
        pygame.draw.rect(screen, (80, 80, 120), (icon_x, icon_y, 45, 45), border_radius=10)
        screen.blit(font_small.render("1", True, (255, 255, 255)), (icon_x + 15, icon_y + 10))
        name_surf = _cached_ui_font(None, 12, bold=True).render("Triple1", True, (220, 220, 220))
        screen.blit(name_surf, (icon_x, icon_y + 50))

        settings_x = display_rect.x + 95
        pygame.draw.rect(screen, (55, 105, 100), (settings_x, icon_y, 45, 45), border_radius=10)
        screen.blit(font_small.render("2", True, (255, 255, 255)), (settings_x + 15, icon_y + 10))
        settings_name = _cached_ui_font(None, 11, bold=True).render(
            labels["settings_app"], True, (220, 220, 220)
        )
        screen.blit(settings_name, (settings_x, icon_y + 50))

        weather_x = display_rect.x + 20
        weather_y = icon_y + 95
        pygame.draw.rect(screen, (45, 115, 165), (weather_x, weather_y, 45, 45), border_radius=10)
        screen.blit(font_small.render("3", True, (255, 255, 255)), (weather_x + 15, weather_y + 10))
        weather_name = _cached_ui_font(None, 11, bold=True).render(
            labels["weather_app"], True, (220, 220, 220)
        )
        screen.blit(weather_name, (weather_x, weather_y + 50))
        internet_x = display_rect.x + 95
        pygame.draw.rect(screen, (34, 105, 157), (internet_x, weather_y, 45, 45), border_radius=10)
        screen.blit(font_small.render("4", True, (255, 255, 255)), (internet_x + 15, weather_y + 10))
        internet_name = _cached_ui_font(None, 11, bold=True).render(
            city_web_text("internet", language), True, (220, 220, 220)
        )
        screen.blit(internet_name, (internet_x, weather_y + 50))

    elif current_app == 1:
        # Position all text relative to display_rect.y.
        bank_label = font_small.render(labels["bank"], True, (255, 215, 0))
        screen.blit(bank_label, (display_rect.x + 15, display_rect.y + 40))
        _ui_polish.draw_accent_rule(
            screen, display_rect.x + 15,
            display_rect.y + 43 + bank_label.get_height(),
            min(120, bank_label.get_width() + 8), height=2,
        )

        balance_surf = font_small.render(f"{money} ₭", True, (0, 255, 0))
        screen.blit(balance_surf, (display_rect.x + 15, display_rect.y + 75))

        # Transaction history.
        # Important: calculate y_hist relative to display_rect.y.
        y_hist = display_rect.y + 130
        history_title = _cached_ui_font(None, 12, bold=True).render(labels["history"], True, (150, 150, 150))
        screen.blit(history_title, (display_rect.x + 15, y_hist))

        for item in money_history[-3:]:
            y_hist += 25
            label = labels.get(item[1], item[1])
            txt = _cached_ui_font(None, 12).render(f"{item[0]} - {label}", True, (200, 200, 200))
            screen.blit(txt, (display_rect.x + 15, y_hist))

    elif current_app == 2:
        title = _cached_ui_font(None, 16, bold=True).render(
            labels["phone_settings"], True, (255, 255, 255)
        )
        screen.blit(title, (display_rect.x + 15, display_rect.y + 45))
        _ui_polish.draw_accent_rule(
            screen, display_rect.x + 15,
            display_rect.y + 48 + title.get_height(),
            min(150, title.get_width() + 8), height=2,
        )

        category = _cached_ui_font(None, 13, bold=True).render(
            labels["phone_color"], True, (190, 190, 190)
        )
        screen.blit(category, (display_rect.x + 15, display_rect.y + 90))

        selected_idx = phone_settings["case_idx"]
        swatch_y = display_rect.y + 125
        for idx, color in enumerate(CASE_PALETTE):
            swatch = pygame.Rect(display_rect.x + 16 + idx * 35, swatch_y, 27, 27)
            pygame.draw.rect(screen, color, swatch, border_radius=6)
            border_color = (255, 215, 0) if idx == selected_idx else (180, 180, 180)
            border_width = 3 if idx == selected_idx else 1
            pygame.draw.rect(screen, border_color, swatch, border_width, border_radius=6)
            number = _cached_ui_font(None, 11, bold=True).render(str(idx + 1), True, (235, 235, 235))
            screen.blit(number, (swatch.x + 10, swatch.bottom + 5))

        selected_name = _cached_ui_font(None, 14, bold=True).render(
            labels["colors"][selected_idx], True, (255, 255, 255)
        )
        screen.blit(selected_name, (display_rect.x + 15, display_rect.y + 175))

    elif current_app == 3:
        title = _cached_ui_font(None, 16, bold=True).render(
            labels["weather_app"], True, (135, 205, 255)
        )
        screen.blit(title, (display_rect.x + 15, display_rect.y + 45))
        _ui_polish.draw_accent_rule(
            screen, display_rect.x + 15,
            display_rect.y + 48 + title.get_height(),
            min(150, title.get_width() + 8), height=2,
        )
        weather_text = _cached_ui_font(None, 15, bold=True).render(
            weather_label or labels["weather_unknown"], True, (240, 240, 240)
        )
        screen.blit(weather_text, (display_rect.x + 15, display_rect.y + 95))

def run_open_world(screen, settings, *, continue_game=True, tutorial_mode=False, save_data=None):
    """Run ATOF's continuous open-world game session."""
    if tutorial_mode:
        continue_game = False
    # Fade out the main-menu theme smoothly; in-game radio owns the music channel from here.
    try:
        if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
            pygame.mixer.music.fadeout(600)
        else:
            pygame.mixer.music.stop()
    except pygame.error:
        pass
    WORLD_WIDTH = _constants.WORLD_WIDTH
    WORLD_HEIGHT = _constants.WORLD_HEIGHT
    HOUSE_SLEEP_SPOT = _constants.HOUSE_SLEEP_SPOT
    traffic_timer = 0
    traffic_state = "RED"  # RED pauses route N; GREEN pauses route A1.
    frame_count = 0
    last_quest_gps_key = None
    keyboard = KeyboardState()
    # Spawn the configured traffic and police at game start.
    npc_cars = []
    traffic_respawn_timer = 0.0
    fleeing_drivers: list[FleeingDriver] = []
    ambient_pedestrians: list[AmbientPedestrian] = []
    hostile_officers: list[HostileOfficer] = []
    projectiles: list[Projectile] = []
    blood_decals: list[BloodDecal] = []
    blood_decal_layer = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
    map_scale = 4.0
    current_world_width = int(WORLD_WIDTH * map_scale)
    current_world_height = int(WORLD_HEIGHT * map_scale)
    camera = Camera2D(
        screen.get_size(),
        (current_world_width, current_world_height),
    )

    def draw_blood_decals():
        blood_decal_layer.fill((0, 0, 0, 0))
        for decal in blood_decals:
            decal.draw(blood_decal_layer, off_x, off_y)
        screen.blit(blood_decal_layer, (0, 0))

    resources = load_game_resources(
        screen.get_size(),
        (current_world_width, current_world_height),
    )
    # Load the game resources.
    target_y = 450.0
    phone_y_offset = 450.0
    game_audio = resources.audio
    phone_click_sfx = game_audio.phone_click
    current_app = 0  # 0 is the phone menu; 1–9 are apps.
    import save_system
    game_save = (save_data if save_data is not None else save_system.load_latest()) if continue_game else None
    money = game_save.get("money", 100) if game_save else 100
    total_earned = game_save.get("earned", 0) if game_save else 0
    total_spent = game_save.get("spent", 0) if game_save else 0
    money_history = [("+100", "start")] if not game_save else []
    wanted_notice = ""
    wanted_notice_until = 0.0
    shop_income_day = game_save.get("shop_income_day", 0) if game_save else 0
    # Keep track of collected treasures so they cannot be collected repeatedly.
    collected_treasures = set()
    phone_active = False  # Phone state.
    fridge_menu_open = False
    fridge_selection = 0
    fridge_stock = list(FRIDGE_STARTING_STOCK)
    phone_settings = get_phone_settings()
    weapons = (
        WeaponWheel(
            game_save.get("ammo", 7),
            game_save.get("reserve_ammo", 30),
            game_save.get("weapon", "pistol"),
            game_save.get("ammo_by_weapon"),
            game_save.get("reserve_ammo_by_weapon"),
            carried_firearms=game_save.get("carried_firearms"),
            carried_knife=game_save.get("carried_knife", False),
            home_storage=game_save.get("home_storage", []),
            car_storage=game_save.get("car_storage", {}),
            carrying_out=game_save.get("carrying_out", []),
            weapon_pickups=game_save.get("weapon_pickups", []),
        )
        if game_save
        else WeaponWheel.new_game()
    )
    weapons.bind_reload_audio(game_audio)

    # Story/quest framework foundation (no content registered by default).
    story_runtime = None
    quest_manager = None
    try:
        from story_runtime import bootstrap_story_runtime, build_story_snapshot

        story_runtime = bootstrap_story_runtime(game_save)
        quest_manager = story_runtime.quest_manager
    except Exception:
        try:
            from quests import create_default_manager

            quest_manager = create_default_manager()
            if game_save and quest_manager is not None:
                quest_manager.load_save_data(game_save.get("quests"))
        except Exception:
            quest_manager = None
            QuestContext = None  # type: ignore[assignment]
        build_story_snapshot = None  # type: ignore[assignment]

    tutorial = None
    if tutorial_mode:
        lang = SUPPORTED_LANGUAGES[settings.get("lang_idx", 1)]
        tutorial = _engine_tutorial.create_tutorial_state(lang)
    wanted = WantedLevel(
        game_save.get("wanted_level", 0) if game_save else 0,
        game_save.get("wanted_escape_timer", 0) if game_save else 0,
        game_save.get("wanted_fines", 0) if game_save else 0,
    )
    traffic_patrol_policy = TrafficPatrolPolicy.from_save_data(game_save)
    wanted.traffic_patrol_policy = traffic_patrol_policy
    city_news = CityNews(game_save.get("city_news") if game_save else None)
    wanted.city_news = city_news
    wanted.city_news_day = shop_income_day
    browser_font = _FONT_DIR / "Inter-Regular.ttf"
    city_browser = CityBrowser(browser_font if browser_font.exists() else _FONT_PATH)
    saved_delivery = game_save.get("night_delivery") if game_save else None
    if isinstance(saved_delivery, dict) and saved_delivery.get("done"):
        city_news.publish("mission", shop_income_day)
    wanted.enable_scanner_alert(
        restore_remaining=bool(game_save and game_save.get("wanted_scanner_alert"))
    )
    alert_scanned = False
    # --- Time and lighting ---
    game_time = game_save.get("game_time", 480.0) if game_save else 480.0
    weather = WeatherSystem()
    night_overlay = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    wake_overlay = pygame.Surface(screen.get_size())
    car_sfx = game_audio.car_sounds
    step_sounds = game_audio.footsteps

    def apply_audio_settings():
        configure_game_audio(settings, game_audio)
        traffic.configure_audio(settings)

    apply_audio_settings()

    engine_chan = game_audio.engine_channel
    crash_chan = game_audio.crash_channel
    foot_chan = game_audio.footstep_channel
    horn_chan = game_audio.horn_channel
    clock = pygame.time.Clock()
    frame_clock = FrameClock()
    frame_renderer = LayeredRenderer()
    languages = SUPPORTED_LANGUAGES

    assets = resources.assets
    atom_img = assets.atom
    original_nav_map = assets.original_nav_map
    world_bg = assets.world_background
    full_map_img = assets.full_map
    col_mask = assets.collision_mask
    patrol_drones = []
    house_visual = assets.house_visual
    house_collision = assets.house_collision
    house_info = assets.house_info
    gunshop_visual = assets.gunshop_visual
    gunshop_collision = assets.gunshop_collision

    show_debug = False
    game_state = "HOUSE"
    scene_manager = SceneManager(game_state)
    scene_manager.register("CITY")
    scene_manager.register("HOUSE")
    scene_manager.register("GUNSHOP")
    in_car = False

    # GAME OBJECTS
    atom = Player(*CITY_START_POSITION)
    # The starter vehicle is stored in the garage until the player takes it.
    # Keep the runtime vehicle object off the map while it is not deployed.
    car = Car(-1000, -1000)
    car.angle = 270
    if game_save:
        player_data = game_save.get("player", {})
        atom.pos.update(player_data.get("x", CITY_START_POSITION[0]), player_data.get("y", CITY_START_POSITION[1]))
        atom.angle = player_data.get("angle", 0)
        atom.health = game_save.get("hero_health", atom.max_health)
        car_data = game_save.get("car", {})
        car.pos.update(car_data.get("x", _constants.GARAGE_POS[0]), car_data.get("y", 2344))
        car.angle = car_data.get("angle", 270)
        car.speed = car_data.get("speed", 0)
        car.motion_velocity = pygame.Vector2(car.speed, 0).rotate(-car.angle + 180)
        car.health = min(car_data.get("health", car.max_health), car.max_health)
        car.is_broken = car_data.get("is_broken", False)
        car.vehicle_class = car_data.get("vehicle_class", "sport")
        car.apply_vehicle_profile(car.vehicle_class)
        car.is_police = car.vehicle_class == "stolen-police"
        car.image = _garage_vehicle_image(car.vehicle_class)
        car.original_image = car.image.copy()
        car.engine_upgrade = int(car_data.get("engine_upgrade", 0))
        car.wheel_upgrade = int(car_data.get("wheel_upgrade", 0))
    else:
        car.pos.update(-1000, -1000)
    safe_city_spawn = _safe_city_spawn(col_mask, atom.pos)
    if safe_city_spawn is not None:
        atom.pos.update(safe_city_spawn)
    camera.follow(atom.pos)
    npc_cars.extend(traffic.spawn_local_traffic(
        _constants.NPC_TRAFFIC_LIMIT, atom.pos, player_positions=(atom.pos, car.pos),
        col_mask=col_mask, mix_patrols=True, patrol_chance=traffic_patrol_policy.chance,
        is_visible=lambda npc: _traffic_car_visible(
            npc, camera, screen.get_size(), CITY_CAMERA_ZOOM, atom.pos
        ),
    ))
    apply_car_upgrades(car)
    saved_garage_cars = game_save.get("garage_cars") if game_save else None
    garage_cars = list(saved_garage_cars or [])
    parked_cars = []
    if not game_save or saved_garage_cars is None:
        garage_cars = [{
            "name": _GARAGE_VEHICLE_NAMES["sport"],
            "model_name": _GARAGE_VEHICLE_NAMES["sport"],
            "vehicle_class": "sport",
            "engine_upgrade": car.engine_upgrade,
            "wheel_upgrade": car.wheel_upgrade,
            "health": car.health,
            "is_broken": car.is_broken,
        }]
        car.pos.update(-1000, -1000)
    elif car.pos.distance_to(pygame.Vector2(_constants.GARAGE_POS)) < _constants.GARAGE_RADIUS:
        garage_cars.append({
            "name": getattr(car, "vehicle_class", "sport").replace("-", " ").title(),
            "vehicle_class": getattr(car, "vehicle_class", "sport"),
            "engine_upgrade": car.engine_upgrade,
            "wheel_upgrade": car.wheel_upgrade,
            "health": car.health,
            "is_broken": car.is_broken,
        })
        car.pos.update(-1000, -1000)
    survival = SurvivalNeeds(
        game_save.get("hunger", 100.0) if game_save else 100.0,
        game_save.get("survival_minute_progress", game_time % 60) if game_save else game_time % 60,
    )
    atom_h = HousePlayer(*HOUSE_ENTRY_SPOT)
    if game_save:
        place_player_at_bed(atom_h)
        atom_h.angle = game_save.get("house_player", {}).get("angle", 0)
    atom_g = HousePlayer(*GUNSHOP_ENTRY_SPOT)
    atom_g.pos.update(GUNSHOP_ENTRY_SPOT)
    gps = GPS()
    if game_save:
        collected_treasures.update(game_save.get("collected_treasures", []))
    personal_records = load_statistics()
    honor_and_respect = HonorAndRespect(
        game_save.get("honor", personal_records.get("honor", 0)) if game_save else personal_records.get("honor", 0),
        game_save.get("respect", personal_records.get("respect", 0)) if game_save else personal_records.get("respect", 0),
    )
    honor_and_respect.city_news = city_news
    honor_and_respect.city_news_day = lambda: shop_income_day
    distance_since_crash = game_save.get("distance_streak", 0.0) if game_save else 0.0
    current_drift_distance = game_save.get("drift_streak", 0.0) if game_save else 0.0
    sleep_requested = False
    wake_fade_started = None
    scene_transition = SceneTransition(duration=0.8)
    manual_headlights = False
    radio = GameRadio(
        settings, allow_playback=True, in_game=True, in_vehicle=in_car
    )

    # tutorial uses normal new-game spawn/state (in house), no forced overrides

    game_font, small_font = resources.game_font, resources.small_font

    saved_night_delivery = (
        game_save.get("night_delivery", {}) if isinstance(game_save, dict) else {}
    )
    if not isinstance(saved_night_delivery, dict):
        saved_night_delivery = {}
    saved_night_delivery = save_system.restore_night_delivery_state(saved_night_delivery)
    copper_sprite = pygame.transform.scale(
        load_image("characters/copper.png", alpha=True), (16, 16)
    )
    night_delivery = _night_delivery.NightDeliveryMission(
        copper_sprite=copper_sprite,
        bandit_factory=lambda pos: HostileOfficer(pos),
        create_projectile=create_projectile,
        game_font=game_font,
        small_font=small_font,
        title_font=load_display_font(30),
        done=bool(saved_night_delivery.get("done", False)) or tutorial_mode,
        stage=int(saved_night_delivery.get("stage", 0) or 0),
        # Ambient street bandits carry the player's base pistol (Mathew 37):
        # single-shot, exact player pistol stats, no Uzi burst or artificial spread,
        # and they only engage the player (never random civilian cars).
        bandit_weapon_texture=weapons.weapon_textures.get("pistol"),
        bandit_projectile_texture=weapons.projectile_texture,
        navigator=WorldNavigator(),
        companion=CompanionAI(_constants.NIGHT_DELIVERY_COPPER_POS),
        language_provider=lambda: SUPPORTED_LANGUAGES[settings.get("lang_idx", 1)],
        copper_in_house=tutorial_mode or bool(saved_night_delivery.get("copper_in_house", False)),
    )

    night_delivery.companion_enabled = not tutorial_mode
    last_mission_stage = night_delivery.stage

    def active_mission_markers():
        # Indoor maps use interior coordinates, so only the house pickup marker
        # is meaningful there; world mission markers belong to the city map.
        if game_state != "CITY":
            if game_state == "HOUSE":
                return list(night_delivery.markers(game_state="HOUSE"))
            return []
        markers = list(story_runtime.iter_markers()) if story_runtime is not None else []
        markers.extend(night_delivery.markers(game_state="CITY"))
        return markers

    translations = {
        "English": {
            "hint": "[F] Enter / steal car", "enter": "[E] Enter House", "exit": "[E] Exit House",
            "resume": "Resume", "stats": "Stats", "settings": "Settings", "menu": "To Menu",
            "vol": "Volume", "lang": "Language", "back": "Back",
            "volume": "Volume", "music_vol": "Music Volume", "npc_vol": "NPC Volume",
            "crash_vol": "Crash Volume", "button_vol": "Button Volume",
            "footsteps_vol": "Footsteps Volume",
            "audio_hint": "Up/Down selects a sound; Left/Right adjusts it; Esc returns",
            "repair": "Hold [R] to repair", "confirm_q": "Leave the game?",
            "confirm_w": "Progress in this session will be lost.", "yes": "YES", "no": "NO",
            "stats_title": "Session statistics", "stats_money": "Money: {money} ₭",
            "stats_time": "Time: {time}", "stats_treasures": "Treasures found: {treasures}",
            "stats_earned": "Total earned: {amount} ₭", "stats_spent": "Total spent: {amount} ₭", "stats_hint": "Press Esc or Enter to return",
            "stats_honor": "Honor: {value}", "stats_respect": "Respect: {value}",
            "player_hp": "HP: {current}/{maximum}", "ammo": "Ammo: {current}/{reserve}",
            "wanted": "Wanted: {stars}", "reload": "Reloaded", "empty_ammo": "Out of ammo",
            "fine": "Fine: {amount} ₭", "bribe_hint": "[B] Bribe police ({cost} ₭)",
            "bribe_done": "Bribe paid - wanted reduced ({cost} ₭)",
            "bribe_no_money": "Not enough money for a bribe ({cost} ₭)",
            "bribe_none": "Nothing to pay",
            "weapon_hint": "Mouse: move while armed | Left Shift: sprint | LMB: fire | R: reload",
            "none": "Unarmed", "pistol": "Mathew 37", "uzi": "Узі", "shotgun": "Svityaz 111", "rifle": "Goida G-10", "machinegun": "Borzik MK2", "knife": "Knife", "empty_slot": "Empty",
            "steal_hint": "[F] Steal vehicle",
            "gps_distance": "Distance: {distance}", "gps_set": "Left-click: set destination",
            "gps_clear": "Right-click/Backspace: clear destination", "gps_gunshop": "G: mark gun shop", "gps_house": "H: mark home",
            "radio_on": "{station} · {genre} · {track} | 4: on/off | 5: next station",
            "radio_paused": "{station} · {genre} · {track} | ,/<: previous | ./>: next",
            "radio_off": "{station} · {genre} | 4: on/off | 5: next station",
        },
        "Українська": {
            "hint": "[F] Сісти / викрасти авто", "enter": "[E] Увійти в дім", "exit": "[E] Вийти з дому",
            "resume": "Продовжити", "stats": "Статистика", "settings": "Налаштування", "menu": "В меню",
            "vol": "Гучність", "lang": "Мова", "back": "Назад",
            "volume": "Гучність", "music_vol": "Гучність музики", "npc_vol": "Гучність НПС",
            "crash_vol": "Гучність аварій", "button_vol": "Гучність кнопок",
            "footsteps_vol": "Гучність кроків",
            "audio_hint": "↑/↓ обирає звук; ←/→ змінює гучність; Esc — назад",
            "repair": "Тримайте [R] для ремонту", "confirm_q": "Вийти з гри?",
            "confirm_w": "Прогрес цієї сесії буде втрачено.", "yes": "ТАК", "no": "НІ",
            "stats_title": "Статистика сесії", "stats_money": "Гроші: {money} ₭",
            "stats_time": "Час: {time}", "stats_treasures": "Знайдено скарбів: {treasures}",
            "stats_earned": "Всього зароблено: {amount} ₭", "stats_spent": "Всього витрачено: {amount} ₭", "stats_hint": "Натисніть Esc або Enter, щоб повернутися",
            "stats_honor": "Честь: {value}", "stats_respect": "Повага: {value}",
            "player_hp": "ЗД: {current}/{maximum}", "ammo": "Патрони: {current}/{reserve}",
            "wanted": "Розшук: {stars}", "reload": "Перезаряджено", "empty_ammo": "Немає патронів",
            "fine": "Штраф: {amount} ₭", "bribe_hint": "[B] Дати хабар ({cost} ₭)",
            "bribe_done": "Хабар сплачено — розшук зменшено ({cost} ₭)",
            "bribe_no_money": "Не вистачає грошей на хабар ({cost} ₭)",
            "bribe_none": "Немає що сплачувати",
            "weapon_hint": "Миша: рух зі зброєю | Лівий Shift: біг | ЛКМ: стріляти | R: перезарядити",
            "none": "Без зброї", "pistol": "Mathew 37", "uzi": "Узі", "shotgun": "Svityaz 111", "rifle": "Goida G-10", "machinegun": "Borzik MK2", "knife": "Ніж", "empty_slot": "Порожньо",
            "steal_hint": "[F] Викрасти авто",
            "gps_distance": "Відстань: {distance}", "gps_set": "ЛКМ: поставити точку",
            "gps_clear": "ПКМ/Backspace: прибрати точку", "gps_gunshop": "G: позначити збройовий магазин", "gps_house": "H: позначити дім",
            "radio_on": "{station} · {genre} · {track} | 4: вкл/викл | 5: наступна станція",
            "radio_paused": "{station} · {genre} · {track} | ,/<: попередня | ./>: наступна",
            "radio_off": "{station} · {genre} | 4: вкл/викл | 5: наступна станція",
        },
        "Русский": {
            "hint": "[F] Сесть / угнать авто", "enter": "[E] Войти в дом", "exit": "[E] Выйти из дома",
            "resume": "Продолжить", "stats": "Статистика", "settings": "Настройки", "menu": "В меню",
            "vol": "Громкость", "lang": "Язык", "back": "Назад",
            "volume": "Громкость", "music_vol": "Громкость музыки", "npc_vol": "Громкость НПС",
            "crash_vol": "Громкость аварий", "button_vol": "Громкость кнопок",
            "footsteps_vol": "Громкость шагов",
            "audio_hint": "↑/↓ выбирает звук; ←/→ меняет громкость; Esc — назад",
            "repair": "Удерживайте [R], чтобы починить", "confirm_q": "Выйти из игры?",
            "confirm_w": "Прогресс этой сессии будет потерян.", "yes": "ДА", "no": "НЕТ",
            "stats_title": "Статистика сессии", "stats_money": "Деньги: {money} ₭",
            "stats_time": "Время: {time}", "stats_treasures": "Найдено сокровищ: {treasures}",
            "stats_earned": "Всего заработано: {amount} ₭", "stats_spent": "Всего потрачено: {amount} ₭", "stats_hint": "Нажмите Esc или Enter, чтобы вернуться",
            "stats_honor": "Честь: {value}", "stats_respect": "Уважение: {value}",
            "player_hp": "ЗД: {current}/{maximum}", "ammo": "Патроны: {current}/{reserve}",
            "wanted": "Розыск: {stars}", "reload": "Перезаряжено", "empty_ammo": "Нет патронов",
            "fine": "Штраф: {amount} ₭", "bribe_hint": "[B] Дать взятку ({cost} ₭)",
            "bribe_done": "Взятка уплачена — розыск снижен ({cost} ₭)",
            "bribe_no_money": "Не хватает денег на взятку ({cost} ₭)",
            "bribe_none": "Нечего оплачивать",
            "weapon_hint": "Мышь: движение с оружием | Левый Shift: бег | ЛКМ: стрелять | R: перезарядить",
            "none": "Без оружия", "pistol": "Mathew 37", "shotgun": "Svityaz 111", "rifle": "Goida G-2", "knife": "Нож", "empty_slot": "Пусто",
            "steal_hint": "[F] Угнать авто",
            "gps_distance": "Расстояние: {distance}", "gps_set": "ЛКМ: поставить точку",
            "gps_clear": "ПКМ/Backspace: убрать точку", "gps_gunshop": "G: отметить оружейный магазин", "gps_house": "H: отметить дом",
            "radio_on": "{station} · {genre} · {track} | 4: вкл/выкл | 5: следующая станция",
            "radio_paused": "{station} · {genre} · {track} | ,/<: предыдущая | ./>: следующая",
            "radio_off": "{station} · {genre} | 4: вкл/выкл | 5: следующая станция",
        },
        "Español": {
            "hint": "[F] Entrar / robar coche", "enter": "[E] Entrar en casa", "exit": "[E] Salir de casa",
            "resume": "Reanudar", "stats": "Estadísticas", "settings": "Ajustes", "menu": "Volver al menú",
            "vol": "Volumen", "lang": "Idioma", "back": "Atrás",
            "volume": "Volumen", "music_vol": "Volumen de la música", "npc_vol": "Volumen de los NPC",
            "crash_vol": "Volumen de choques", "button_vol": "Volumen de botones",
            "footsteps_vol": "Volumen de pasos",
            "audio_hint": "↑/↓ elegir sonido; ←/→ ajustar volumen; Esc para volver",
            "repair": "Mantén [R] para reparar", "confirm_q": "¿Salir del juego?",
            "confirm_w": "Se perderá el progreso de esta sesión.", "yes": "SÍ", "no": "NO",
            "stats_title": "Estadísticas de la sesión", "stats_money": "Dinero: {money} ₭",
            "stats_time": "Tiempo: {time}", "stats_treasures": "Tesoros encontrados: {treasures}",
            "stats_earned": "Total ganado: {amount} ₭", "stats_spent": "Total gastado: {amount} ₭",
            "stats_hint": "Pulsa Esc o Enter para volver",
            "stats_honor": "Honor: {value}", "stats_respect": "Respeto: {value}",
            "player_hp": "Salud: {current}/{maximum}", "ammo": "Munición: {current}/{reserve}",
            "wanted": "Búsqueda: {stars}", "reload": "Recargado", "empty_ammo": "Sin munición",
            "fine": "Multa: {amount} ₭", "bribe_hint": "[B] Sobornar a la policía ({cost} ₭)",
            "bribe_done": "Soborno pagado: búsqueda reducida ({cost} ₭)",
            "bribe_no_money": "No tienes suficiente dinero para sobornar ({cost} ₭)",
            "bribe_none": "No hay nada que pagar",
            "weapon_hint": "Ratón: moverse armado | Mayús izq.: correr | Clic izq.: disparar | R: recargar",
            "none": "Sin arma", "pistol": "Mathew 37", "shotgun": "Svityaz 111", "rifle": "Goida G-2", "knife": "Cuchillo", "empty_slot": "Vacío",
            "steal_hint": "[F] Robar vehículo",
            "gps_distance": "Distancia: {distance}", "gps_set": "Clic izquierdo: marcar destino",
            "gps_clear": "Clic derecho/Retroceso: borrar destino", "gps_gunshop": "G: marcar armería", "gps_house": "H: marcar casa",
            "radio_on": "{station} · {genre} · {track} | 4: on/off | 5: siguiente estación",
            "radio_paused": "{station} · {genre} · {track} | ,/<: anterior | ./>: siguiente",
            "radio_off": "{station} · {genre} | 4: on/off | 5: siguiente estación",
        },
        "Deutsch": {
            "hint": "[F] Einsteigen / Auto stehlen", "enter": "[E] Haus betreten", "exit": "[E] Haus verlassen",
            "resume": "Fortsetzen", "stats": "Statistik", "settings": "Einstellungen", "menu": "Zum Hauptmenü",
            "vol": "Lautstärke", "lang": "Sprache", "back": "Zurück",
            "volume": "Lautstärke", "music_vol": "Musiklautstärke", "npc_vol": "NPC-Lautstärke",
            "crash_vol": "Lautstärke für Unfälle", "button_vol": "Tastenlautstärke",
            "footsteps_vol": "Schrittlautstärke",
            "audio_hint": "↑/↓ Ton wählen; ←/→ Lautstärke ändern; Esc zurück",
            "repair": "[R] zum Reparieren halten", "confirm_q": "Spiel verlassen?",
            "confirm_w": "Der Fortschritt dieser Sitzung geht verloren.", "yes": "JA", "no": "NEIN",
            "stats_title": "Sitzungsstatistik", "stats_money": "Geld: {money} ₭",
            "stats_time": "Zeit: {time}", "stats_treasures": "Gefundene Schätze: {treasures}",
            "stats_earned": "Insgesamt verdient: {amount} ₭", "stats_spent": "Insgesamt ausgegeben: {amount} ₭",
            "stats_hint": "Esc oder Enter drücken, um zurückzukehren",
            "stats_honor": "Ehre: {value}", "stats_respect": "Ansehen: {value}",
            "player_hp": "LP: {current}/{maximum}", "ammo": "Munition: {current}/{reserve}",
            "wanted": "Gesucht: {stars}", "reload": "Nachgeladen", "empty_ammo": "Keine Munition",
            "fine": "Bußgeld: {amount} ₭", "bribe_hint": "[B] Polizei bestechen ({cost} ₭)",
            "bribe_done": "Bestechung gezahlt – Gesucht-Stufe gesenkt ({cost} ₭)",
            "bribe_no_money": "Nicht genug Geld für die Bestechung ({cost} ₭)",
            "bribe_none": "Nichts zu bezahlen",
            "weapon_hint": "Maus: mit Waffe bewegen | Linke Umschalttaste: sprinten | Linksklick: schießen | R: nachladen",
            "none": "Keine Waffe", "pistol": "Mathew 37", "shotgun": "Svityaz 111", "rifle": "Goida G-2", "knife": "Messer", "empty_slot": "Leer",
            "steal_hint": "[F] Auto stehlen",
            "gps_distance": "Entfernung: {distance}", "gps_set": "Linksklick: Ziel setzen",
            "gps_clear": "Rechtsklick/Backspace: Ziel löschen", "gps_gunshop": "G: Waffenladen markieren", "gps_house": "H: Haus markieren",
            "radio_on": "{station} · {genre} · {track} | 4: an/aus | 5: nächster Sender",
            "radio_paused": "{station} · {genre} · {track} | ,/<: zurück | ./>: weiter",
            "radio_off": "{station} · {genre} | 4: an/aus | 5: nächster Sender",
        },
        "Français": {
            "hint": "[F] Monter / voler une voiture", "enter": "[E] Entrer dans la maison", "exit": "[E] Sortir de la maison",
            "resume": "Reprendre", "stats": "Statistiques", "settings": "Paramètres", "menu": "Menu principal",
            "vol": "Volume", "lang": "Langue", "back": "Retour",
            "volume": "Volume", "music_vol": "Volume de la musique", "npc_vol": "Volume des PNJ",
            "crash_vol": "Volume des collisions", "button_vol": "Volume des boutons",
            "footsteps_vol": "Volume des pas",
            "audio_hint": "↑/↓ choisir le son ; ←/→ régler le volume ; Échap pour revenir",
            "repair": "Maintenir [R] pour réparer", "confirm_q": "Quitter la partie ?",
            "confirm_w": "La progression de cette session sera perdue.", "yes": "OUI", "no": "NON",
            "stats_title": "Statistiques de la session", "stats_money": "Argent : {money} ₭",
            "stats_time": "Temps : {time}", "stats_treasures": "Trésors trouvés : {treasures}",
            "stats_earned": "Total gagné : {amount} ₭", "stats_spent": "Total dépensé : {amount} ₭",
            "stats_hint": "Appuyez sur Échap ou Entrée pour revenir",
            "stats_honor": "Honneur : {value}", "stats_respect": "Respect : {value}",
            "player_hp": "Santé : {current}/{maximum}", "ammo": "Munitions : {current}/{reserve}",
            "wanted": "Recherché : {stars}", "reload": "Rechargé", "empty_ammo": "Plus de munitions",
            "fine": "Amende : {amount} ₭", "bribe_hint": "[B] Corrompre la police ({cost} ₭)",
            "bribe_done": "Pot-de-vin payé — recherche réduite ({cost} ₭)",
            "bribe_no_money": "Pas assez d'argent pour le pot-de-vin ({cost} ₭)",
            "bribe_none": "Rien à payer",
            "weapon_hint": "Souris : avancer armé | Maj gauche : courir | Clic gauche : tirer | R : recharger",
            "none": "Désarmé", "pistol": "Mathew 37", "shotgun": "Svityaz 111", "rifle": "Goida G-2", "knife": "Couteau", "empty_slot": "Vide",
            "steal_hint": "[F] Voler la voiture",
            "gps_distance": "Distance : {distance}", "gps_set": "Clic gauche : définir la destination",
            "gps_clear": "Clic droit/Retour arrière : supprimer la destination", "gps_gunshop": "G : marquer l'armurerie", "gps_house": "H : marquer la maison",
            "radio_on": "{station} · {genre} · {track} | 4: on/off | 5: station suivante",
            "radio_paused": "{station} · {genre} · {track} | ,/< : précédente | ./> : suivante",
            "radio_off": "{station} · {genre} | 4: on/off | 5: station suivante",
        }
    }

    per_language_labels = {
        "English": {
            "gunshop_title": 'Gun Shop',
            "full_ammo": 'Full',
            "ammo_word": 'ammo',
            "no_owned_weapons": 'No owned firearms',
            "gunshop_buy": "Buy",
            "gunshop_purchased": "Purchased",
            "gunshop_owned": "Owned",
            "gunshop_ammo": "Buy ammo",
            "gunshop_max_ammo": "Max. reserve",
            "gunshop_install": "Install",
            "gunshop_installed": "Installed",
            "gunshop_home_pickup": "Home pickup",
            "gunshop_storage_full": "Storage full",
            "gunshop_extended_magazine": "Extended magazine (+35%)",
            "gunshop_quick_extractor": "Quick extractor",
            "gunshop_silencer": "Silencer",
            "gunshop_collimator": "Collimator sight",
            "gunshop_compensator": "Tactical grip / compensator",
            "gunshop_reinforced_barrel": "Reinforced barrel (+20% damage)",
            "nightstand": 'Nightstand',
            "open_nightstand": 'Open nightstand',
            "trunk": 'Trunk',
            "open_trunk": 'Open trunk',
            "carrying_out_msg": 'Transporting weapons - cannot shoot',
            "controls": 'Controls',
            "tutorial": 'Tutorial',
            "tutorial_controls_final": "Enter: finish   Esc: menu",
            "tutorial_controls_step": "N: skip step   Tab: map   Esc: menu",
            "tutorial_step_done": "Step completed!",
            "storage_hint": "Tab: switch   Enter/E: move   Esc: close",
            "sleep_save": "Press [E] / [T] by the bed to sleep and save",
            "hunger_meter": "HUNGER {value}%", "health_meter": "HP {value}%",
            "radio_genre_silent": "No music", "radio_genre_rock": "Alternative rock", "radio_genre_synthwave": "Synthwave",
            "radio_genre_folk": "Folk / world",
            "video": "Video", "window_mode": "Window mode", "window_mode_value": "Resizable",
            "resolution": "Resolution", "fps_limit": "Frame rate limit",
            "fps_unlimited": "Unlimited",
            "video_hint": "FPS is not monitor Hz. Use the title bar button to maximize.",
            "stats_max_speed": "Top speed: {value} km/h",
            "stats_longest_drift": "Longest drift: {value} m",
            "stats_no_crash": "Longest drive without a crash: {value} m",
        },
        "Українська": {
            "gunshop_title": 'Збройний магазин',
            "full_ammo": 'Повно',
            "ammo_word": 'патронів',
            "no_owned_weapons": 'Немає наявної вогнепальної зброї',
            "gunshop_buy": "Купити",
            "gunshop_purchased": "Куплено",
            "gunshop_owned": "Є у власності",
            "gunshop_ammo": "Купити патрони",
            "gunshop_max_ammo": "Макс. боєзапас",
            "gunshop_install": "Встановити",
            "gunshop_installed": "Встановлено",
            "gunshop_home_pickup": "Знайдіть удома",
            "gunshop_storage_full": "Сховище заповнене",
            "gunshop_extended_magazine": "Збільшений магазин (+35%)",
            "gunshop_quick_extractor": "Швидкий екстрактор",
            "gunshop_silencer": "Глушник",
            "gunshop_collimator": "Коліматорний приціл",
            "gunshop_compensator": "Тактичне руків'я / компенсатор",
            "gunshop_reinforced_barrel": "Посилений ствол (+20% шкоди)",
            "nightstand": 'Тумбочка',
            "open_nightstand": 'Відкрити тумбочку',
            "trunk": 'Багажник',
            "open_trunk": 'Відкрити багажник',
            "carrying_out_msg": 'Перенесення зброї — стріляти не можна',
            "controls": 'Керування',
            "tutorial": 'Навчання',
            "tutorial_controls_final": "Enter: завершити   Esc: меню",
            "tutorial_controls_step": "N: пропустити крок   Tab: мапа   Esc: меню",
            "tutorial_step_done": "Крок виконано!",
            "storage_hint": "Tab: перемикання   Enter/E: перенести   Esc: вийти",
            "sleep_save": "Натисніть [E] / [T] біля ліжка, щоб заснути й зберегтися",
            "hunger_meter": "СИТІСТЬ {value}%", "health_meter": "ЗД {value}%",
            "radio_genre_silent": "Без музики", "radio_genre_rock": "Альтернативний рок", "radio_genre_synthwave": "Синтвейв",
            "radio_genre_folk": "Фолк / етно",
            "video": "Відео", "window_mode": "Режим вікна", "window_mode_value": "Змінний розмір",
            "resolution": "Роздільність", "fps_limit": "Ліміт кадрів (FPS)",
            "fps_unlimited": "Без обмежень",
            "video_hint": "FPS — не герци монітора. Натисніть кнопку в заголовку, щоб розгорнути вікно.",
            "stats_max_speed": "Максимальна швидкість: {value} км/год",
            "stats_longest_drift": "Найдовший занос: {value} м",
            "stats_no_crash": "Найдовша поїздка без аварій: {value} м",
        },
        "Русский": {
            "gunshop_title": 'Оружейный магазин',
            "full_ammo": 'Полно',
            "ammo_word": 'патронов',
            "no_owned_weapons": 'Нет имеющегося огнестрельного оружия',
            "gunshop_buy": "Купить",
            "gunshop_purchased": "Куплено",
            "gunshop_owned": "В наличии",
            "gunshop_ammo": "Купить патроны",
            "gunshop_max_ammo": "Макс. боезапас",
            "gunshop_install": "Установить",
            "gunshop_installed": "Установлено",
            "gunshop_home_pickup": "Найти дома",
            "gunshop_storage_full": "Хранилище заполнено",
            "gunshop_extended_magazine": "Увеличенный магазин (+35%)",
            "gunshop_quick_extractor": "Быстрый экстрактор",
            "gunshop_silencer": "Глушитель",
            "gunshop_collimator": "Коллиматорный прицел",
            "gunshop_compensator": "Тактическая рукоятка / компенсатор",
            "gunshop_reinforced_barrel": "Усиленный ствол (+20% урона)",
            "nightstand": 'Тумбочка',
            "open_nightstand": 'Открыть тумбочку',
            "trunk": 'Багажник',
            "open_trunk": 'Открыть багажник',
            "carrying_out_msg": 'Переноска оружия — стрелять нельзя',
            "controls": 'Управление',
            "tutorial": 'Обучение',
            "tutorial_controls_final": "Enter: завершить   Esc: меню",
            "tutorial_controls_step": "N: пропустить шаг   Tab: карта   Esc: меню",
            "tutorial_step_done": "Шаг завершён!",
            "storage_hint": "Tab: переключить   Enter/E: перенести   Esc: выход",
            "sleep_save": "Нажмите [E] / [T] у кровати, чтобы поспать и сохраниться",
            "hunger_meter": "СЫТОСТЬ {value}%", "health_meter": "ЗД {value}%",
            "radio_genre_silent": "Без музыки", "radio_genre_rock": "Альтернативный рок", "radio_genre_synthwave": "Синтвейв",
            "radio_genre_folk": "Фолк / этно",
            "video": "Видео", "window_mode": "Режим окна", "window_mode_value": "Изменяемый размер",
            "resolution": "Разрешение", "fps_limit": "Лимит кадров (FPS)",
            "fps_unlimited": "Без ограничений",
            "video_hint": "FPS — не герцы монитора. Нажмите кнопку в заголовке, чтобы развернуть окно.",
            "stats_max_speed": "Максимальная скорость: {value} км/ч",
            "stats_longest_drift": "Самый длинный занос: {value} м",
            "stats_no_crash": "Самая длинная поездка без аварий: {value} м",
        },
        "Español": {
            "gunshop_title": 'Armería',
            "full_ammo": 'Lleno',
            "ammo_word": 'munición',
            "no_owned_weapons": 'No tienes armas de fuego',
            "gunshop_buy": "Comprar",
            "gunshop_purchased": "Comprado",
            "gunshop_owned": "En propiedad",
            "gunshop_ammo": "Comprar munición",
            "gunshop_max_ammo": "Munición máxima",
            "gunshop_install": "Instalar",
            "gunshop_installed": "Instalado",
            "gunshop_home_pickup": "Recoger en casa",
            "gunshop_storage_full": "Almacén lleno",
            "gunshop_extended_magazine": "Cargador ampliado (+35%)",
            "gunshop_quick_extractor": "Extractor rápido",
            "gunshop_silencer": "Silenciador",
            "gunshop_collimator": "Mira colimadora",
            "gunshop_compensator": "Empuñadura táctica / compensador",
            "gunshop_reinforced_barrel": "Cañón reforzado (+20% daño)",
            "nightstand": 'Mesita de noche',
            "open_nightstand": 'Abrir mesita de noche',
            "trunk": 'Maletero',
            "open_trunk": 'Abrir maletero',
            "carrying_out_msg": 'Transportando armas: no puedes disparar',
            "controls": 'Controles',
            "tutorial": 'Tutorial',
            "tutorial_controls_final": "Enter: terminar   Esc: menú",
            "tutorial_controls_step": "N: saltar paso   Tab: mapa   Esc: menú",
            "tutorial_step_done": "¡Paso completado!",
            "storage_hint": "Tab: cambiar   Enter/E: mover   Esc: cerrar",
            "sleep_save": "Pulsa [E] / [T] junto a la cama para dormir y guardar",
            "hunger_meter": "HAMBRE {value}%", "health_meter": "SALUD {value}%",
            "radio_genre_silent": "Sin música", "radio_genre_rock": "Rock alternativo", "radio_genre_synthwave": "Synthwave",
            "radio_genre_folk": "Folk / tradicional",
            "video": "Vídeo", "window_mode": "Modo de ventana", "window_mode_value": "Redimensionable",
            "resolution": "Resolución", "fps_limit": "Límite de fotogramas (FPS)",
            "fps_unlimited": "Sin límite",
            "video_hint": "FPS no son los Hz. Usa el botón de la barra superior para maximizar.",
            "stats_max_speed": "Velocidad máxima: {value} km/h",
            "stats_longest_drift": "Derrape más largo: {value} m",
            "stats_no_crash": "Trayecto más largo sin choque: {value} m",
        },
        "Deutsch": {
            "gunshop_title": 'Waffenladen',
            "full_ammo": 'Voll',
            "ammo_word": 'Munition',
            "no_owned_weapons": 'Keine eigenen Schusswaffen',
            "gunshop_buy": "Kaufen",
            "gunshop_purchased": "Gekauft",
            "gunshop_owned": "Im Besitz",
            "gunshop_ammo": "Munition kaufen",
            "gunshop_max_ammo": "Max. Munition",
            "gunshop_install": "Installieren",
            "gunshop_installed": "Installiert",
            "gunshop_home_pickup": "Zu Hause abholen",
            "gunshop_storage_full": "Lager voll",
            "gunshop_extended_magazine": "Vergrößertes Magazin (+35%)",
            "gunshop_quick_extractor": "Schnelllader",
            "gunshop_silencer": "Schalldämpfer",
            "gunshop_collimator": "Kollimatorvisier",
            "gunshop_compensator": "Taktischer Griff / Kompensator",
            "gunshop_reinforced_barrel": "Verstärkter Lauf (+20% Schaden)",
            "nightstand": 'Nachttisch',
            "open_nightstand": 'Nachttisch öffnen',
            "trunk": 'Kofferraum',
            "open_trunk": 'Kofferraum öffnen',
            "carrying_out_msg": 'Waffen werden getragen – Schießen nicht möglich',
            "controls": 'Steuerung',
            "tutorial": 'Tutorial',
            "tutorial_controls_final": "Enter: beenden   Esc: Menü",
            "tutorial_controls_step": "N: Schritt überspringen   Tab: Karte   Esc: Menü",
            "tutorial_step_done": "Schritt abgeschlossen!",
            "storage_hint": "Tab: wechseln   Enter/E: verschieben   Esc: schließen",
            "sleep_save": "Am Bett [E] / [T] drücken, um zu schlafen und zu speichern",
            "hunger_meter": "HUNGER {value}%", "health_meter": "LP {value}%",
            "radio_genre_silent": "Keine Musik", "radio_genre_rock": "Alternative Rock", "radio_genre_synthwave": "Synthwave",
            "radio_genre_folk": "Folk / Weltmusik",
            "video": "Video", "window_mode": "Fenstermodus", "window_mode_value": "Größe änderbar",
            "resolution": "Auflösung", "fps_limit": "Bildratenlimit (FPS)",
            "fps_unlimited": "Unbegrenzt",
            "video_hint": "FPS sind nicht Monitor-Hz. Mit der Schaltfläche in der Titelleiste maximieren.",
            "stats_max_speed": "Höchstgeschwindigkeit: {value} km/h",
            "stats_longest_drift": "Längster Drift: {value} m",
            "stats_no_crash": "Längste Fahrt ohne Unfall: {value} m",
        },
        "Français": {
            "gunshop_title": 'Armurerie',
            "full_ammo": 'Plein',
            "ammo_word": 'munitions',
            "no_owned_weapons": 'Aucune arme à feu possédée',
            "gunshop_buy": "Acheter",
            "gunshop_purchased": "Acheté",
            "gunshop_owned": "Possédé",
            "gunshop_ammo": "Acheter des munitions",
            "gunshop_max_ammo": "Réserve max.",
            "gunshop_install": "Installer",
            "gunshop_installed": "Installé",
            "gunshop_home_pickup": "À récupérer à la maison",
            "gunshop_storage_full": "Stockage plein",
            "gunshop_extended_magazine": "Chargeur agrandi (+35 %)",
            "gunshop_quick_extractor": "Extracteur rapide",
            "gunshop_silencer": "Silencieux",
            "gunshop_collimator": "Viseur à collimateur",
            "gunshop_compensator": "Poignée tactique / compensateur",
            "gunshop_reinforced_barrel": "Canon renforcé (+20 % dégâts)",
            "nightstand": 'Table de chevet',
            "open_nightstand": 'Ouvrir la table de chevet',
            "trunk": 'Coffre',
            "open_trunk": 'Ouvrir le coffre',
            "carrying_out_msg": "Transport d'armes : tir impossible",
            "controls": 'Commandes',
            "tutorial": 'Tutoriel',
            "tutorial_controls_final": "Entrée : terminer   Échap : menu",
            "tutorial_controls_step": "N : passer l’étape   Tab : carte   Échap : menu",
            "tutorial_step_done": "Étape terminée !",
            "storage_hint": "Tab : changer   Entrée/E : déplacer   Échap : fermer",
            "sleep_save": "Appuyez sur [E] / [T] près du lit pour dormir et sauvegarder",
            "hunger_meter": "FAIM {value}%", "health_meter": "SANTÉ {value}%",
            "radio_genre_silent": "Sans musique", "radio_genre_rock": "Rock alternatif", "radio_genre_synthwave": "Synthwave",
            "radio_genre_folk": "Folk / musique du monde",
            "video": "Vidéo", "window_mode": "Mode fenêtre", "window_mode_value": "Redimensionnable",
            "resolution": "Résolution", "fps_limit": "Limite d’images (FPS)",
            "fps_unlimited": "Illimitée",
            "video_hint": "Les FPS ne sont pas les Hz. Utilisez le bouton de la barre de titre.",
            "stats_max_speed": "Vitesse maximale : {value} km/h",
            "stats_longest_drift": "Dérapage le plus long : {value} m",
            "stats_no_crash": "Trajet le plus long sans accident : {value} m",
        },
    }
    for language, labels in per_language_labels.items():
        translations[language].update(labels)
    for language, labels in _STORY_UI_TRANSLATIONS.items():
        translations[language].update(labels)

    def nearby_traffic_car(
        position,
        radius: float = _vehicle_preservation.DEFAULT_NEARBY_RADIUS,
    ) -> traffic.TrafficCar | None:
        # Only currently drivable traffic may be stolen: wrecks and cars that
        # are being arrested must not be hijacked (and therefore must not be
        # flagged dead by the hijack flow).
        candidates: list[traffic.TrafficCar] = [
            npc for npc in npc_cars if _vehicle_preservation.is_hijackable(npc)
        ]
        closest = _vehicle_preservation.nearest_car(candidates, position, radius)
        if (
            closest is not None
            and closest.pos.distance_squared_to(position) < car.pos.distance_squared_to(position)
        ):
            return closest
        return None

    def hijack_traffic_car(npc):
        nonlocal car, in_car
        # Guard the destructive part of the swap: a dead/arrested car must
        # never be turned into the player's vehicle.
        if not _vehicle_preservation.is_hijackable(npc):
            return
        # Keep the car we arrived in.  Stolen police cars used to be skipped
        # here, leaving them with no sprite, collision or garage record at all.
        _vehicle_preservation.preserve_previous_car(car, parked_cars)
        if tutorial:
            tutorial["stole_car"] = True
        stolen_position = pygame.Vector2(npc.pos)
        stolen_angle = npc.angle
        stolen_police = npc.is_police
        forward = pygame.Vector2(1, 0).rotate(stolen_angle + 180)
        driver_position = _vehicle_exit_position(npc, col_mask, [*npc_cars, *parked_cars])
        witnessed_theft = _has_witness(
            stolen_position, npc_cars,
            (*fleeing_drivers, *hostile_officers, *ambient_pedestrians), col_mask
        )
        if witnessed_theft:
            wanted.raise_level(1, reason="theft")
            honor_and_respect.change(honor=-15, respect=-8)
        if not stolen_police:
            if driver_position is not None:
                fleeing_drivers.append(FleeingDriver(driver_position, atom.pos))
            honor_and_respect.change(honor=-8, respect=-5)

        # Only the singled-out NPC is retired.  Its sprite is replaced by the
        # player car at the same spot, so no wreck should be rendered for it.
        npc.is_alive = False
        npc.death_timer = 0.0
        npc.current_speed = npc.speed = 0.0
        npc.stuck_timer = 0.0
        npc.horn_pause_timer = 0.0
        npc.is_stopped_by_police = False
        npc.is_arrested = False
        npc.arrest_timer = 0.0
        npc.just_hit = False
        npc.collision_recoil = 0.0
        if hasattr(npc, "target_car"):
            npc.target_car = None
            npc.state = "patrol"
        if hasattr(npc, "driver_state"):
            npc.driver_state = None
        replacement = Car(stolen_position.x, stolen_position.y)
        replacement.angle = stolen_angle
        replacement.vehicle_class = "stolen-police" if stolen_police else "stolen-sedan"
        replacement.apply_vehicle_profile(replacement.vehicle_class)
        replacement.is_police = stolen_police
        replacement.image = _garage_vehicle_image(replacement.vehicle_class)
        replacement.original_image = replacement.image.copy()
        replacement.max_speed = 13.0 if stolen_police else 11.5
        replacement.base_max_speed = replacement.max_speed
        replacement.handling = 0.7 if stolen_police else 0.62
        replacement.engine_upgrade = 0
        replacement.wheel_upgrade = 0
        car = replacement
        in_car = True
        atom.pos.update(car.pos)
        if not witnessed_theft:
            wanted.mark_vehicle_switch()

    def reload_weapon():
        weapons.reload(game_audio)

    def update_combat(frame_scale):
        nonlocal alert_scanned
        target_position = (car if in_car else atom).pos
        patrols = _uwst_sensors(npc_cars)
        alert_scanned = any(
            getattr(unit, "is_alive", True) and vision_cone_contains(unit, target_position, col_mask)
            for unit in patrols
        )
        if alert_scanned:
            wanted.last_known_pos = pygame.Vector2(target_position)
        update_combat_system(frame_scale, fleeing_drivers, hostile_officers, npc_cars,
                                    projectiles, atom, car, in_car, col_mask, wanted,
                                    honor_and_respect,
                                    game_audio.weapon_sounds.get("shot"),
                                    vehicle_obstacles=[
                                        *collision_obstacles(npc_cars, parked_cars, car),
                                        car,
                                    ],
                                    shot_noise=weapons.consume_shot_noise(),
                                    witnesses=ambient_pedestrians,
                                    scanner_visible=alert_scanned)

    def save_sleep_game(slot):
        if tutorial_mode:
            return
        save_system.save_manual(slot, get_current_game_state())
        save_session_statistics(money, total_earned, total_spent, game_time, collected_treasures,
                                        personal_records, honor_and_respect)
        if story_runtime is not None:
            try:
                story_runtime.emit("sleep_save", {}, game_state=game_state)
            except Exception:
                _log.debug("story event sleep_save failed", exc_info=True)

    def save_last_session_stats():
        if tutorial_mode:
            return
        save_session_statistics(money, total_earned, total_spent, game_time, collected_treasures,
                                        personal_records, honor_and_respect)

    def _tutorial_step_completed():
        return _engine_tutorial.tutorial_step_completed(tutorial)

    def _draw_tutorial_overlay():
        if not tutorial:
            return
        i = min(tutorial["index"], len(tutorial["steps"]) - 1)
        title, task, hint = tutorial["steps"][i]
        panel_w = screen.get_width() - 40
        panel_h = 150
        panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        panel.fill((16, 20, 28, 230))
        screen.blit(panel, (20, 20))
        pygame.draw.rect(screen, (70, 90, 120), (20, 20, panel_w, panel_h), 1, border_radius=12)
        pygame.draw.rect(screen, (212, 91, 18), (20, 20, 4, panel_h), border_radius=12)
        tfont = _cached_ui_font(None, 30, weight="semibold")
        bfont = _cached_ui_font(None, 24)
        sfont = _cached_ui_font(None, 20)
        screen.blit(tfont.render(f"{i+1}/{len(tutorial['steps'])}  {title}", True, (245, 235, 220)), (36, 30))
        screen.blit(bfont.render(task, True, (255, 255, 255)), (36, 66))
        # wrap-ish hint: render as single line (kept short in data)
        screen.blit(sfont.render(hint, True, (210, 218, 230)), (36, 98))
        lang_name = SUPPORTED_LANGUAGES[settings.get("lang_idx", 1)]
        tutorial_labels = translations.get(lang_name, translations["English"])
        if i == len(tutorial["steps"]) - 1:
            controls = tutorial_labels.get("tutorial_controls_final", "Enter: finish   Esc: menu")
        else:
            controls = tutorial_labels.get("tutorial_controls_step", "N: skip step   Tab: map   Esc: menu")
        screen.blit(sfont.render(controls, True, (170, 180, 195)), (36, 124))
        if tutorial.get("step_done_flash", 0) > 0:
            msg = tutorial_labels.get("tutorial_step_done", "Step completed!")
            done = bfont.render(msg, True, (120, 230, 140))
            screen.blit(done, done.get_rect(topright=(screen.get_width()-36, 30)))

    def car_record(vehicle, name=None):
        vehicle_class = getattr(vehicle, "vehicle_class", "sport")
        model_name = _garage_vehicle_name({"vehicle_class": vehicle_class})
        return {
            "name": name or model_name,
            "model_name": model_name,
            "vehicle_class": vehicle_class,
            "engine_upgrade": int(getattr(vehicle, "engine_upgrade", 0)),
            "wheel_upgrade": int(getattr(vehicle, "wheel_upgrade", 0)),
            "health": float(getattr(vehicle, "health", vehicle.max_health)),
            "is_broken": bool(getattr(vehicle, "is_broken", False)),
        }

    def _garage_texts_for(language):
        return _GARAGE_TEXTS.get(language, _GARAGE_TEXTS["English"])

    def _render_city_snapshot_for_fade():
        nonlocal off_x, off_y
        off_x, off_y = camera.follow((car if in_car else atom).pos)
        frame_renderer.begin_frame()

        def draw_city_background():
            screen.fill((30, 30, 30))
            screen.blit(world_bg, (off_x, off_y))

        def draw_city_world():
            for parked_car in parked_cars:
                parked_car.draw(screen, off_x, off_y)
            car.draw(screen, off_x, off_y)
            draw_car_smoke(screen, car, off_x, off_y)
            for npc in npc_cars:
                npc.draw(screen, off_x, off_y)
            for driver in fleeing_drivers:
                driver.draw(screen, off_x, off_y)
            for pedestrian in ambient_pedestrians:
                pedestrian.draw(screen, off_x, off_y)
            for officer in hostile_officers:
                officer.draw(screen, off_x, off_y)
            for projectile in projectiles:
                projectile.draw(screen, off_x, off_y)
            night_delivery.draw_world(screen, off_x, off_y)
            if in_car:
                return
            screen_position = camera.world_to_screen(atom.pos)
            draw_atom_character(
                screen, screen_position.x, screen_position.y, atom_img, atom.angle
            )

        def draw_city_lighting():
            ambient = get_ambient_color(game_time)
            if ambient[3] > 0:
                night_overlay.fill(ambient)
                screen.blit(night_overlay, (0, 0))
            weather.draw(screen)

        frame_renderer.submit(RenderLayer.BACKGROUND, draw_city_background)
        frame_renderer.submit(RenderLayer.DECALS, draw_blood_decals)
        frame_renderer.submit(RenderLayer.WORLD, draw_city_world)
        frame_renderer.submit(RenderLayer.LIGHTING, draw_city_lighting)
        frame_renderer.render(
            world_zoom=CITY_CAMERA_ZOOM,
            focus=camera.world_to_screen((car if in_car else atom).pos),
        )

    def park_vehicle_with_fade():
        nonlocal car, in_car
        if len(garage_cars) >= 5:
            return "FULL"
        fade_screen(screen, True, duration=0.35)
        current_record = car_record(car)
        garage_cars.append(current_record)
        in_car = False
        car.pos.update(-1000, -1000)
        car.speed = 0
        car.motion_velocity.update(0, 0)
        atom.pos.update(_constants.GARAGE_POS[0], 2410)
        if night_delivery is not None and night_delivery.companion is not None:
            night_delivery.companion.eject_from_car((atom.pos.x + 28, atom.pos.y))
        interaction_prompt_alphas.clear()
        _render_city_snapshot_for_fade()
        fade_screen(screen, False, duration=0.35)
        keyboard._pressed_scancodes.clear()
        pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP])
        return "CONTINUE"

    def _take_vehicle_from_garage(stored):
        nonlocal car, in_car
        car.vehicle_class = stored.get("vehicle_class", "sport")
        car.apply_vehicle_profile(car.vehicle_class)
        car.is_police = car.vehicle_class == "stolen-police"
        car.image = _garage_vehicle_image(car.vehicle_class)
        car.original_image = car.image.copy()
        car.engine_upgrade = int(stored.get("engine_upgrade", 0))
        car.wheel_upgrade = int(stored.get("wheel_upgrade", 0))
        car.health = min(float(stored.get("health", car.max_health)), car.max_health)
        car.is_broken = bool(stored.get("is_broken", False))
        apply_car_upgrades(car)
        car.pos.update(_constants.GARAGE_POS[0], 2344)
        car.angle = 270
        car.speed = 0
        car.motion_velocity.update(0, 0)
        atom.pos.update(_constants.GARAGE_POS[0], 2410)
        in_car = True

    def _draw_garage_menu_frame(selected_index):
        gt = _garage_texts_for(languages[settings['lang_idx']])
        engine_names = gt["engine_tiers"]
        wheel_names = gt["wheel_tiers"]
        vehicle_weights = {
            vehicle_class: int(profile["mass"])
            for vehicle_class, profile in _constants.VEHICLE_CONFIGS.items()
        }
        engine_prices = (250, 500, 900, 1400, 2100)
        wheel_prices = (180, 400, 750, 1200, 1800)
        screen.fill((20, 18, 16))
        selected_car = (
            garage_cars[selected_index]
            if garage_cars and 0 <= selected_index < len(garage_cars)
            else None
        )
        title_text = _garage_vehicle_name(selected_car) if selected_car else gt["empty"]
        title = load_display_font(38).render(title_text, True, (238, 164, 47))
        title_rect = title.get_rect(center=(screen.get_width() // 2, 55))
        screen.blit(title, title_rect)
        _ui_polish.draw_accent_rule(
            screen,
            title_rect.centerx - min(160, title_rect.width // 2),
            title_rect.bottom + 6,
            min(320, max(80, title_rect.width)),
        )
        engine_level = max(0, min(5, int(selected_car.get("engine_upgrade", 0)))) if selected_car else 0
        wheel_level = max(0, min(5, int(selected_car.get("wheel_upgrade", 0)))) if selected_car else 0
        preview = pygame.Surface((440, 300), pygame.SRCALPHA)
        preview.fill((34, 34, 39))
        if selected_car:
            preview_image = _garage_vehicle_image(
                selected_car.get("vehicle_class", "sport")
            )
            preview_image = pygame.transform.smoothscale(preview_image, (384, 192))
            preview.blit(preview_image, preview_image.get_rect(center=preview.get_rect().center))
        screen.blit(preview, (55, 130))
        specs = (
            [
                f"{gt['vehicle']}: {selected_car.get('name', gt['vehicle'])}",
                f"{gt['engine']}: {engine_names[engine_level]}",
                f"{gt['wheels']}: {wheel_names[wheel_level]}",
                f"{gt['weight']}: {vehicle_weights.get(selected_car.get('vehicle_class'), 1600)} {gt['kg']}",
                f"{gt['max_speed']}: {16.25 + engine_level * 0.8:.1f}",
                f"{gt['handling']}: {0.82 + wheel_level * 0.025:.2f}",
                f"{gt['health']}: {int(selected_car.get('health', 180))}",
                f"{gt['money']}: {money} {gt['uah']}",
            ]
            if selected_car
            else [gt["no_vehicles"], gt["leave_hint"]]
        )
        for index, text in enumerate(specs):
            screen.blit(small_font.render(text, True, (230, 230, 230)), (550, 125 + index * 32))

        buttons = [
            pygame.Rect(550, 390, 300, 42),
            pygame.Rect(550, 440, 300, 42),
            pygame.Rect(550, 490, 300, 42),
            pygame.Rect(550, 540, 300, 42),
        ]
        levels = (engine_level, wheel_level)
        eng_cost = engine_prices[levels[0]] if levels[0] < 5 else gt["max"]
        wheel_cost = wheel_prices[levels[1]] if levels[1] < 5 else gt["max"]
        eng_next = engine_names[min(levels[0] + 1, 5)]
        wheel_next = wheel_names[min(levels[1] + 1, 5)]
        labels = (
            f"{gt['engine']}: {eng_next} ({eng_cost} {gt['uah']})",
            f"{gt['wheels']}: {wheel_next} ({wheel_cost} {gt['uah']})",
            gt["take"],
            gt["leave"],
        )
        for button_index, (rect, label) in enumerate(zip(buttons, labels)):
            if selected_car or button_index == 3:
                pygame.draw.rect(screen, (76, 52, 31), rect, border_radius=5)
                screen.blit(small_font.render(label, True, (255, 255, 255)), (rect.x + 12, rect.y + 11))
        screen.blit(
            small_font.render(gt["controls"], True, (180, 180, 180)),
            (55, screen.get_height() - 42),
        )
        return selected_car, buttons, engine_prices, wheel_prices

    def garage_menu(park_current=False):
        nonlocal car, in_car, money, total_spent
        if park_current:
            if tutorial:
                tutorial["garage_used"] = True
            return park_vehicle_with_fade()
        if tutorial:
            tutorial["garage_used"] = True
        selected = len(garage_cars) - 1 if garage_cars else 0
        menu_clock = pygame.time.Clock()
        fade_screen(screen, True, duration=0.25)
        first_frame = True
        while True:
            selected_car, buttons, engine_prices, wheel_prices = _draw_garage_menu_frame(selected)
            if first_frame:
                fade_menu_in(screen, duration=0.25)
                first_frame = False
            else:
                pygame.display.flip()

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return "EXIT"
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        fade_screen(screen, True, duration=0.2)
                        _render_city_snapshot_for_fade()
                        fade_screen(screen, False, duration=0.25)
                        interaction_prompt_alphas.clear()
                        keyboard._pressed_scancodes.clear()
                        pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP])
                        return "CONTINUE"
                    garage_action = _garage_key_action(event, keyboard)
                    if garage_cars and garage_action in (
                        "previous_vehicle", "next_vehicle"
                    ):
                        direction = 1 if garage_action == "next_vehicle" else -1
                        selected = (selected + direction) % len(garage_cars)
                    elif (keyboard.matches(event, pygame.K_e) or event.key in (pygame.K_RETURN, pygame.K_KP_ENTER)) and selected_car:
                        stored = garage_cars.pop(selected)
                        _take_vehicle_from_garage(stored)
                        fade_screen(screen, True, duration=0.2)
                        _render_city_snapshot_for_fade()
                        fade_screen(screen, False, duration=0.25)
                        interaction_prompt_alphas.clear()
                        keyboard._pressed_scancodes.clear()
                        pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP])
                        return "CONTINUE"
                    elif selected_car and garage_action == "engine_upgrade":
                        level = int(selected_car.get("engine_upgrade", 0))
                        if level < 5 and money >= engine_prices[level]:
                            money -= engine_prices[level]
                            total_spent += engine_prices[level]
                            selected_car["engine_upgrade"] = level + 1
                            if tutorial:
                                tutorial["upgraded_car"] = True
                                tutorial["garage_used"] = True
                    elif selected_car and garage_action == "wheel_upgrade":
                        level = int(selected_car.get("wheel_upgrade", 0))
                        if level < 5 and money >= wheel_prices[level]:
                            money -= wheel_prices[level]
                            total_spent += wheel_prices[level]
                            selected_car["wheel_upgrade"] = level + 1
                            if tutorial:
                                tutorial["upgraded_car"] = True
                                tutorial["garage_used"] = True
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    for button_index, rect in enumerate(buttons):
                        if rect.collidepoint(event.pos):
                            if button_index == 0 and selected_car:
                                level = int(selected_car.get("engine_upgrade", 0))
                                if level < 5 and money >= engine_prices[level]:
                                    money -= engine_prices[level]
                                    total_spent += engine_prices[level]
                                    selected_car["engine_upgrade"] = level + 1
                                    if tutorial:
                                        tutorial["upgraded_car"] = True
                                        tutorial["garage_used"] = True
                            elif button_index == 1 and selected_car:
                                level = int(selected_car.get("wheel_upgrade", 0))
                                if level < 5 and money >= wheel_prices[level]:
                                    money -= wheel_prices[level]
                                    total_spent += wheel_prices[level]
                                    selected_car["wheel_upgrade"] = level + 1
                                    if tutorial:
                                        tutorial["upgraded_car"] = True
                                        tutorial["garage_used"] = True
                            elif button_index == 2 and selected_car:
                                stored = garage_cars.pop(selected)
                                _take_vehicle_from_garage(stored)
                                if tutorial:
                                    tutorial["garage_used"] = True
                                fade_screen(screen, True, duration=0.2)
                                _render_city_snapshot_for_fade()
                                fade_screen(screen, False, duration=0.25)
                                interaction_prompt_alphas.clear()
                                keyboard._pressed_scancodes.clear()
                                pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP])
                                return "CONTINUE"
                            elif button_index == 3:
                                fade_screen(screen, True, duration=0.2)
                                _render_city_snapshot_for_fade()
                                fade_screen(screen, False, duration=0.25)
                                interaction_prompt_alphas.clear()
                                keyboard._pressed_scancodes.clear()
                                pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP])
                                return "CONTINUE"
            menu_clock.tick(FPS)

    _gunshop_music = None
    _gunshop_music_channel = None

    def _ensure_gunshop_music():
        nonlocal _gunshop_music, _gunshop_music_channel
        # In-car radio and the shop track share the audio stage: radio stops here.
        radio.pause()
        if _gunshop_music_channel is not None and _gunshop_music_channel.get_busy():
            return
        if _gunshop_music is None:
            try:
                _gunshop_music = pygame.mixer.Sound(
                    str(_ASSET_ROOT / "radio" / "gunshop" / "malt_shop_bop.mp3")
                )
            except (pygame.error, OSError):
                return
        try:
            volume = 0.5 * max(0.0, min(1.0, float(_audio_settings.get("music_volume", 0.2))))
            _gunshop_music.set_volume(volume)
            _gunshop_music_channel = _gunshop_music.play(loops=-1)
        except pygame.error:
            _gunshop_music_channel = None

    def _stop_gunshop_music():
        nonlocal _gunshop_music_channel
        if _gunshop_music_channel is not None:
            try:
                _gunshop_music_channel.stop()
            except (pygame.error, AttributeError):
                pass
            _gunshop_music_channel = None

    def _owned_firearm_types():
        types = set()
        for item in weapons.carried_firearms:
            if item.get("type") in WeaponWheel.FIREARM_TYPES:
                types.add(item["type"])
        for item in getattr(weapons, "home_storage", []):
            if item.get("type") in WeaponWheel.FIREARM_TYPES:
                types.add(item["type"])
        for items in getattr(weapons, "car_storage", {}).values():
            for item in items:
                if item.get("type") in WeaponWheel.FIREARM_TYPES:
                    types.add(item["type"])
        for item in getattr(weapons, "carrying_out", []):
            if item.get("type") in WeaponWheel.FIREARM_TYPES:
                types.add(item["type"])
        return sorted(types, key=lambda x: WeaponWheel.FIREARM_TYPES.index(x) if x in WeaponWheel.FIREARM_TYPES else 99)

    def _gunshop_buy_ammo_menu():
        nonlocal money, total_spent
        price_per_pack = {
            "pistol": 120, "uzi": 180, "shotgun": 220,
            "rifle": 350, "machinegun": 550,
        }
        pack_size = {
            "pistol": 7, "uzi": 30, "shotgun": 5,
            "rifle": 30, "machinegun": 50,
        }
        mod_titles = {
            "extended_magazine": "gunshop_extended_magazine",
            "quick_extractor": "gunshop_quick_extractor",
            "silencer": "gunshop_silencer",
            "collimator": "gunshop_collimator",
            "compensator": "gunshop_compensator",
            "reinforced_barrel": "gunshop_reinforced_barrel",
        }
        shop_weapons = ("pistol", "shotgun", "rifle", "machinegun", "uzi")
        clock_menu = pygame.time.Clock()
        sel = 0
        selected_weapon = None

        def display_name(wtype):
            return WeaponWheel.WEAPON_DISPLAY_NAMES[wtype]

        def build_options(labels):
            nonlocal selected_weapon
            if selected_weapon is None:
                options = []
                for wtype in shop_weapons:
                    owned = weapons.has_owned_firearm(wtype)
                    if owned:
                        status = labels.get("gunshop_owned", "Owned")
                        action = "select"
                        price = 0
                    elif wtype == "uzi":
                        status = labels.get(
                            "gunshop_home_pickup", "Find at home"
                        )
                        action = "select"
                        price = 0
                    else:
                        status = f"{labels.get('gunshop_buy', 'Buy')}: {WeaponWheel.WEAPON_PRICES[wtype]} ₭"
                        action = "select"
                        price = 0
                    options.append((
                        action, wtype, None, price, 0,
                        f"{display_name(wtype)} — {status}",
                    ))
                options.append(("back", None, None, 0, 0, labels.get("back", "Back")))
                return options

            wtype = selected_weapon
            name = display_name(wtype)
            owned = weapons.has_owned_firearm(wtype)
            options = []
            if owned:
                options.append((
                    "noop", wtype, None, 0, 0,
                    f"{name}: {labels.get('gunshop_purchased', 'Purchased')}",
                ))
                reserve = weapons.reserve_ammo_by_weapon.get(wtype, 0)
                max_reserve = WeaponWheel.WEAPON_STATS[wtype]["reserve_max"]
                amount = min(pack_size[wtype], max(0, max_reserve - reserve))
                ammo_label = labels.get("gunshop_ammo", "Buy ammo")
                if amount <= 0:
                    ammo_text = (
                        f"{name}: {labels.get('gunshop_max_ammo', 'Max. ammo')} "
                        f"({reserve}/{max_reserve})"
                    )
                else:
                    ammo_text = (
                        f"{ammo_label} — {name}: +{amount} "
                        f"({reserve}/{max_reserve}) · {price_per_pack[wtype]} ₭"
                    )
                options.append((
                    "ammo", wtype, None, price_per_pack[wtype], amount,
                    ammo_text,
                ))
                item = weapons.item_locations(wtype)[0]
                installed = set(item.get("mods", ()))
                upgrades = (
                    "quick_extractor" if wtype == "shotgun"
                    else "extended_magazine",
                    "silencer",
                    "collimator",
                    "compensator",
                    "reinforced_barrel",
                )
                for mod in upgrades:
                    title = labels.get(mod_titles[mod], mod.replace("_", " ").title())
                    price = WeaponWheel.MOD_PRICES[mod]
                    if mod in installed:
                        text = f"{title}: {labels.get('gunshop_installed', 'Installed')}"
                        action = "noop"
                    else:
                        text = (
                            f"{labels.get('gunshop_install', 'Install')} "
                            f"{title} · {price} ₭"
                        )
                        action = "mod"
                    options.append((action, wtype, mod, price, 0, text))
            else:
                price = WeaponWheel.WEAPON_PRICES[wtype]
                if wtype == "uzi":
                    text = f"{name}: {labels.get('gunshop_home_pickup', 'Find at home')}"
                    action = "noop"
                elif len(weapons.home_storage) >= 7 and not _can_take_to_carried(
                    {"type": wtype}
                ):
                    text = labels.get("gunshop_storage_full", "Storage full")
                    action = "noop"
                else:
                    text = (
                        f"{labels.get('gunshop_buy', 'Buy')} {name} · {price} ₭"
                    )
                    action = "buy"
                options.append((action, wtype, None, price, 0, text))
            options.append((
                "back", None, None, 0, 0, labels.get("back", "Back")
            ))
            return options

        def activate(option):
            nonlocal money, total_spent, selected_weapon
            action, wtype, mod, price, amount, _text = option
            if action == "back":
                selected_weapon = None
                return
            if action == "select":
                selected_weapon = wtype
                return
            if action == "buy" and money >= price:
                stats = WeaponWheel.WEAPON_STATS[wtype]
                item = {
                    "type": wtype,
                    "ammo": stats["mag_size"],
                    "reserve": 0,
                    "mods": [],
                }
                if _can_take_to_carried(item):
                    weapons.carried_firearms.append(item)
                elif len(weapons.home_storage) < 7:
                    weapons.home_storage.append(item)
                else:
                    return
                weapons.ammo_by_weapon[wtype] = item["ammo"]
                weapons.reserve_ammo_by_weapon[wtype] = 0
                money -= price
                total_spent += price
                if tutorial:
                    tutorial["visited_gunshop"] = True
            elif action == "ammo" and amount > 0 and money >= price:
                money -= price
                total_spent += price
                weapons.update_weapon_reserve(
                    wtype,
                    weapons.reserve_ammo_by_weapon.get(wtype, 0) + amount,
                )
                if tutorial:
                    tutorial["bought_ammo"] = True
                    tutorial["visited_gunshop"] = True
            elif action == "mod" and money >= price:
                if weapons.install_mod(wtype, mod):
                    money -= price
                    total_spent += price

        while True:
            gt_lang = languages[settings['lang_idx']]
            labels = translations.get(gt_lang, translations["English"])
            options = build_options(labels)
            sel = min(sel, len(options) - 1)
            screen.fill((18, 12, 10))
            title = load_display_font(38).render(labels.get("gunshop_title", "Gun Shop"), True, (238, 164, 47))
            screen.blit(title, (40, 30))
            money_txt = small_font.render(f"{money} ₭", True, (255,255,255))
            screen.blit(money_txt, (40, 90))
            rects = []
            for i, option in enumerate(options):
                text = option[-1]
                color = (212, 91, 18) if i == sel else (255,255,255)
                rendered = small_font.render(text, True, color)
                r = rendered.get_rect(topleft=(50, 140 + i*60))
                rects.append(r)
                screen.blit(rendered, r)
            pygame.display.flip()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return "EXIT"
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return "BACK"
                    if event.key == pygame.K_UP:
                        sel = (sel - 1) % len(options)
                    elif event.key == pygame.K_DOWN:
                        sel = (sel + 1) % len(options)
                    elif keyboard.matches(event, pygame.K_e) or event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        if options[sel][0] == "back" and selected_weapon is None:
                            return "BACK"
                        activate(options[sel])
                        sel = 0
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    for i, r in enumerate(rects):
                        if r.collidepoint(event.pos):
                            sel = i
                            if options[sel][0] == "back" and selected_weapon is None:
                                return "BACK"
                            activate(options[sel])
                            sel = 0
            clock_menu.tick(FPS)

    def _weapon_item_label(item, labels):
        if not item:
            return "-"
        wtype = item.get("type")
        name = labels.get(wtype, str(wtype).title())
        if wtype == "knife":
            return f"{name}"
        stats = WeaponWheel.WEAPON_STATS.get(wtype, {})
        mag = item.get("ammo", stats.get("mag_size", 0))
        res = item.get("reserve", 0)
        return f"{name} ({mag}/{res})"

    def _can_take_to_carried(item):
        return weapons.can_take_to_carried(item)

    def _car_trunk_point(vehicle):
        # rear of car in world coords
        return _engine_interactions.car_trunk_point(vehicle)

    def _near_car_trunk():
        return _engine_interactions.find_nearby_car_trunk(
            atom, car, parked_cars, in_car=in_car
        )

    def _storage_menu_ui(title_key, title_fallback, left_key, left_items, left_capacity_text, right_items, on_take, on_store, *, compact=False):
        sel = 0
        mode = "left"
        clock_menu = pygame.time.Clock()
        bg = screen.copy()
        panel_w = 560 if compact else 620
        panel_h = 360 if compact else 400
        panel = pygame.Rect(0, 0, panel_w, panel_h)
        panel.center = (screen.get_width() // 2, screen.get_height() // 2)
        title_font = load_display_font(34 if compact else 38)
        head_font = _cached_ui_font(None, 22, bold=True)
        item_font = _cached_ui_font(None, 22)
        hint_font = _cached_ui_font(None, 18)

        while True:
            gt_lang = languages[settings['lang_idx']]
            labels = translations.get(gt_lang, translations["English"])
            carried = right_items()
            items = left_items() if mode == "left" else carried
            if items:
                sel = max(0, min(sel, len(items) - 1))
            else:
                sel = 0

            screen.blit(bg, (0, 0))
            dim = pygame.Surface(screen.get_size(), pygame.SRCALPHA)
            dim.fill((0, 0, 0, 140))
            screen.blit(dim, (0, 0))

            panel_surf = pygame.Surface((panel.width, panel.height), pygame.SRCALPHA)
            panel_surf.fill((22, 18, 16, 235))
            screen.blit(panel_surf, panel.topleft)
            pygame.draw.rect(screen, (70, 52, 38), panel, 2, border_radius=14)
            pygame.draw.rect(screen, (212, 91, 18), (panel.x, panel.y, panel.width, 4), border_radius=14)

            title_s = title_font.render(labels.get(title_key, title_fallback), True, (245, 220, 180))
            screen.blit(title_s, (panel.x + 20, panel.y + 14))
            _ui_polish.draw_accent_rule(screen, panel.x + 20, title_s.get_height() + panel.y + 19,
                                        min(280, title_s.get_width() + 8))

            col_gap = 14
            col_w = (panel.width - 40 - col_gap) // 2
            left_col = pygame.Rect(panel.x + 20, panel.y + 62, col_w, panel.height - 110)
            right_col = pygame.Rect(left_col.right + col_gap, panel.y + 62, col_w, panel.height - 110)
            for col, name, count_txt, active in (
                (left_col, labels.get(left_key, title_fallback), left_capacity_text(), mode == "left"),
                (right_col, labels.get("carried", labels.get("inventory", "Carried")), f"{len(carried)}", mode == "right"),
            ):
                c = pygame.Surface((col.width, col.height), pygame.SRCALPHA)
                c.fill((255, 255, 255, 18) if active else (255, 255, 255, 8))
                screen.blit(c, col.topleft)
                pygame.draw.rect(screen, (212, 91, 18) if active else (80, 70, 62), col, 2 if active else 1, border_radius=10)
                header = head_font.render(f"{name}  {count_txt}", True, (255, 230, 190) if active else (210, 200, 190))
                screen.blit(header, (col.x + 12, col.y + 10))
                pygame.draw.line(screen, (90, 75, 62), (col.x + 10, col.y + 38), (col.right - 10, col.y + 38), 1)

            def draw_items(col, col_items, active):
                row_h = 34
                visible = max(1, (col.height - 52) // row_h)
                start = 0
                if sel >= visible:
                    start = sel - visible + 1
                for i in range(visible):
                    idx = start + i
                    ry = col.y + 46 + i * row_h
                    row_rect = pygame.Rect(col.x + 8, ry, col.width - 16, row_h - 4)
                    text = _weapon_item_label(col_items[idx], labels) if idx < len(col_items) else ("—" if i == 0 and not col_items else "")
                    if not text:
                        continue
                    if active and idx == sel and idx < len(col_items):
                        pygame.draw.rect(screen, (212, 91, 18), row_rect, border_radius=8)
                        pygame.draw.rect(screen, (255, 170, 90), row_rect, 1, border_radius=8)
                        tcolor = (25, 15, 10)
                    elif idx < len(col_items):
                        pygame.draw.rect(screen, (45, 38, 33), row_rect, border_radius=8)
                        tcolor = (235, 230, 225)
                    else:
                        tcolor = (120, 110, 100)
                    ts = item_font.render(text, True, tcolor)
                    screen.blit(ts, (row_rect.x + 10, row_rect.y + 4))

            draw_items(left_col, left_items(), mode == "left")
            draw_items(right_col, carried, mode == "right")

            hint_text = labels.get("storage_hint", "Tab: switch   Enter/E: move   Esc: close")
            hint_s = hint_font.render(hint_text, True, (190, 185, 180))
            screen.blit(hint_s, (panel.centerx - hint_s.get_width() // 2, panel.bottom - 32))

            pygame.display.flip()
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return "EXIT"
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return "BACK"
                    if event.key == pygame.K_TAB:
                        mode = "right" if mode == "left" else "left"
                        sel = 0
                    elif event.key == pygame.K_UP:
                        cur = left_items() if mode == "left" else right_items()
                        if cur:
                            sel = (sel - 1) % len(cur)
                    elif event.key == pygame.K_DOWN:
                        cur = left_items() if mode == "left" else right_items()
                        if cur:
                            sel = (sel + 1) % len(cur)
                    elif keyboard.matches(event, pygame.K_e) or event.key == pygame.K_RETURN:
                        if mode == "left":
                            cur = left_items()
                            if sel < len(cur):
                                on_take(sel)
                                sel = max(0, sel)
                        else:
                            cur = right_items()
                            if sel < len(cur):
                                on_store(sel)
                                sel = 0
            clock_menu.tick(FPS)

    def _trunk_menu(storage_key):
        if storage_key not in weapons.car_storage:
            weapons.car_storage[storage_key] = []

        def left_items():
            return weapons.car_storage[storage_key]

        def right_items():
            carried_items = list(weapons.carried_firearms)
            if weapons.carried_knife:
                carried_items.append({"type": "knife"})
            return carried_items

        def on_take(index):
            trunk = weapons.car_storage[storage_key]
            if index >= len(trunk):
                return
            item = trunk[index]
            if not _can_take_to_carried(item):
                return
            taken = trunk.pop(index)
            if taken["type"] == "knife":
                weapons.carried_knife = True
            else:
                weapons.carried_firearms.append(taken)
                weapons.ammo_by_weapon[taken["type"]] = taken["ammo"]
                weapons.reserve_ammo_by_weapon[taken["type"]] = taken["reserve"]
            if weapons.selected == "none":
                weapons.selected = taken["type"]
            weapons._sync_selected_counts()

        def on_store(index):
            trunk = weapons.car_storage[storage_key]
            carried_items = right_items()
            if index >= len(carried_items):
                return
            item = carried_items[index]
            if item["type"] == "knife":
                weapons.carried_knife = False
                trunk.append({"type": "knife"})
                if weapons.selected == "knife":
                    weapons.selected = weapons.carried_firearms[0]["type"] if weapons.carried_firearms else "none"
            else:
                for idx, cf in enumerate(weapons.carried_firearms):
                    if cf is item or (cf.get("type") == item.get("type") and cf.get("ammo") == item.get("ammo") and cf.get("reserve") == item.get("reserve")):
                        removed = weapons.carried_firearms.pop(idx)
                        removed["ammo"] = weapons.ammo_by_weapon.get(removed["type"], removed.get("ammo", 0))
                        removed["reserve"] = weapons.reserve_ammo_by_weapon.get(removed["type"], removed.get("reserve", 0))
                        trunk.append(removed)
                        if weapons.selected == removed["type"]:
                            weapons.selected = weapons.carried_firearms[0]["type"] if weapons.carried_firearms else ("knife" if weapons.carried_knife else "none")
                        break
            weapons._sync_selected_counts()

        return _storage_menu_ui(
            "trunk", "Trunk", "trunk",
            left_items, lambda: f"{len(weapons.car_storage[storage_key])}",
            right_items, on_take, on_store, compact=True,
        )

    def _nightstand_menu():
        def left_items():
            return weapons.home_storage

        def right_items():
            carried_items = list(weapons.carried_firearms)
            if weapons.carried_knife:
                carried_items.append({"type": "knife"})
            return carried_items

        def on_take(index):
            storage = weapons.home_storage
            if index >= len(storage):
                return
            item = storage[index]
            if not _can_take_to_carried(item):
                return
            taken = storage.pop(index)
            if taken["type"] == "knife":
                weapons.carried_knife = True
            else:
                weapons.carried_firearms.append(taken)
                weapons.ammo_by_weapon[taken["type"]] = taken["ammo"]
                weapons.reserve_ammo_by_weapon[taken["type"]] = taken["reserve"]
            if weapons.selected == "none":
                weapons.selected = taken["type"]
            weapons._sync_selected_counts()

        def on_store(index):
            storage = weapons.home_storage
            if len(storage) >= 7:
                return
            carried_items = right_items()
            if index >= len(carried_items):
                return
            item = carried_items[index]
            if item["type"] == "knife":
                weapons.carried_knife = False
                storage.append({"type": "knife"})
                if weapons.selected == "knife":
                    weapons.selected = weapons.carried_firearms[0]["type"] if weapons.carried_firearms else "none"
            else:
                for idx, cf in enumerate(weapons.carried_firearms):
                    if cf is item or (cf.get("type") == item.get("type") and cf.get("ammo") == item.get("ammo") and cf.get("reserve") == item.get("reserve")):
                        removed = weapons.carried_firearms.pop(idx)
                        removed["ammo"] = weapons.ammo_by_weapon.get(removed["type"], removed.get("ammo", 0))
                        removed["reserve"] = weapons.reserve_ammo_by_weapon.get(removed["type"], removed.get("reserve", 0))
                        storage.append(removed)
                        if weapons.selected == removed["type"]:
                            weapons.selected = weapons.carried_firearms[0]["type"] if weapons.carried_firearms else ("knife" if weapons.carried_knife else "none")
                        break
            weapons._sync_selected_counts()

        return _storage_menu_ui(
            "nightstand", "Nightstand", "nightstand",
            left_items, lambda: f"{len(weapons.home_storage)}/7",
            right_items, on_take, on_store, compact=True,
        )

    last_completed_mission = game_save.get("last_mission", "Вільний режим") if game_save else "Вільний режим"

    def completed_quests():
        manager = story_runtime.quest_manager if story_runtime is not None else quest_manager
        if manager is None:
            return set()
        return {key for key, progress in manager.progress.items() if progress.state == "completed"}

    completed_quest_ids = completed_quests()

    def get_current_game_state():
        active_quest_manager = (
            story_runtime.quest_manager
            if story_runtime is not None and getattr(story_runtime, "quest_manager", None) is not None
            else quest_manager
        )
        quest_state = (
            active_quest_manager.to_save_data() if active_quest_manager is not None else None
        )
        data = build_game_state_data(
            game_state,
            atom,
            atom_h,
            car,
            weapons,
            wanted,
            honor_and_respect,
            money,
            total_earned,
            total_spent,
            game_time,
            collected_treasures,
            distance_since_crash,
            current_drift_distance,
            survival,
            garage_cars,
            shop_income_day,
            quest_state=quest_state,
            night_delivery_state=night_delivery.state(),
        )
        data["last_mission"] = last_completed_mission
        if night_delivery.stage != night_delivery.STAGE_NOT_STARTED and not night_delivery.done:
            data["mission_title"] = "Нічна доставка"
        elif active_quest_manager is not None:
            active = sorted(key for key, progress in active_quest_manager.progress.items()
                            if progress.state == "active")
            if active:
                data["mission_title"] = active_quest_manager.definitions[active[0]].title
        return data

    def _advance_game_time(minutes):
        nonlocal game_time, shop_income_day, money, total_earned, money_history
        prev = float(game_time)
        total = prev + float(minutes)
        days = int(total // 1440)
        game_time = total % 1440
        if days > 0 and not tutorial_mode:
            city_news.advance_day(traffic_patrol_policy.day_had_crime, days)
            traffic_patrol_policy.advance_days(days)
            income = 100 * days
            money += income
            total_earned += income
            shop_income_day += days
            wanted.city_news_day = shop_income_day
            money_history.append((f"+{income}", "shop_income"))

    running = True
    frame_clock.reset()
    interaction_prompt_alphas: dict[str, dict] = {}
    PROMPT_FADE_SPEED = 10.0  # alpha units per frame_scale tick (~0.25s fade)
    while running:
        frame_scale = frame_clock.tick(clock, FPS)
        target = car if in_car else atom
        off_x = off_y = 0
        traffic_timer += frame_scale / 60
        if traffic_timer > 5:  # Switch the traffic-light phase every five seconds.
            traffic_state = "GREEN" if traffic_state == "RED" else "RED"
            traffic_timer = 0
        phone_y_offset += (target_y - phone_y_offset) * (1 - (5 / 6) ** frame_scale)
        # Update the phone slide animation before drawing it.
        target_y = 0.0 if phone_active else 450.0
        current_lang_name = languages[settings['lang_idx']]
        if game_state == "GUNSHOP":
            _ensure_gunshop_music()
        else:
            _stop_gunshop_music()
        t = translations.get(current_lang_name, translations["English"])
        keys = keyboard
        # One real second advances one in-game minute; survival uses that same clock.
        game_minute_delta = frame_scale / 60
        _advance_game_time(game_minute_delta)
        survival.advance(game_minute_delta, atom)
        weather.update(frame_scale)
        traffic.set_weather_grip(weather.grip_multiplier)
        if wanted_notice and time.perf_counter() > wanted_notice_until:
            wanted_notice = ""

        # Foundation hook: allow future quests/story UI to poll conditions each frame.
        story_snapshot = None
        _quest_hook_logger = logging.getLogger(__name__)
        try:
            if story_runtime is not None:
                _snapshot_builder = globals().get("build_story_snapshot")
                if not callable(_snapshot_builder):
                    try:
                        from story_runtime import build_story_snapshot as _snapshot_builder
                    except Exception:
                        _snapshot_builder = None
                snapshot_extra = {
                    "distance_since_crash": distance_since_crash,
                    "current_drift_distance": current_drift_distance,
                    "phone_open": phone_active,
                    "dialogue_active": bool(getattr(getattr(story_runtime, "dialogue", None), "active", False)),
                    "flags": getattr(story_runtime, "flags", None),
                }
                if callable(_snapshot_builder):
                    try:
                        story_snapshot = _snapshot_builder(
                            game_state=game_state,
                            atom=atom,
                            car=car,
                            atom_h=atom_h,
                            in_car=in_car,
                            money=money,
                            wanted=wanted,
                            honor_and_respect=honor_and_respect,
                            weapons=weapons,
                            survival=survival,
                            game_time=game_time,
                            collected_treasures=collected_treasures,
                            **snapshot_extra,
                        )
                    except TypeError:
                        # Backward-compatible with older snapshot builders.
                        story_snapshot = _snapshot_builder(
                            game_state=game_state,
                            atom=atom,
                            car=car,
                            atom_h=atom_h,
                            in_car=in_car,
                            money=money,
                            wanted=wanted,
                            honor_and_respect=honor_and_respect,
                            weapons=weapons,
                            survival=survival,
                            game_time=game_time,
                            collected_treasures=collected_treasures,
                        )
                        if isinstance(story_snapshot, dict):
                            story_snapshot.update({k: v for k, v in snapshot_extra.items() if v is not None})
                if story_snapshot is None:
                    story_snapshot = _engine_quest_hooks.build_quest_game_snapshot(
                        game_state=game_state,
                        atom=atom,
                        car=car,
                        atom_h=atom_h,
                        in_car=in_car,
                        money=money,
                        wanted=wanted,
                        honor_and_respect=honor_and_respect,
                        weapons=weapons,
                        survival=survival,
                        game_time=game_time,
                        collected_treasures=collected_treasures,
                        extra=snapshot_extra,
                    )
                story_runtime.update(
                    story_snapshot,
                    dt_seconds=frame_scale / 60.0,
                    frame_scale=frame_scale,
                )
            elif quest_manager is not None:
                try:
                    from quests import QuestContext as _QuestContext
                except Exception:
                    _QuestContext = globals().get("QuestContext")
                if _QuestContext is not None:
                    snapshot = _engine_quest_hooks.build_quest_game_snapshot(
                        game_state=game_state,
                        atom=atom,
                        car=car,
                        atom_h=atom_h,
                        in_car=in_car,
                        money=money,
                        wanted=wanted,
                        honor_and_respect=honor_and_respect,
                        weapons=weapons,
                        survival=survival,
                        game_time=game_time,
                        collected_treasures=collected_treasures,
                        extra={
                            "distance_since_crash": distance_since_crash,
                            "current_drift_distance": current_drift_distance,
                        },
                    )
                    _engine_quest_hooks.update_quest_manager(
                        quest_manager, _QuestContext, snapshot, dt=frame_scale
                    )
        except Exception:
            _quest_hook_logger.debug("story/quest update hook failed", exc_info=True)
            story_snapshot = None

        newly_completed = completed_quests() - completed_quest_ids
        if newly_completed:
            completed_quest_ids.update(newly_completed)
            manager = story_runtime.quest_manager if story_runtime is not None else quest_manager
            last_completed_mission = manager.definitions[sorted(newly_completed)[-1]].title
            if not tutorial_mode and settings.get("autosave_enabled", True):
                try:
                    save_system.save_autosave(get_current_game_state())
                except OSError:
                    _log.exception("Could not autosave completed quest")

        # GTA-style: keep GPS pointed at the current story objective when it changes.
        if story_runtime is not None:
            try:
                tracker = getattr(story_runtime, "tracker_state", None)
                primary = tracker.primary_objective() if tracker is not None else None
                target = (
                    (float(primary.target_position[0]), float(primary.target_position[1]))
                    if primary is not None and primary.target_position is not None else None
                )
                objective_key = (getattr(primary, "id", ""), target)
                if target is not None and objective_key != last_quest_gps_key:
                    if story_runtime.sync_gps_to_primary_objective(gps):
                        last_quest_gps_key = objective_key
            except Exception:
                _log.debug("story objective GPS sync failed", exc_info=True)

        _begin_vision_frame((car if in_car else atom).pos)
        frame_count += frame_scale
        if frame_count >= 60:
            traffic.analyze_traffic_jams(npc_cars)
            frame_count %= 60

        # Update weapon reload state
        weapons.update_reload()

        # 1. Process events.
        for event in pygame.event.get():
            if city_browser.open and event.type in (
                pygame.KEYDOWN, pygame.KEYUP, pygame.TEXTINPUT, pygame.TEXTEDITING,
                pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION,
                pygame.MOUSEWHEEL,
            ):
                city_browser.handle_event(event, screen.get_size())
                if not city_browser.open:
                    phone_active = False
                    current_app = 0
                    keyboard._pressed_scancodes.clear()
                continue
            keyboard.process_event(event)
            weapons.process_event(event, screen.get_size())
            if event.type == pygame.VIDEORESIZE:
                screen = apply_window_resize(event.size, settings)
                camera.resize(screen.get_size())
                full_map_img = pygame.transform.scale(original_nav_map, (WIDTH, HEIGHT))
                night_overlay = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
                wake_overlay = pygame.Surface(screen.get_size())
                save_settings(settings)
            if event.type == pygame.QUIT:
                if city_browser.open:
                    city_browser.close()
                save_last_session_stats()
                return "EXIT"
            if night_delivery.handle_event(
                event, keyboard, atom=atom, car=car,
                in_car=in_car, game_state=game_state,
            ):
                continue
            if fridge_menu_open:
                if event.type == pygame.KEYDOWN and not getattr(event, "repeat", False):
                    if event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                        fridge_menu_open = False
                    elif event.key in (pygame.K_UP, pygame.K_w):
                        fridge_selection = (fridge_selection - 1) % len(FRIDGE_FOODS)
                    elif event.key in (pygame.K_DOWN, pygame.K_s):
                        fridge_selection = (fridge_selection + 1) % len(FRIDGE_FOODS)
                    else:
                        number_keys = {
                            pygame.K_1: 0, pygame.K_KP1: 0,
                            pygame.K_2: 1, pygame.K_KP2: 1,
                            pygame.K_3: 2, pygame.K_KP3: 2,
                        }
                        selected_number = next(
                            (
                                index
                                for key, index in number_keys.items()
                                if event.key == key
                                or keyboard.matches(event, key)
                            ),
                            None,
                        )
                        if selected_number is not None:
                            fridge_selection = selected_number
                            if consume_fridge_food(survival, fridge_stock, fridge_selection):
                                fridge_menu_open = False
                                if tutorial:
                                    tutorial["fridge_used"] = True
                                phone_click_sfx.play()
                        elif keyboard.matches(event, pygame.K_e) or event.key in (
                            pygame.K_RETURN, pygame.K_KP_ENTER
                        ):
                            if consume_fridge_food(survival, fridge_stock, fridge_selection):
                                fridge_menu_open = False
                                if tutorial:
                                    tutorial["fridge_used"] = True
                                phone_click_sfx.play()
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    panel, rows, close_rect = fridge_menu_layout(screen.get_size())
                    clicked_row = next(
                        (index for index, row in enumerate(rows) if row.collidepoint(event.pos)),
                        None,
                    )
                    if close_rect.collidepoint(event.pos):
                        fridge_menu_open = False
                    elif clicked_row is None:
                        if not panel.collidepoint(event.pos):
                            fridge_menu_open = False
                    else:
                        fridge_selection = clicked_row
                        if consume_fridge_food(survival, fridge_stock, fridge_selection):
                            fridge_menu_open = False
                            phone_click_sfx.play()
                continue
            if event.type == pygame.KEYDOWN:
                entered_house_this_event = False
                # --- Bribe police: clear fines and lose one wanted star ---
                if (
                    game_state == "CITY"
                    and not scene_transition.active
                    and not phone_active
                    and not fridge_menu_open
                    and not weapons.wheel_open
                    and not getattr(event, "repeat", False)
                    and keyboard.matches(event, pygame.K_b)
                ):
                    cost = wanted.bribe_cost()
                    if cost <= 0:
                        wanted_notice = t.get("bribe_none", "Nothing to pay")
                    else:
                        paid, amount = wanted.bribe(money)
                        if paid:
                            money -= amount
                            total_spent += amount
                            money_history.append((f"-{amount}", "bribe"))
                            wanted_notice = t.get(
                                "bribe_done", "Bribe paid - wanted reduced ({cost} ₭)"
                            ).format(cost=amount)
                        else:
                            wanted_notice = t.get(
                                "bribe_no_money", "Not enough money for a bribe ({cost} ₭)"
                            ).format(cost=cost)
                    wanted_notice_until = time.perf_counter() + 2.5
                # --- Phone controls ---
                phone_key = settings.get("keys", {}).get("phone", pygame.K_p)
                if keyboard.matches(event, pygame.K_m) or keyboard.matches(event, phone_key):
                    phone_active = not phone_active
                    current_app = 0
                    phone_click_sfx.play()  # Play a sound when M opens or closes the phone.
                    if story_runtime is not None:
                        try:
                            story_runtime.emit(
                                "phone_toggled",
                                locals().get("story_snapshot") or {},
                                open=phone_active,
                            )
                        except Exception:
                            _log.debug("story event phone_toggled failed", exc_info=True)

                if phone_active:
                    # BACKSPACE controls.
                    if event.key == pygame.K_BACKSPACE:
                        if current_app != 0:
                            current_app = 0  # Return to the phone menu.
                            phone_click_sfx.play()
                        else:
                            phone_active = False  # Close the phone.
                            phone_click_sfx.play()

                    # Open phone apps from the home screen.
                    elif current_app == 0:
                        if keyboard.matches(event, pygame.K_1) or event.key == pygame.K_KP1:
                            current_app = 1
                            phone_click_sfx.play()
                        elif keyboard.matches(event, pygame.K_2) or event.key == pygame.K_KP2:
                            current_app = 2
                            phone_click_sfx.play()
                        elif keyboard.matches(event, pygame.K_3) or event.key == pygame.K_KP3:
                            current_app = 3
                            phone_click_sfx.play()
                        elif keyboard.matches(event, pygame.K_4) or event.key == pygame.K_KP4:
                            current_app = 4
                            keyboard._pressed_scancodes.clear()
                            city_browser.show()
                            phone_click_sfx.play()
                    elif current_app == 2:
                        # Number keys select one of the available phone case colors.
                        phone_color_keys = {
                            pygame.K_1: 0, pygame.K_KP1: 0,
                            pygame.K_2: 1, pygame.K_KP2: 1,
                            pygame.K_3: 2, pygame.K_KP3: 2,
                            pygame.K_4: 3, pygame.K_KP4: 3,
                            pygame.K_5: 4, pygame.K_KP5: 4,
                        }
                        if event.key in phone_color_keys:
                            phone_settings["case_idx"] = phone_color_keys[event.key]
                            save_phone_settings(phone_settings)
                            phone_click_sfx.play()
                key_bindings = settings.get("keys", {})
                nav_key = key_bindings.get("quick_nav", pygame.K_k)
                journal_key = key_bindings.get("journal", pygame.K_j)
                if not phone_active and keyboard.matches(event, nav_key):
                    quick_locations_menu(
                        screen, game_font, small_font, settings, translations, languages, gps,
                        house_pos=HOUSE_POS, gunshop_pos=GUNSHOP_POS,
                        garage_pos=_constants.GARAGE_POS, story_runtime=story_runtime,
                        controls=keyboard,
                    )
                    if tutorial:
                        tutorial["map_opened"] = True
                        if gps and getattr(gps, "destination", None) is not None:
                            tutorial["map_marker_set"] = True
                    continue
                if not phone_active and keyboard.matches(event, journal_key):
                    if story_runtime is not None:
                        story_runtime.journal_open = not story_runtime.journal_open
                        play_menu_sound("click")
                    continue
                if event.key == pygame.K_F3:
                    show_debug = not show_debug
                if event.key == pygame.K_TAB:
                    if story_runtime is not None and story_snapshot is not None:
                        try:
                            story_runtime.emit("open_full_map", story_snapshot)
                        except Exception:
                            _log.debug("story event open_full_map failed", exc_info=True)
                    story_markers = active_mission_markers()
                    full_screen_map(
                        screen, full_map_img, (car if in_car else atom),
                        current_world_width, current_world_height,
                        controls=keyboard, gps=gps, labels=t,
                        gunshop_pos=GUNSHOP_POS,
                        garage_pos=_constants.GARAGE_POS,
                        mission_markers=story_markers,
                        mission_labels=getattr(story_runtime, "labels", None) if story_runtime else None,
                    )
                    if tutorial:
                        tutorial["map_opened"] = True
                        if gps and getattr(gps, "destination", None) is not None:
                            tutorial["map_marker_set"] = True
                if event.key == pygame.K_ESCAPE:
                    if story_runtime is not None and getattr(story_runtime, "journal_open", False):
                        story_runtime.journal_open = False
                        play_menu_sound("click")
                        continue
                    radio_was_playing = radio.is_playing
                    radio.pause()
                    res = pause_menu(
                        screen, game_font, small_font, settings, translations, languages, keyboard,
                        {
                            "money": money,
                            "earned": total_earned,
                            "spent": total_spent,
                            "time": f"{int(game_time / 60):02d}:{int(game_time % 60):02d}",
                            "treasures": len(collected_treasures),
                            "max_speed_kmh": personal_records["max_speed_kmh"],
                            "longest_drift_m": personal_records["longest_drift_m"],
                            "distance_without_crash_m": personal_records[
                                "distance_without_crash_m"
                            ],
                            "honor": honor_and_respect.honor,
                            "respect": honor_and_respect.respect,
                        },
                        on_change=save_settings,
                        game_state=get_current_game_state(),
                    )
                    apply_audio_settings()
                    if res == "VIDEO_CHANGED":
                        screen = apply_video_settings(settings)
                        camera.resize(screen.get_size())
                        full_map_img = pygame.transform.scale(original_nav_map, (WIDTH, HEIGHT))
                        night_overlay = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
                    clock.tick(0)
                    frame_clock.reset()
                    if res in ["MENU", "EXIT"]:
                        radio.stop()
                        _stop_gunshop_music()
                        save_last_session_stats()
                        return res
                    if radio_was_playing:
                        radio.resume()
                if (
                    event.type == pygame.KEYDOWN
                    and not getattr(event, "repeat", False)
                    and keyboard.matches(event, pygame.K_f)
                    and game_state == "CITY"
                    and not scene_transition.active
                    and not phone_active
                ):
                    old_in_car = in_car
                    if in_car:
                        in_car = handle_car_logic(
                            atom,
                            car,
                            in_car,
                            col_mask=col_mask,
                            other_cars=collision_obstacles(
                                npc_cars, parked_cars, car
                            ),
                        )
                        if old_in_car and not in_car:
                            car_sfx['door_close'].play()
                            radio.pause_for_exit()
                    else:
                        nearby_car = nearby_traffic_car(atom.pos)
                        if nearby_car is not None:
                            hijack_traffic_car(nearby_car)
                        elif atom.pos.distance_to(car.pos) < 100 and not car.is_broken:
                            in_car = handle_car_logic(atom, car, in_car)
                        if in_car != old_in_car:
                            car_sfx['door_open'].play()
                            atom.is_moving = False
                            radio.set_in_vehicle(True)
                            if not radio.is_on:
                                radio.toggle()
                            radio.resume()
                if (
                    event.type == pygame.KEYDOWN
                    and game_state == "CITY"
                    and not scene_transition.active
                    and not in_car
                    and not phone_active
                    and not (car.is_broken and atom.pos.distance_to(car.pos) < 100)
                    and keyboard.matches(event, pygame.K_r)
                ):
                    reload_weapon()
                if (
                    game_state == "CITY"
                    and not scene_transition.active
                    and not getattr(event, "repeat", False)
                ):
                    if in_car:
                        if keyboard.matches(event, pygame.K_h):
                            manual_headlights = not manual_headlights
                        if keyboard.matches(event, pygame.K_e):
                            if car.pos.distance_to(pygame.Vector2(_constants.GARAGE_POS)) < _constants.GARAGE_RADIUS:
                                garage_menu(park_current=True)
                            else:
                                play_car_horn(car_sfx, horn_chan)
                                traffic.respond_to_horn(npc_cars, car.pos)
                                if tutorial:
                                    tutorial["horn_used"] = True
                        if not phone_active and keyboard.matches(event, pygame.K_4):
                            radio.toggle()
                        if not phone_active and keyboard.matches(event, pygame.K_5):
                            radio.cycle_station(1)
                    elif not phone_active and keyboard.matches(event, pygame.K_e):
                        if (
                            atom.pos.distance_to(pygame.Vector2(_constants.GARAGE_POS))
                            < _constants.GARAGE_RADIUS
                        ):
                            garage_menu()
                            keyboard._pressed_scancodes.clear()
                            pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP])
                        elif _near_house_entry(atom.pos):
                            scene_transition.begin("HOUSE", time.perf_counter())
                            entered_house_this_event = True
                        elif atom.pos.distance_to(GUNSHOP_POS) < GUNSHOP_RADIUS:
                            scene_transition.begin("GUNSHOP", time.perf_counter())
                            entered_house_this_event = True
                        else:
                            trunk_key, _veh = _near_car_trunk()
                            if trunk_key:
                                res = _trunk_menu(trunk_key)
                                if tutorial and res != "EXIT":
                                    tutorial["trunk_used"] = True
                                if res == "EXIT":
                                    return "EXIT"
                                keyboard._pressed_scancodes.clear()
                                pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP])

                if (
                    game_state == "HOUSE"
                    and not scene_transition.active
                    and not phone_active
                    and not entered_house_this_event
                ):
                    pressed_e = keyboard.matches(event, pygame.K_e)
                    pressed_t = (
                        keyboard.matches(event, pygame.K_t)
                        or getattr(event, "unicode", "").lower() in ("t", "т")
                    )
                    uzi_position = pygame.Vector2(_constants.HOUSE_UZI_POS)
                    if (
                        pressed_e
                        and "uzi" not in weapons.weapon_pickups
                        and atom_h.pos.distance_to(uzi_position)
                        < _constants.HOUSE_UZI_RADIUS
                    ):
                        if not weapons.collect_uzi():
                            wanted_notice = _interaction_text(
                                current_lang_name, "gunshop_storage_full"
                            )
                            wanted_notice_until = time.perf_counter() + 2.5
                            continue
                        night_delivery.complete_house_uzi_pickup()
                    elif pressed_e and atom_h.pos.distance_to(HOUSE_FRIDGE_POS) < HOUSE_FRIDGE_RADIUS:
                        fridge_menu_open = True
                    elif pressed_e and atom_h.pos.distance_to(HOUSE_NIGHTSTAND_POS) < HOUSE_NIGHTSTAND_RADIUS:
                        res = _nightstand_menu()
                        if tutorial and res != "EXIT":
                            tutorial["nightstand_used"] = True
                        if res == "EXIT":
                            return "EXIT"
                        keyboard._pressed_scancodes.clear()
                        pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP])
                    elif pressed_e and is_at_sleep_spot(game_state, atom_h.pos):
                        sleep_requested = True
                    elif pressed_t and is_at_sleep_spot(game_state, atom_h.pos):
                        sleep_requested = True
                    elif pressed_e and check_house_exit(atom_h, house_info):
                        scene_transition.begin("CITY", time.perf_counter())

                if (
                    game_state == "GUNSHOP"
                    and not scene_transition.active
                    and not phone_active
                    and not entered_house_this_event
                ):
                    if keyboard.matches(event, pygame.K_e):
                        if atom_g.pos.distance_to(GUNSHOP_COUNTER_POS) < GUNSHOP_COUNTER_RADIUS:
                            res = _gunshop_buy_ammo_menu()
                            if res == "EXIT":
                                return "EXIT"
                            keyboard._pressed_scancodes.clear()
                            pygame.event.clear([pygame.KEYDOWN, pygame.KEYUP])
                        elif atom_g.pos.distance_to(GUNSHOP_EXIT_SPOT) < GUNSHOP_EXIT_RADIUS:
                            scene_transition.begin("CITY", time.perf_counter())
            if (
                event.type == pygame.MOUSEBUTTONDOWN
                and event.button == 1
                and game_state == "CITY"
                and not scene_transition.active
                and not in_car
                and not phone_active
                and not weapons.wheel_open
                and not weapons.is_transporting
            ):
                facing_radians = math.radians(atom.angle)
                target_position = atom.pos + pygame.Vector2(
                    -math.sin(facing_radians), math.cos(facing_radians)
                ) * 1000
                if weapons.selected == "knife":
                    hit = weapons.melee_target(
                        atom.pos,
                        target_position,
                        [*npc_cars, *hostile_officers, *fleeing_drivers],
                    )
                    if hit is not None:
                        if (
                            getattr(hit, "is_pedestrian", False)
                            and hasattr(hit, "take_damage")
                        ):
                            hit.take_damage(
                                getattr(hit, "health", 100.0),
                                impact_vector=pygame.Vector2(hit.pos) - atom.pos,
                            )
                        else:
                            hit.is_alive = False
                        wanted.raise_level(3, reason="assault")
                        honor_and_respect.change(honor=-20, respect=-15)
                else:
                    projectiles.extend(weapons.fire(atom.pos, target_position, game_audio))
                direction = target_position - atom.pos
                if direction.length_squared():
                    atom.angle = -math.degrees(math.atan2(direction.x, direction.y))

        if (
            weapons.fire_button_held
            and weapons.selected != "knife"
            and game_state == "CITY"
            and not scene_transition.active
            and not in_car
            and not phone_active
            and not fridge_menu_open
            and not weapons.wheel_open
        ):
            facing_radians = math.radians(atom.angle)
            target_position = atom.pos + pygame.Vector2(
                -math.sin(facing_radians), math.cos(facing_radians)
            ) * 1000
            projectiles.extend(
                weapons.fire_if_held(atom.pos, target_position, game_audio)
            )
            direction = target_position - atom.pos
            if direction.length_squared():
                atom.angle = -math.degrees(math.atan2(direction.x, direction.y))

        transition_destination = scene_transition.advance(time.perf_counter())
        if transition_destination is not None:
            scene_manager.transition(transition_destination)
            game_state = scene_manager.current
            if game_state == "HOUSE":
                safe_house_spawn = _safe_house_spawn(
                    house_collision, HOUSE_ENTRY_SPOT
                )
                if safe_house_spawn is not None:
                    atom_h.pos.update(safe_house_spawn)
            elif game_state == "GUNSHOP":
                atom_g.pos.update(GUNSHOP_ENTRY_SPOT)
            else:
                if scene_manager.previous == "HOUSE":
                    safe_city_spawn = _safe_city_spawn(
                        col_mask, _constants.HOUSE_CITY_EXIT_POS
                    )
                    if safe_city_spawn is not None:
                        atom.pos.update(safe_city_spawn)
                elif scene_manager.previous == "GUNSHOP":
                    atom.pos.update(GUNSHOP_POS.x, GUNSHOP_POS.y + 80)
                else:
                    atom.pos.update(_constants.HOUSE_CITY_EXIT_POS)
                in_car = False
                target = atom
                off_x, off_y = camera.follow(target.pos)
            if story_runtime is not None:
                try:
                    snapshot = locals().get("story_snapshot")
                    if snapshot is None and "build_story_snapshot" in locals() and callable(build_story_snapshot):
                        snapshot = build_story_snapshot(
                            game_state=game_state,
                            atom=atom,
                            car=car,
                            atom_h=atom_h,
                            in_car=in_car,
                            money=money,
                            wanted=wanted,
                            honor_and_respect=honor_and_respect,
                            weapons=weapons,
                            survival=survival,
                            game_time=game_time,
                            collected_treasures=collected_treasures,
                            distance_since_crash=distance_since_crash,
                            current_drift_distance=current_drift_distance,
                            phone_open=phone_active,
                        )
                    story_runtime.emit(
                        "scene_changed",
                        snapshot or {},
                        scene=game_state,
                        previous=getattr(scene_manager, "previous", None),
                    )
                except Exception:
                    _log.debug("story event scene_changed failed", exc_info=True)

        if scene_transition.active and game_state == "CITY":
            target = car if in_car else atom
            off_x, off_y = camera.follow(target.pos)

        radio.update(in_car=in_car)

        # 2. Update the game state.

        if game_state == "CITY" and not scene_transition.active:
            target = car if in_car else atom
            traffic_obstacles = collision_obstacles(npc_cars, parked_cars, car)
            pedestrian_vehicles = [*traffic_obstacles, car]
            ambient_pedestrians.clear()

            # Update all traffic and pass the collision mask.
            # 1. Update traffic and police.
            _update_uwst_patrols(npc_cars, wanted, target, col_mask, frame_scale, hostile_officers)
            for drone in patrol_drones:
                drone.update(frame_scale)
            for npc in npc_cars:
                if (getattr(npc, "ambient_traffic", False)
                    or not getattr(npc, "is_police", False)) and getattr(npc, "is_alive", True):
                    npc.traffic_age_frames = (
                        getattr(npc, "traffic_age_frames", 0.0) + max(0.0, frame_scale)
                    )
                # Pass the arguments used by traffic.py.
                npc.update(
                    col_mask, car, npc_cars, traffic_state, frame_scale,
                    pedestrians=(
                        *fleeing_drivers, *hostile_officers,
                        *ambient_pedestrians,
                    ),
                )
            _player_arrested_by_police(npc_cars, target, wanted, col_mask)
            _despawn_stalled_traffic(
                npc_cars,
                camera,
                screen.get_size(),
                CITY_CAMERA_ZOOM,
                target.pos,
                frame_scale,
            )
            traffic_respawn_timer += max(0.0, frame_scale) / 60.0
            if traffic_respawn_timer >= _constants.NPC_RESPAWN_SECONDS:
                traffic_respawn_timer = 0.0
                # Keep wrecks until their death timer expires; purging every
                # dead NPC in one sweep makes neighbouring cars pop out of
                # existence together with their sprites and collision masks.
                npc_cars[:] = _vehicle_preservation.alive_or_fading(npc_cars)
                # Retire distant traffic before replenishing the active area.
                camera.follow(target.pos)
                _retire_distant_civilians(
                    npc_cars, camera, screen.get_size(), CITY_CAMERA_ZOOM, target.pos
                )
                missing_npcs = _constants.NPC_TRAFFIC_LIMIT - sum(
                    getattr(npc, "ambient_traffic", not getattr(npc, "is_police", False))
                    for npc in npc_cars
                )
                if missing_npcs > 0:
                    npc_cars.extend(traffic.spawn_local_traffic(
                        missing_npcs, target.pos, [*npc_cars, *parked_cars],
                        (atom.pos, car.pos), col_mask, mix_patrols=True,
                        patrol_chance=traffic_patrol_policy.chance,
                        is_visible=lambda npc: _traffic_car_visible(
                            npc, camera, screen.get_size(), CITY_CAMERA_ZOOM, target.pos
                        ),
                    ))
            # Parked cars are solid world objects, not decoration — include them
            # in every vehicle/pedestrian collision check.
            traffic_obstacles = collision_obstacles(npc_cars, parked_cars, car)
            movement_keys = (
                _MISSION_IDLE_KEYS if night_delivery.blocked or city_browser.open else keys
            )
            if in_car:
                previous_car_pos = pygame.Vector2(car.pos)
                pending_vehicle_contact = getattr(
                    car, "_pending_vehicle_contact", None
                )
                if pending_vehicle_contact is not None:
                    car._pending_vehicle_contact = None
                car.update(
                    movement_keys,
                    col_mask,
                    True,
                    traffic_obstacles,
                    frame_scale,
                    surface_map=world_bg,
                    weather_grip=weather.grip_multiplier,
                    pedestrians=(
                        *fleeing_drivers, *hostile_officers, *ambient_pedestrians
                    ),
                )
                if pending_vehicle_contact is not None:
                    car.just_hit = True
                    car.collision_type = "vehicle"
                    car.collision_entity = pending_vehicle_contact
                    car.collision_fine_pending = True
                atom.pos = pygame.Vector2(car.pos)
                travelled = previous_car_pos.distance_to(car.pos)
                if not car.just_hit:
                    distance_since_crash += travelled
                    personal_records["distance_without_crash_m"] = max(
                        personal_records["distance_without_crash_m"],
                        distance_since_crash,
                    )
                    if car.is_drifting:
                        current_drift_distance += travelled
                        personal_records["longest_drift_m"] = max(
                            personal_records["longest_drift_m"],
                            current_drift_distance,
                        )
                    else:
                        current_drift_distance = 0.0
                personal_records["max_speed_kmh"] = max(
                    personal_records["max_speed_kmh"],
                    abs(car.speed) * 8,
                )
            else:
                atom.update(
                    movement_keys,
                    col_mask,
                    car,
                    traffic_obstacles,
                    frame_scale,
                    cursor_world=camera.screen_to_world(pygame.mouse.get_pos()),
                    armed=(
                        weapons.selected != "none"
                        and not weapons.wheel_open
                        and not phone_active
                    ),
                    can_sprint=survival.can_sprint and not phone_active,
                    actors=(night_delivery.companion,) if (
                        night_delivery.companion_active and not night_delivery.companion.in_car
                        and night_delivery.companion._scene == "CITY"
                    ) else (),
                )
                car.update(
                    movement_keys,
                    col_mask,
                    False,
                    traffic_obstacles,
                    frame_scale,
                    surface_map=world_bg,
                    weather_grip=weather.grip_multiplier,
                )
                car._pending_vehicle_contact = None

                # Treasures and secrets.
                if "guard" not in collected_treasures and atom.pos.distance_to(pygame.Vector2(8909, 1139)) < 60:
                    money += 100
                    total_earned += 100
                    money_history.append(("+100", "guard"))
                    collected_treasures.add("guard")

                if "exit" not in collected_treasures and atom.pos.distance_to(pygame.Vector2(4549, 5245)) < 60:
                    money += 111
                    total_earned += 111
                    money_history.append(("+111", "bridge"))
                    collected_treasures.add("exit")

                # Repair logic.
                if car.is_broken and atom.pos.distance_to(car.pos) < 100:
                    if money >= 50 and keys[pygame.K_r]:
                        car.repair_progress += frame_scale
                        if car.repair_progress >= 180:  # Three seconds at 60 FPS.
                            car.health = car.max_health
                            car.is_broken = False
                            car.damage_zones = {
                                zone: 100.0 for zone in car.damage_zones
                            }
                            car.broken_headlights.clear()
                            car.max_speed = car.base_max_speed
                            car._damage_steer_bias = 0.0
                            car.damage_visual_stage = 0
                            car.smoke_particles.clear()
                            car.repair_progress = 0
                            money -= 50
                            total_spent += 50
                            money_history.append(("-50", "repair"))
                    else:
                        car.repair_progress = 0

            player_collision_ready = (
                getattr(car, "_collision_damage_cooldown", 0.0) <= 0.0
            )
            vehicle_contacts = traffic.resolve_vehicle_contacts(
                [*npc_cars, *parked_cars, car],
                col_mask=col_mask,
                frame_scale=frame_scale,
            )
            if in_car:
                for first, second, impacted in vehicle_contacts:
                    if impacted and car in (first, second) and player_collision_ready:
                        car.collision_type = "vehicle"
                        car.collision_entity = second if first is car else first
                        car.collision_fine_pending = True
                        player_collision_ready = False
                atom.pos = pygame.Vector2(car.pos)
                if car.just_hit:
                    distance_since_crash = 0.0
                    current_drift_distance = 0.0
                    witnessed = False
                    if (
                        car.collision_fine_pending
                        and car.collision_type == "vehicle"
                    ):
                        witnessed = _has_witness(
                            car.pos,
                            npc_cars,
                            (
                                *fleeing_drivers, *hostile_officers,
                                *ambient_pedestrians,
                            ),
                            col_mask,
                            exclude=car.collision_entity,
                        )
                    _apply_collision_penalty(wanted, car, witnessed=witnessed)
                car._pending_vehicle_contact = None
            else:
                car._pending_vehicle_contact = None

            handle_surface_footsteps(keys, in_car, game_state, atom.pos, col_mask, step_sounds, foot_chan)
            handle_car_audio(car, in_car, car_sfx, engine_chan, crash_chan)
            update_combat(frame_scale)
            if night_delivery.companion_active and not night_delivery.done:
                night_delivery.companion.change_scene("CITY", atom.pos if not in_car else car.pos, col_mask)
            night_delivery.update(
                frame_scale,
                atom=atom,
                car=car,
                in_car=in_car,
                wanted=wanted,
                projectiles=projectiles,
                weapons=weapons,
                col_mask=col_mask,
                shot_sound=game_audio.weapon_sounds.get("shot"),
                npc_cars=collision_obstacles(npc_cars, parked_cars, car),
            )
            mission_reward = night_delivery.consume_reward()
            if mission_reward:
                money += mission_reward
                total_earned += mission_reward
                money_history.append((f"+{mission_reward}", "mission"))
            if night_delivery.stage != last_mission_stage:
                if night_delivery.stage == night_delivery.STAGE_DRIVE:
                    # GPS destination = exact gun shop coordinates (GUNSHOP_POS)
                    gps.set_destination(tuple(_constants.GUNSHOP_POS))
                elif night_delivery.stage == night_delivery.STAGE_CHASE:
                    wanted.level = 0
                    wanted.escape_timer = 0.0
                    wanted.raise_level(2, reason="assault")
                    gps.set_destination(tuple(night_delivery.garage_pos))
                elif night_delivery.stage == night_delivery.STAGE_DONE:
                    gps.clear_destination()
                    last_completed_mission = "Нічна доставка"
                    if not tutorial_mode and not city_news.mission_reported:
                        honor_and_respect.record_rescue("mission")
                        city_news.publish("rescue", shop_income_day)
                    if not tutorial_mode and settings.get("autosave_enabled", True):
                        try:
                            save_system.save_autosave(get_current_game_state())
                        except OSError:
                            _log.exception("Could not autosave completed mission")
                last_mission_stage = night_delivery.stage
            
            # Hard collision resolution between Atom and all NPCs, and NPC-NPC
            if game_state == "CITY":
                all_npcs = []
                if night_delivery is not None:
                    all_npcs.extend(night_delivery.bandits)
                all_npcs.extend(hostile_officers)
                all_npcs.extend(ambient_pedestrians)
                all_npcs.extend(fleeing_drivers)
                resolve_npc_collisions(
                    None if in_car else atom, all_npcs, col_mask, frame_scale,
                    vehicles=(*collision_obstacles(npc_cars, parked_cars, car), car),
                )
            
            pedestrians = (
                *fleeing_drivers, *hostile_officers, *ambient_pedestrians
            )
            for pedestrian in pedestrians:
                event = getattr(pedestrian, "blood_event", None)
                if event is not None:
                    position, impact_vector = event
                    blood_decals.append(
                        BloodDecal(
                            position, impact_vector, source=pedestrian
                        )
                    )
                    pedestrian.blood_event = None
            blood_decals[:] = [
                decal for decal in blood_decals if decal.update(frame_scale)
            ][-150:]
            off_x, off_y = camera.follow(target.pos)
            if in_car and car.camera_shake > 0.05:
                shake = car.camera_shake
                car.camera_shake = max(0.0, shake - 0.65 * frame_scale)
                off_x += random.uniform(-shake, shake)
                off_y += random.uniform(-shake, shake)
        elif game_state == "HOUSE" and not scene_transition.active:
            if not fridge_menu_open:
                companion_indoors = night_delivery.companion_follows_indoors
                house_actors = (night_delivery.companion,) if companion_indoors else ()
                atom_h.update(keys, house_collision, frame_scale, actors=house_actors)
                if companion_indoors:
                    companion = night_delivery.companion
                    companion.change_scene("HOUSE", atom_h.pos, house_collision)
                    companion.update(frame_scale / 60.0, atom_h, None, False,
                                     night_delivery.navigator, house_collision)
                    companion.keep_clear_of_player(atom_h.pos, house_collision, frame_scale / 60.0)
                if "nightstand" not in collected_treasures:
                    if atom_h.pos.distance_to(pygame.Vector2(206, 199)) < 40:
                        money += 200
                        total_earned += 200
                        money_history.append(("+200", "nightstand"))
                        collected_treasures.add("nightstand")

                if "sofa" not in collected_treasures:
                    if atom_h.pos.distance_to(pygame.Vector2(723, 128)) < 40:
                        money += 300
                        total_earned += 300
                        money_history.append(("+300", "sofa"))
                        collected_treasures.add("sofa")
                handle_surface_footsteps(keys, in_car, game_state, atom_h.pos, None, step_sounds, foot_chan)
        elif game_state == "GUNSHOP" and not scene_transition.active:
            atom_g.update(keys, gunshop_collision, frame_scale)
            handle_surface_footsteps(keys, in_car, game_state, atom_g.pos, None, step_sounds, foot_chan)

        if atom.health <= 0 and not scene_transition.active:
            fade_screen(screen, True, duration=0.35)
            radio.pause()
            if game_state != "HOUSE":
                scene_manager.transition("HOUSE")
            game_state = "HOUSE"
            in_car = False
            safe_house_spawn = _safe_house_spawn(
                house_collision, HOUSE_ENTRY_SPOT
            )
            if safe_house_spawn is not None:
                atom_h.pos.update(safe_house_spawn)
            atom.health = atom.max_health
            wanted.clear()
            projectiles.clear()
            hostile_officers.clear()
            weapons.ammo = 12
            car.speed = 0
            car.motion_velocity.update(0, 0)
            target = atom_h
            wake_fade_started = time.perf_counter()

        # 3. Build and render explicit engine-owned scene layers.
        frame_renderer.begin_frame()
        if game_state == "CITY":
            headlights_on = in_car and manual_headlights

            def draw_city_background():
                screen.fill((30, 30, 30))
                screen.blit(world_bg, (off_x, off_y))

            def draw_city_world():
                for parked_car in parked_cars:
                    parked_car.draw(screen, off_x, off_y)
                car.draw(screen, off_x, off_y)
                draw_car_smoke(screen, car, off_x, off_y)
                for npc in npc_cars:
                    npc.draw(screen, off_x, off_y)
                for unit in _uwst_sensors(npc_cars):
                    if isinstance(unit, HostileOfficer) and unit not in hostile_officers:
                        unit.draw(screen, off_x, off_y)
                for driver in fleeing_drivers:
                    driver.draw(screen, off_x, off_y)
                for pedestrian in ambient_pedestrians:
                    pedestrian.draw(screen, off_x, off_y)
                for officer in hostile_officers:
                    officer.draw(screen, off_x, off_y)
                for projectile in projectiles:
                    projectile.draw(screen, off_x, off_y)
                night_delivery.draw_world(screen, off_x, off_y)
                if in_car:
                    return

                screen_position = camera.world_to_screen(atom.pos)
                draw_atom_character(
                    screen, screen_position.x, screen_position.y, atom_img, atom.angle
                )
                if weapons.selected != "none" and not weapons.wheel_open:
                    draw_handgun(
                        screen,
                        atom.pos,
                        camera.screen_to_world(pygame.mouse.get_pos()),
                        off_x,
                        off_y,
                        atom.angle,
                        weapons.selected,
                        weapons.weapon_textures.get(weapons.selected),
                    )
                if car.is_broken and atom.pos.distance_to(car.pos) < 100:
                    if car.repair_progress > 0:
                        pygame.draw.rect(
                            screen, (0, 0, 0),
                            (WIDTH // 2 - 100, HEIGHT // 2 + 140, 200, 15),
                        )
                        progress_width = int(200 * (car.repair_progress / 180))
                        pygame.draw.rect(
                            screen, (0, 120, 255),
                            (WIDTH // 2 - 100, HEIGHT // 2 + 140, progress_width, 15),
                        )
                        pygame.draw.rect(
                            screen, (255, 255, 255),
                            (WIDTH // 2 - 100, HEIGHT // 2 + 140, 200, 15), 2,
                        )

            def draw_city_lighting():
                ambient = get_ambient_color(game_time)
                if ambient[3] > 0:
                    night_overlay.fill(ambient)
                    screen.blit(night_overlay, (0, 0))
                if headlights_on:
                    car.draw_headlights(screen, off_x, off_y, col_mask)
                weather.draw(screen)

                # Subtle golden-hour directional sunlight wash (peaks around 07:00 & 18:30)
                h = (game_time / 60.0) % 24.0
                sun_strength = 0.0
                if 5.5 <= h <= 9.5:
                    sun_strength = max(0.0, 1.0 - abs(h - 7.5) / 2.0)
                elif 16.0 <= h <= 20.0:
                    sun_strength = max(0.0, 1.0 - abs(h - 18.2) / 1.8)
                if sun_strength > 0.05 and weather.weather not in ("rain", "fog"):
                    wash = _engine_ui.get_sun_wash_overlay(screen.get_size())
                    wash.set_alpha(int(190 * sun_strength))
                    screen.blit(wash, (0, 0), special_flags=pygame.BLEND_RGBA_ADD)

                # Soft warm focus halo around player at dusk & night
                if ambient[3] >= 55 and ambient[2] >= ambient[0]:
                    halo = _engine_ui.get_night_player_halo(190)
                    px = round(target.pos.x + off_x) - halo.get_width() // 2
                    py = round(target.pos.y + off_y) - halo.get_height() // 2
                    screen.blit(halo, (px, py))

                # Cinematic soft radial vignette (drawn before HUD & radar)
                vignette = _engine_ui.get_cinematic_vignette(screen.get_size())
                vig_alpha = 185 if ambient[3] > 90 else 135
                vignette.set_alpha(vig_alpha)
                screen.blit(vignette, (0, 0))

                # Subtle low-health crimson edge pulse
                if atom.health < 35:
                    pulse = 0.55 + 0.45 * math.sin(pygame.time.get_ticks() * 0.008)
                    low_hp = _engine_ui.get_low_health_vignette(screen.get_size())
                    low_hp.set_alpha(int(180 * pulse * (1.0 - max(0.0, atom.health) / 35.0)))
                    screen.blit(low_hp, (0, 0))

            def draw_city_ui():
                if in_car:
                    car.draw_speedometer(screen)
                draw_player_status(
                    screen,
                    atom,
                    weapons.ammo,
                    weapons.reserve_ammo,
                    wanted.level,
                    t,
                    fine=wanted.fines,
                    bribe_cost=wanted.bribe_cost(),
                    notice=wanted_notice,
                    alert_scanned=alert_scanned,
                )
                weapons.draw(screen, t)
                draw_gta_minimap(
                    screen,
                    original_nav_map,
                    target,
                    current_world_width,
                    current_world_height,
                    gps=gps,
                    labels=t,
                    hunger=survival.hunger,
                    health=atom.health,
                    mission_markers=active_mission_markers(),
                    patrols=_uwst_sensors(npc_cars),
                    collision_mask=col_mask,
                )
                
                # Draw current mission objective (top-left panel)
                if night_delivery is not None and not night_delivery.done:
                    objective_text = _get_mission_objective_text(night_delivery, current_lang_name)
                    if objective_text:
                        draw_mission_objective(screen, objective_text, language=current_lang_name)
                
                if not phone_active and phone_y_offset >= 449.0 and not weapons.wheel_open:
                    interactions = []
                    mission_start_nearby = (
                        not in_car
                        and night_delivery.stage == night_delivery.STAGE_NOT_STARTED
                        and not night_delivery.done
                        and atom.pos.distance_to(night_delivery.copper_pos)
                        <= _constants.NIGHT_DELIVERY_INTERACTION_RADIUS
                    )
                    if mission_start_nearby:
                        interactions.append(("E", "start_night_delivery"))
                    
                    garage_nearby = (
                        (in_car and car.pos.distance_to(pygame.Vector2(_constants.GARAGE_POS)) < _constants.GARAGE_RADIUS)
                        or (
                            not in_car
                            and atom.pos.distance_to(pygame.Vector2(_constants.GARAGE_POS)) < _constants.GARAGE_RADIUS
                        )
                    )
                    # Hide garage prompt when mission start is available to avoid overlapping [E] prompts
                    if mission_start_nearby:
                        garage_nearby = False
                    if in_car:
                        interactions.append(("F", "exit_car"))
                        if garage_nearby:
                            interactions.append(("E", "store_car"))
                    elif garage_nearby:
                        interactions.append(("E", "enter_garage"))
                    else:
                        nearby_car = nearby_traffic_car(atom.pos)
                        if nearby_car is not None:
                            interactions.append(("F", "steal_car"))
                        elif car.is_broken and atom.pos.distance_to(car.pos) < 100:
                            if money >= 50:
                                interactions.append(("R", "repair_car"))
                        elif atom.pos.distance_to(car.pos) < 100 and not car.is_broken:
                            interactions.append(("F", "enter_car"))
                        elif _near_house_entry(atom.pos):
                            interactions.append(("E", "enter_house"))
                        elif atom.pos.distance_to(GUNSHOP_POS) < GUNSHOP_RADIUS:
                            interactions.append(("E", "enter_gunshop"))
                        trunk_key, _veh = _near_car_trunk()
                        if trunk_key:
                            interactions.append(("E", "open_trunk"))
                    active_prompt_ids = {interaction[1] for interaction in interactions}
                    for prompt_index, interaction in enumerate(interactions):
                        prompt_id = interaction[1]
                        state = interaction_prompt_alphas.setdefault(
                            prompt_id,
                            {"alpha": 0.0, "key": interaction[0], "label": "", "left": 250, "bottom": 65},
                        )
                        state["key"] = interaction[0]
                        state["label"] = _interaction_text(current_lang_name, interaction[1])
                        state["left"] = 250
                        state["bottom"] = 65 + prompt_index * 58
                        state["active"] = True
                    for prompt_id, state in list(interaction_prompt_alphas.items()):
                        if prompt_id not in active_prompt_ids:
                            state["active"] = False
                    for prompt_id, state in list(interaction_prompt_alphas.items()):
                        target_alpha = 255.0 if state.get("active") else 0.0
                        alpha = float(state.get("alpha", 0.0))
                        if alpha < target_alpha:
                            alpha = min(target_alpha, alpha + PROMPT_FADE_SPEED * frame_scale)
                        elif alpha > target_alpha:
                            alpha = max(target_alpha, alpha - PROMPT_FADE_SPEED * frame_scale)
                        state["alpha"] = alpha
                        if not state.get("active") and alpha <= 0.0:
                            interaction_prompt_alphas.pop(prompt_id, None)
                            continue
                        draw_interaction_prompt(
                            screen,
                            state["key"],
                            state["label"],
                            left_margin=state["left"],
                            bottom_margin=state["bottom"],
                            alpha=alpha,
                        )
                
                # Mission-active guard: only run companion/GPS logic after mission is started
                mission_active = (night_delivery is not None and 
                                  night_delivery.stage != night_delivery.STAGE_NOT_STARTED)
                
                # Draw "Return to Companion" prompt when player is too far from companion
                if (mission_active and not in_car and night_delivery is not None and 
                    hasattr(night_delivery, 'companion') and 
                    night_delivery.companion is not None):
                    companion = night_delivery.companion
                    if getattr(companion, '_is_waiting_for_player', False):
                        # Get localized companion name
                        lang = current_lang_name if 'current_lang_name' in dir() else t.get('lang', 'English')
                        if lang.startswith('Укр') or lang.startswith('uk'):
                            companion_name = night_delivery._tr("name_copper")  # "Мідь"
                        else:
                            companion_name = night_delivery._tr("name_copper")  # "Copper"
                        draw_return_to_companion_prompt(
                            screen,
                            companion_name,
                            language=lang,
                            accent_color=companion.COMPANION_ACCENT_COLOR,
                        )
                
                # GPS override: when player is far from companion, temporarily point GPS to companion
                # Track previous override state to restore mission GPS when override ends
                if not hasattr(night_delivery, '_prev_gps_override'):
                    night_delivery._prev_gps_override = False
                
                gps_override_active = (mission_active and night_delivery is not None and 
                    hasattr(night_delivery, 'companion') and 
                    night_delivery.companion is not None and
                    getattr(night_delivery.companion, '_gps_override_active', False) and
                    gps is not None)
                
                if gps_override_active:
                    companion = night_delivery.companion
                    gps.set_destination((companion.pos.x, companion.pos.y))
                
                # Two-stage GPS for UZI pickup in house:
                # - While outside, guide to the city entrance.
                # - Once player INSIDE house (HOUSE, STAGE_PICKUP_UZI): GPS -> HOUSE_UZI_POS
                elif (night_delivery is not None and gps is not None and
                      night_delivery.stage == night_delivery.STAGE_PICKUP_UZI):
                    if game_state == "CITY":
                        # Player outside - guide to house entry
                        gps.set_destination(tuple(_constants.HOUSE_CITY_ENTRY_POS))
                    elif game_state == "HOUSE":
                        # Player inside - guide to UZI on table
                        gps.set_destination(tuple(_constants.HOUSE_UZI_POS))
                
                # Restore mission GPS when override ends
                if night_delivery._prev_gps_override and not gps_override_active and gps is not None:
                    if night_delivery.stage == night_delivery.STAGE_DRIVE:
                        gps.set_destination(tuple(_constants.GUNSHOP_POS))
                    elif night_delivery.stage == night_delivery.STAGE_AMBUSH:
                        gps.set_destination(tuple(_constants.GUNSHOP_POS))
                    elif night_delivery.stage == night_delivery.STAGE_CHASE:
                        gps.set_destination(tuple(night_delivery.garage_pos))
                    elif night_delivery.stage == night_delivery.STAGE_DONE:
                        gps.clear_destination()
                
                night_delivery._prev_gps_override = gps_override_active
                
                if in_car:
                    radio_label = t["radio_on"] if radio.is_on else t["radio_off"]
                    radio_status = radio_label.format(
                        station=radio.station_name,
                        genre=t[radio.station_genre_key],
                        track=radio.track_name,
                    ).split("|", 1)[0].strip()
                    status_surf = small_font.render(radio_status, True, (238, 164, 47))
                    hint_surf = small_font.render(
                        _engine_ui.RADIO_HINTS.get(current_lang_name, _engine_ui.RADIO_HINTS["English"]),
                        True, (170, 180, 195),
                    )
                    plate = _radio_panel_rect(
                        screen.get_width(), status_surf.get_size(), hint_surf.get_size()
                    )
                    _engine_ui.draw_glass_panel(screen, plate, alpha=225, radius=8)
                    screen.blit(status_surf, (plate.x + 14, plate.y + 8))
                    screen.blit(hint_surf, (plate.x + 14, plate.y + 12 + status_surf.get_height()))
            frame_renderer.submit(RenderLayer.BACKGROUND, draw_city_background)
            frame_renderer.submit(RenderLayer.DECALS, draw_blood_decals)
            frame_renderer.submit(RenderLayer.WORLD, draw_city_world)
            frame_renderer.submit(RenderLayer.LIGHTING, draw_city_lighting)
            frame_renderer.submit(RenderLayer.UI, draw_city_ui)
        elif game_state == "HOUSE":
            active_house_visual = house_visual
            if night_delivery is not None and night_delivery.copper_in_house:
                try:
                    active_house_visual = pygame.transform.scale(
                        load_image("ch_home/hm.png"), house_visual.get_size()
                    )
                except (pygame.error, OSError):
                    active_house_visual = house_visual

            def draw_house_background():
                draw_house_scene(
                    screen, active_house_visual, house_info, atom_h, small_font, t,
                    companion=night_delivery.companion if night_delivery.companion_follows_indoors else None,
                )
                if "uzi" not in weapons.weapon_pickups:
                    cam_x, cam_y, _scaled = interior_camera(
                        atom_h.pos,
                        house_visual.get_size(),
                        screen.get_size(),
                        INTERIOR_CAMERA_ZOOM,
                    )
                    item_x = round(
                        _constants.HOUSE_UZI_POS[0] * INTERIOR_CAMERA_ZOOM - cam_x
                    )
                    item_y = round(
                        _constants.HOUSE_UZI_POS[1] * INTERIOR_CAMERA_ZOOM - cam_y
                    )
                    scale = HOUSE_UZI_TABLE_SCALE
                    off_x, off_y = HOUSE_UZI_TABLE_OFFSET

                    def scaled_rect(x, y, width, height):
                        return pygame.Rect(
                            round(item_x + off_x + x * scale),
                            round(item_y + off_y + y * scale),
                            max(1, round(width * scale)),
                            max(1, round(height * scale)),
                        )

                    pygame.draw.rect(
                        screen, (35, 40, 48),
                        scaled_rect(-4, -15, 8, 30),
                        border_radius=round(2 * scale),
                    )
                    pygame.draw.rect(
                        screen, (75, 82, 91),
                        scaled_rect(-2, -11, 4, 17),
                    )
                    pygame.draw.rect(
                        screen, (28, 32, 38),
                        scaled_rect(2, 1, 5, 11),
                    )
                    if night_delivery.stage == night_delivery.STAGE_PICKUP_UZI:
                        _ui_polish.draw_marker_glyph(
                            screen,
                            (round(item_x + off_x), round(item_y + off_y)),
                            "objective",
                            radius=14,
                            color_override=(255, 112, 0),
                        )

            def draw_house_ui():
                draw_gta_minimap(
                    screen,
                    house_visual,
                    atom_h,
                    house_visual.get_width(),
                    house_visual.get_height(),
                    house_pos=None,
                    labels=t,
                    hunger=survival.hunger,
                    health=atom.health,
                    preserve_aspect=True,
                    zoom=1.0,
                    mission_markers=active_mission_markers(),
                )
                if phone_active or phone_y_offset < 449.0 or fridge_menu_open:
                    for prompt_id, state in list(interaction_prompt_alphas.items()):
                        state["active"] = False
                    for prompt_id, state in list(interaction_prompt_alphas.items()):
                        alpha = max(0.0, float(state.get("alpha", 0.0)) - PROMPT_FADE_SPEED * frame_scale)
                        state["alpha"] = alpha
                        if alpha <= 0.0:
                            interaction_prompt_alphas.pop(prompt_id, None)
                    return
                if atom_h.pos.distance_to(HOUSE_FRIDGE_POS) < HOUSE_FRIDGE_RADIUS:
                    prompt = ("E", "fridge")
                elif (
                    "uzi" not in weapons.weapon_pickups
                    and atom_h.pos.distance_to(_constants.HOUSE_UZI_POS)
                    < _constants.HOUSE_UZI_RADIUS
                ):
                    prompt = ("E", "pick_up_uzi")
                elif atom_h.pos.distance_to(HOUSE_NIGHTSTAND_POS) < HOUSE_NIGHTSTAND_RADIUS:
                    prompt = ("E", "open_nightstand")
                elif is_at_sleep_spot(game_state, atom_h.pos):
                    prompt = ("E", "sleep")
                elif check_house_exit(atom_h, house_info):
                    prompt = ("E", "exit_house")
                else:
                    prompt = None
                active_prompt_ids = {prompt[1]} if prompt is not None else set()
                if prompt is not None:
                    prompt_id = prompt[1]
                    state = interaction_prompt_alphas.setdefault(
                        prompt_id,
                        {"alpha": 0.0, "key": prompt[0], "label": "", "left": 20, "bottom": 65},
                    )
                    state["key"] = prompt[0]
                    state["label"] = _interaction_text(current_lang_name, prompt[1])
                    state["left"] = 20
                    state["bottom"] = 65
                    state["active"] = True
                for prompt_id, state in list(interaction_prompt_alphas.items()):
                    if prompt_id not in active_prompt_ids:
                        state["active"] = False
                for prompt_id, state in list(interaction_prompt_alphas.items()):
                    target_alpha = 255.0 if state.get("active") else 0.0
                    alpha = float(state.get("alpha", 0.0))
                    if alpha < target_alpha:
                        alpha = min(target_alpha, alpha + PROMPT_FADE_SPEED * frame_scale)
                    elif alpha > target_alpha:
                        alpha = max(target_alpha, alpha - PROMPT_FADE_SPEED * frame_scale)
                    state["alpha"] = alpha
                    if not state.get("active") and alpha <= 0.0:
                        interaction_prompt_alphas.pop(prompt_id, None)
                        continue
                    draw_interaction_prompt(
                        screen,
                        state["key"],
                        state["label"],
                        left_margin=state["left"],
                        bottom_margin=state["bottom"],
                        alpha=alpha,
                    )

            frame_renderer.submit(RenderLayer.BACKGROUND, draw_house_background)
            frame_renderer.submit(RenderLayer.UI, draw_house_ui)
        elif game_state == "GUNSHOP":
            def draw_gunshop_background():
                draw_interior_scene(screen, gunshop_visual, atom_g)

            def draw_gunshop_ui():
                draw_gta_minimap(
                    screen,
                    gunshop_visual,
                    atom_g,
                    gunshop_visual.get_width(),
                    gunshop_visual.get_height(),
                    house_pos=None,
                    labels=t,
                    hunger=survival.hunger,
                    health=atom.health,
                    preserve_aspect=True,
                    zoom=1.0,
                )
                if atom_g.pos.distance_to(GUNSHOP_COUNTER_POS) < GUNSHOP_COUNTER_RADIUS:
                    draw_interaction_prompt(screen, "E", _interaction_text(current_lang_name, "gunshop_browse"))
                elif atom_g.pos.distance_to(GUNSHOP_EXIT_SPOT) < GUNSHOP_EXIT_RADIUS:
                    draw_interaction_prompt(screen, "E", _interaction_text(current_lang_name, "exit_gunshop"))

            frame_renderer.submit(RenderLayer.BACKGROUND, draw_gunshop_background)
            frame_renderer.submit(RenderLayer.UI, draw_gunshop_ui)
        city_focus = (
            camera.world_to_screen((car if in_car else atom).pos)
            if game_state == "CITY" else None
        )
        frame_renderer.render(
            world_zoom=CITY_CAMERA_ZOOM if city_focus is not None else 1.0,
            focus=city_focus,
        )

        # Story UI hooks (tracker/toasts/dialogue/journal). No-ops without content/state.
        if story_runtime is not None and not tutorial_mode:
            try:
                if game_state == "HOUSE":
                    hud_player_pos = (atom_h.pos.x, atom_h.pos.y)
                elif game_state == "GUNSHOP":
                    hud_player_pos = (atom_g.pos.x, atom_g.pos.y)
                else:
                    hud_player_pos = (target.pos.x, target.pos.y)
                story_runtime.draw_hud(
                    screen, t,
                    player_pos=hud_player_pos,
                    distance_formatter=_format_gps_distance,
                )
                if getattr(story_runtime, "journal_open", False):
                    story_runtime.draw_journal(screen, t)
            except Exception:
                _log.debug("story HUD/journal render failed", exc_info=True)

        if game_state == "CITY":
            try:
                night_delivery.draw_dialogue(screen)
            except Exception:
                _log.debug("night delivery dialogue render failed", exc_info=True)

        if fridge_menu_open:
            draw_fridge_menu(
                screen,
                current_lang_name,
                survival.hunger,
                fridge_stock,
                fridge_selection,
            )

        # Time is shown in the phone UI, not on the main HUD.

        if show_debug:
            debug_target = atom_h if game_state == "HOUSE" else atom_g if game_state == "GUNSHOP" else target
            draw_debug_coords(
                screen,
                debug_target,
                game_state,
                clock.get_fps(),
            )
        if phone_y_offset < 449.0:
            draw_mobile_phone(screen, money, game_time, small_font,
                                     current_app, phone_settings, phone_y_offset, money_history,
                                     current_lang_name, weather.label(current_lang_name))

        if wake_fade_started is not None:
            fade_progress = (time.perf_counter() - wake_fade_started) / 1.2
            if fade_progress >= 1:
                wake_fade_started = None
            else:
                wake_overlay.fill((0, 0, 0))
                wake_overlay.set_alpha(round(255 * (1 - fade_progress)))
                screen.blit(wake_overlay, (0, 0))

        transition_alpha = scene_transition.overlay_alpha(time.perf_counter())
        if transition_alpha:
            wake_overlay.fill((0, 0, 0))
            wake_overlay.set_alpha(transition_alpha)
            screen.blit(wake_overlay, (0, 0))
        scene_transition.finish_if_complete(time.perf_counter())

        # Tutorial tracking and overlay (real open world)
        if tutorial and tutorial.get("active"):
            if tutorial.get("last_pos") is None:
                if game_state == "HOUSE":
                    tutorial["last_pos"] = pygame.Vector2(atom_h.pos)
                elif game_state == "GUNSHOP":
                    tutorial["last_pos"] = pygame.Vector2(atom_g.pos)
                else:
                    tutorial["last_pos"] = pygame.Vector2(atom.pos)
                tutorial["was_in_car"] = in_car
                tutorial["prev_wheel_open"] = weapons.wheel_open
                tutorial["prev_ammo"] = weapons.ammo
                tutorial["prev_reserve"] = weapons.reserve_ammo
                tutorial["prev_game_state"] = game_state
                tutorial["prev_money"] = money
                tutorial["tab_held"] = False
                tutorial["n_held"] = False
                if game_state == "CITY":
                    tutorial["left_house"] = True

            # movement tracking
            if game_state == "HOUSE":
                tutorial["moved"] += atom_h.pos.distance_to(tutorial["last_pos"])
                tutorial["last_pos"].update(atom_h.pos)
            elif game_state == "GUNSHOP":
                tutorial["moved"] += atom_g.pos.distance_to(tutorial["last_pos"])
                tutorial["last_pos"].update(atom_g.pos)
            elif not in_car and game_state == "CITY":
                tutorial["moved"] += atom.pos.distance_to(tutorial["last_pos"])
                tutorial["last_pos"].update(atom.pos)
            else:
                tutorial["last_pos"].update(atom.pos)

            # house/locations progress
            if game_state == "CITY":
                tutorial["left_house"] = True
            if game_state == "HOUSE" and tutorial.get("left_house"):
                tutorial["returned_house"] = True
            if game_state == "GUNSHOP":
                tutorial["visited_gunshop"] = True

            # car transitions / driving
            if in_car and not tutorial.get("was_in_car", False):
                tutorial["entered_car"] = True
            if (not in_car) and tutorial.get("was_in_car", False) and tutorial.get("entered_car"):
                tutorial["exited_car"] = True
            tutorial["was_in_car"] = in_car
            if in_car and abs(getattr(car, "speed", 0)) > 0.8:
                tutorial["drove"] = True
            if in_car and keyboard[pygame.K_h]:
                tutorial["horn_used"] = True
            if in_car and getattr(car, "is_broken", False) and keyboard[pygame.K_r]:
                tutorial["repaired_car"] = True

            # weapons
            if weapons.wheel_open:
                tutorial["opened_wheel"] = True
            if weapons.ammo < tutorial.get("prev_ammo", weapons.ammo):
                tutorial["fired"] = True
            if weapons.reserve_ammo < tutorial.get("prev_reserve", weapons.reserve_ammo) or weapons.is_reloading:
                tutorial["reloaded"] = True
            tutorial["prev_ammo"] = weapons.ammo
            tutorial["prev_reserve"] = weapons.reserve_ammo
            tutorial["prev_wheel_open"] = weapons.wheel_open

            # general state
            if phone_active:
                tutorial["phone_opened"] = True
            if gps and getattr(gps, "destination", None) is not None:
                tutorial["map_marker_set"] = True
            if money < tutorial.get("prev_money", money):
                # likely ammo purchase or other spend
                if tutorial.get("index", 0) >= 7:
                    tutorial["bought_ammo"] = True
            tutorial["prev_money"] = money
            tutorial["prev_game_state"] = game_state

            # step init (light resets for action steps)
            if tutorial.get("initialized_step") != tutorial["index"]:
                tutorial["initialized_step"] = tutorial["index"]
                if tutorial["index"] == 8:
                    tutorial["opened_wheel"] = False
                    tutorial["fired"] = False
                    tutorial["reloaded"] = False

            # skip/finish controls (N to skip, so Tab can be used for map)
            if keyboard[pygame.K_n] and not tutorial.get("n_held", False):
                tutorial["n_held"] = True
                if tutorial["index"] < len(tutorial["steps"]) - 1:
                    tutorial["index"] += 1
                    tutorial["step_done_flash"] = 0.0
            elif not keyboard[pygame.K_n]:
                tutorial["n_held"] = False

            if tutorial["index"] == len(tutorial["steps"]) - 1 and (keyboard[pygame.K_RETURN] or keyboard[pygame.K_KP_ENTER]):
                tutorial["completed"] = True
                _stop_gunshop_music()
                radio.stop()
                return "MENU"

            if _tutorial_step_completed() and tutorial["index"] < len(tutorial["steps"]) - 1:
                tutorial["step_done_flash"] = tutorial.get("step_done_flash", 0) + frame_scale / 60.0
                if tutorial["step_done_flash"] >= 0.9:
                    tutorial["index"] += 1
                    tutorial["step_done_flash"] = 0.0
            elif not (_tutorial_step_completed() and tutorial["index"] < len(tutorial["steps"]) - 1):
                tutorial["step_done_flash"] = 0.0

            _draw_tutorial_overlay()

        if city_browser.open:
            city_browser.draw(
                screen, current_lang_name, city_news, honor_and_respect.honor,
                honor_and_respect.respect, traffic_patrol_policy.percent,
                weather.label(current_lang_name),
            )
        pygame.display.flip()
        if sleep_requested:
            slot = 1 if tutorial_mode else save_slot_menu(
                screen, game_font, small_font, settings, translations,
                SUPPORTED_LANGUAGES, game_state, controls=keyboard
            )
            sleep_requested = False
            if slot == "EXIT":
                save_last_session_stats()
                return "EXIT"
            if slot == "BACK":
                continue
            fade_screen(screen, True)
            _advance_game_time(540)
            survival.sleep(540, atom)
            fridge_stock[:] = FRIDGE_STARTING_STOCK
            place_player_at_bed(atom_h)
            try:
                save_sleep_game(slot)
                wanted_notice = f"Гру збережено у Слот #{slot}" if not tutorial_mode else ""
            except OSError:
                _log.exception("Could not save manual slot")
                wanted_notice = "Не вдалося зберегти гру"
            wanted_notice_until = time.perf_counter() + 2.5
            if tutorial:
                tutorial["slept_or_saved"] = True
            sleep_requested = False
            wake_fade_started = time.perf_counter()

    save_last_session_stats()
    return "EXIT"


# ---------------------------------------------------------------------------
# Menu transition helpers
# ---------------------------------------------------------------------------
MENU_TRANSITION_DURATION = 0.2


def fade_menu_in(screen, duration=MENU_TRANSITION_DURATION):
    fade_screen(screen, False, duration)


def fade_menu_out(screen, duration=MENU_TRANSITION_DURATION):
    fade_screen(screen, True, duration)


# ---------------------------------------------------------------------------
# Startup videos (moved from video_intro.py)
# ---------------------------------------------------------------------------
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm"}
VIDEO_DIRECTORY = Path(__file__).resolve().parent / "videos"


def _play_intro_video(screen, path):
    try:
        import cv2
    except ImportError:
        return True

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return True
    fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
    clock = pygame.time.Clock()
    try:
        while True:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return False
                if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    return True

            success, frame = capture.read()
            if not success:
                return True
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            frame = cv2.resize(frame, screen.get_size())
            surface = pygame.image.frombuffer(frame.tobytes(), screen.get_size(), "RGB")
            screen.blit(surface, (0, 0))
            pygame.display.flip()
            clock.tick(max(1, round(fps)))
    finally:
        capture.release()


def play_intro_videos(screen, directory=None):
    """Play bundled videos in filename order; Esc skips only the current video."""
    if directory is None:
        directory = VIDEO_DIRECTORY
    directory = Path(directory)
    if not directory.is_dir():
        return True
    videos = sorted(
        path for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
    )
    return all(_play_intro_video(screen, path) for path in videos)
