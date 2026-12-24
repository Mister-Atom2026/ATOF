"""Mission 01 — «Нічна доставка».

Виконується всередині головного циклу engine.run_open_world (без окремого раннера і
без повторного завантаження великих карт). Портрети завантажуються ліниво з
characters/*_portraits_128x128 за тегом емоції.
"""

from __future__ import annotations

import math
import os
import random
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Sequence

import pygame

import constants
from mission_i18n import build_scripts, mission_text



# Точні теги емоцій, які використовуються у сценарії.
EMOTION_INDEX = {
    "neutral": 1, "serious": 2, "smiling": 3, "cheerful": 4,
    "laughing": 5, "angry": 6, "surprised": 7, "shocked": 8,
    "suspicious": 9, "ironic": 10, "sad": 11, "scared": 12,
    "confused": 13, "thoughtful": 14, "sleepy": 15,
}

# (speaker, emotion, text) — dialogue text is looked up in mission_i18n per
# language; the tuples below are the Ukrainian originals, kept as module
# constants for backwards compatibility (tests, saves).
_SCRIPTS = {
    lang: build_scripts(lang)
    for lang in ("Українська", "English", "Русский", "Español", "Deutsch", "Français")
}
_KIND_BY_ID = {
    id(script): kind
    for scripts in _SCRIPTS.values()
    for kind, script in scripts.items()
}

ENTER_DIALOGUE = _SCRIPTS["Українська"]["enter"]
AFTER_FIGHT_DIALOGUE = _SCRIPTS["Українська"]["after_fight"]
COMPLETE_DIALOGUE = _SCRIPTS["Українська"]["complete"]


@dataclass
class MissionMarker:
    """Дублює ui_story.MissionMarker для самостійності модуля."""

    id: str
    position: tuple[float, float]
    label_key: str = ""
    label_default: str = ""
    color: tuple[int, int, int] = (255, 112, 0)
    kind: str = "objective"
    active: bool = True
    show_on_minimap: bool = True
    show_on_full_map: bool = True
    radius: int = 9


def portrait_path(character: str, emotion: str) -> str:
    """Знаходити портрет 128x128 за тегом емоції, з фолбеком на нейтральний."""
    folder = os.path.join("characters", f"{character}_portraits_128x128")
    tag = emotion if emotion in EMOTION_INDEX else "neutral"
    index = EMOTION_INDEX[tag]
    named = os.path.join(folder, f"{character}_{index:02d}_{tag}.png")
    if os.path.exists(named):
        return named
    return os.path.join(folder, f"{character}_01_neutral.png")


def _wrap(text: str, font: pygame.font.Font, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if font.size(candidate)[0] <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


class NightDeliveryMission:
    """Машина станів місії «Нічна доставка», керована з engine.run_open_world."""

    BANDIT_TRIGGER_DISTANCE = 250.0
    COPPER_COVER_DISTANCE = 64.0
    COPPER_APPROACH_RADIUS = 50.0

    STAGE_NOT_STARTED = 0
    STAGE_PICKUP_UZI = 1
    STAGE_DRIVE = 2
    STAGE_AMBUSH = 3
    STAGE_CHASE = 4
    STAGE_DONE = 5

    def __init__(
        self,
        *,
        copper_sprite: pygame.Surface,
        bandit_factory: Callable[[tuple[float, float]], object],
        create_projectile: Callable[..., object],
        game_font: pygame.font.Font,
        small_font: pygame.font.Font,
        title_font: pygame.font.Font,
        done: bool = False,
        stage: int = STAGE_NOT_STARTED,
        bandit_weapon_texture: pygame.Surface | None = None,
        bandit_projectile_texture: pygame.Surface | None = None,
        navigator=None,
        companion=None,
        language_provider=None,
        copper_in_house: bool = False,
    ):
        # Reusable engine systems (smart navigation + companion brain) can be
        # injected by the caller; otherwise they are built lazily below.
        # ``language_provider`` returns the current game language name
        # (e.g. "Українська"); defaults to Ukrainian for standalone use/tests.
        self._navigator = navigator
        self._companion = companion
        self._language_provider = language_provider or (lambda: "Українська")
        self.copper_sprite = copper_sprite
        self._bandit_factory = bandit_factory
        self._create_projectile = create_projectile
        self.game_font = game_font
        self.small_font = small_font
        self.title_font = title_font
        self.bandit_weapon_texture = bandit_weapon_texture
        self.bandit_projectile_texture = bandit_projectile_texture
        self.done = bool(done)
        self.companion_enabled = True
        self.stage = int(stage)
        if self.done:
            self.stage = self.STAGE_DONE
        self.copper_in_house = bool(copper_in_house)
        self.copper_returning_home = bool(self.done and not self.copper_in_house)
        self.copper_home_stage = 2 if self.copper_in_house else 0
        self.roadside_pos = pygame.Vector2(constants.NIGHT_DELIVERY_ROADSIDE_POS)
        self.garage_pos = pygame.Vector2(constants.NIGHT_DELIVERY_GARAGE_POS)
        self.dialogue: tuple[tuple[str, str, str], ...] | None = None
        self.dialogue_index = 0
        self._dialogue_kind: str | None = None
        self._dialogue_line_started = 0
        self.bandits: list[object] = []
        self.bandit_spawn_center = pygame.Vector2(
            constants.NIGHT_DELIVERY_BANDIT_SPAWN_CENTER
        )
        self.bandit_spawn_radius = float(
            constants.NIGHT_DELIVERY_BANDIT_SPAWN_RADIUS
        )
        self.bandit_spawn_count = int(constants.NIGHT_DELIVERY_BANDIT_COUNT)
        self.bandit_min_separation = float(
            constants.NIGHT_DELIVERY_BANDIT_MIN_SEPARATION
        )
        self._rng = random.Random()
        self._bandits_prepared = False
        self.uzi_taken = False
        self._ambush_cleared = False
        self._copper_cover_pos: pygame.Vector2 | None = None
        self._copper_waiting_for_player = False
        self._pending_reward = False
        self._portraits: dict[tuple[str, str], pygame.Surface] = {}

    @property
    def navigator(self):
        """Reusable engine navigator (direct movement + local A*)."""
        if self._navigator is None:
            # Lazy import avoids a module-level cycle: engine imports the mission.
            import engine as _engine

            self._navigator = _engine.WorldNavigator()
        return self._navigator

    @property
    def companion(self):
        """Reusable engine companion brain, seeded at Copper's start point."""
        # Always use the injected companion; never create a duplicate.
        return self._companion

    @property
    def companion_active(self) -> bool:
        return (
            self.companion_enabled
            and self.stage != self.STAGE_NOT_STARTED
            and not self.copper_in_house
        )

    @property
    def companion_follows_indoors(self) -> bool:
        """Only the active mission may bring Copper into the player's house."""
        return self.companion_active and not self.done

    def _finish_copper_return(self) -> None:
        """Remove Copper from the world once she reaches the house."""
        self.copper_returning_home = False
        self.copper_in_house = True
        if self.companion is not None:
            self.companion.in_car = False
            self.companion._prev_in_car = False
            self.companion._gps_override_active = False
            self.companion._is_waiting_for_player = False

    @property
    def copper_pos(self) -> pygame.Vector2:
        return self.companion.pos

    @copper_pos.setter
    def copper_pos(self, value) -> None:
        self.companion.pos.update(value)

    @property
    def copper_in_car(self) -> bool:
        return self.companion.in_car

    @copper_in_car.setter
    def copper_in_car(self, value: bool) -> None:
        self.companion.in_car = bool(value)

    # ---------- persistence ----------

    def state(self) -> dict[str, object]:
        return {
            "done": self.done,
            "stage": self.stage,
            "copper_in_house": self.copper_in_house,
        }

    def consume_reward(self) -> int:
        if not self._pending_reward:
            return 0
        self._pending_reward = False
        return constants.NIGHT_DELIVERY_REWARD

    def complete_house_uzi_pickup(self) -> None:
        """Викликається з engine, коли гравців підіймає Узі зі столу у дому."""
        if self.stage == self.STAGE_PICKUP_UZI:
            self.uzi_taken = True
            self.stage = self.STAGE_DRIVE

    # ---------- helpers ----------

    def _portrait(self, character: str, emotion: str) -> pygame.Surface:
        key = (character, emotion)
        portrait = self._portraits.get(key)
        if portrait is None:
            portrait = pygame.image.load(portrait_path(character, emotion)).convert_alpha()
            # Fit each face into the same frame without changing its aspect ratio.
            bounds = portrait.get_bounding_rect(min_alpha=32)
            if bounds.width and bounds.height:
                portrait = portrait.subsurface(bounds).copy()
            scale = min(112 / portrait.get_width(), 112 / portrait.get_height())
            size = (max(1, round(portrait.get_width() * scale)),
                    max(1, round(portrait.get_height() * scale)))
            fitted = pygame.transform.smoothscale(portrait.premul_alpha(), size)
            portrait = pygame.Surface((128, 128), pygame.SRCALPHA)
            portrait.blit(fitted, ((128 - size[0]) // 2, 120 - size[1]),
                          special_flags=pygame.BLEND_PREMULTIPLIED)
            self._portraits[key] = portrait
        return portrait

    # ---------- localization ----------

    def _lang(self) -> str:
        try:
            lang = self._language_provider()
        except Exception:
            lang = None
        return lang if lang in _SCRIPTS else "English"

    def _tr(self, key: str) -> str:
        return mission_text(self._lang(), key)

    def _character_name(self, speaker: str) -> str:
        return self._tr(f"name_{speaker}")

    def _start_dialogue(
        self,
        lines: Sequence[tuple[str, str, str]],
        kind: str | None = None,
    ) -> None:
        if kind is None:
            kind = _KIND_BY_ID.get(id(lines))
        if kind is not None:
            lines = _SCRIPTS[self._lang()][kind]
        self._dialogue_kind = kind
        self.dialogue = tuple(lines)
        self.dialogue_index = 0
        self._dialogue_line_started = pygame.time.get_ticks()

    def _advance_dialogue(self) -> None:
        self.dialogue_index += 1
        self._dialogue_line_started = pygame.time.get_ticks()
        if self.dialogue_index < len(self.dialogue or ()):
            return
        finished_kind = self._dialogue_kind
        self.dialogue = None
        self.dialogue_index = 0
        self._dialogue_kind = None
        if finished_kind == "enter":
            self.stage = self.STAGE_PICKUP_UZI
        elif finished_kind == "after_fight":
            self.stage = self.STAGE_CHASE
        elif finished_kind == "complete":
            self.done = True
            self.stage = self.STAGE_DONE
            self._pending_reward = True
            self.copper_in_house = False
            self.copper_returning_home = True
            self.copper_home_stage = 0
            if self.companion is not None:
                self.companion.in_car = False
                self.companion._prev_in_car = False

    @property
    def blocked(self) -> bool:
        """True, коли діалог блокує рух і керування гравцем."""
        return self.dialogue is not None

    # ---------- input ----------

    def handle_event(
        self,
        event: pygame.event.Event,
        keyboard,
        *,
        atom,
        car,
        in_car: bool,
        game_state: str,
    ) -> bool:
        """Повертає True, якщо подія спожита місією (діалогом або стартом)."""
        if self.done or game_state != "CITY":
            return False
        if self.dialogue is not None:
            # Only Enter / Numpad Enter advances or skips story dialogue.
            if event.type == pygame.KEYDOWN and event.key in (
                pygame.K_RETURN, pygame.K_KP_ENTER,
            ):
                self._advance_dialogue()
            return True
        if (
            self.stage == self.STAGE_NOT_STARTED
            and event.type == pygame.KEYDOWN
            and not in_car
            and atom.pos.distance_to(self.copper_pos)
            <= constants.NIGHT_DELIVERY_INTERACTION_RADIUS
            and keyboard.matches(event, pygame.K_e)
        ):
            self._start_dialogue(ENTER_DIALOGUE)
            return True
        return False

    # ---------- simulation ----------

    def update(
        self,
        dt: float,
        *,
        atom,
        car,
        in_car: bool,
        wanted,
        projectiles: list,
        weapons,
        col_mask=None,
        shot_sound=None,
        npc_cars=None,
    ) -> None:
        if self.dialogue is not None:
            return
        if self.done:
            if self.copper_in_house:
                return
            if self.copper_returning_home:
                self._update_copper_home_route(dt / 60.0, col_mask)
            elif self.companion_active:
                self._update_copper_ai(dt / 60.0, atom, car, in_car, col_mask, npc_cars, ())
            return
        player_pos = car.pos if in_car else atom.pos
        npc_cars = npc_cars or []
        bandit_obstacles = (*npc_cars, car) if car is not None else tuple(npc_cars)

        # Copper is a companion only after the mission has started. Before the
        # intro dialogue she waits at the garage so her map marker stays put.
        # During the ambush (and while the player is coming to collect her after
        # the fight) she stays in cover instead of running alongside the player.
        if self.stage == self.STAGE_AMBUSH:
            self._update_copper_cover(
                dt, atom, car, in_car, col_mask, bandit_obstacles, player_pos
            )
        elif self.stage != self.STAGE_NOT_STARTED:
            self._update_copper_ai(dt / 60.0, atom, car, in_car, col_mask, npc_cars, self.bandits)

        if self.stage == self.STAGE_DRIVE:
            if player_pos.distance_to(self.bandit_spawn_center) <= self.BANDIT_TRIGGER_DISTANCE:
                self.stage = self.STAGE_AMBUSH
                self._prepare_bandits(col_mask, player_pos, bandit_obstacles)
                if self._bandits_prepared:
                    for bandit in self.bandits:
                        bandit.activate_combat()
            return

        if self.stage == self.STAGE_AMBUSH:
            # Retry if the location was temporarily blocked.
            if not self._bandits_prepared:
                if player_pos.distance_to(self.bandit_spawn_center) > self.BANDIT_TRIGGER_DISTANCE:
                    return
                self._prepare_bandits(col_mask, player_pos, bandit_obstacles)
                if not self._bandits_prepared:
                    return
                for bandit in self.bandits:
                    bandit.activate_combat()
            # Group activation: if any bandit detects player < 420px or hears gunshot < 550px,
            # activate combat for entire group
            group_activated = False
            for bandit in self.bandits:
                if not getattr(bandit, "is_alive", False):
                    continue
                dist = bandit.pos.distance_to(player_pos)
                if dist <= bandit.GUARD_TO_COMBAT_PLAYER_DIST:
                    group_activated = True
                    break
                # Check for recent gunshots (projectiles fired by player)
                for proj in projectiles:
                    if getattr(proj, "owner", None) == "player":
                        if proj.position.distance_to(bandit.pos) <= bandit.GUARD_TO_COMBAT_SOUND_DIST:
                            group_activated = True
                            break
                if group_activated:
                    break
            
            if group_activated:
                for bandit in self.bandits:
                    if getattr(bandit, "is_alive", False):
                        bandit.activate_combat()
            
            for index, bandit in enumerate(self.bandits):
                if not getattr(bandit, "is_alive", False):
                    continue
                
                # Update bandit with full physics and combat AI
                bandit.update(
                    dt_or_frame_scale=dt / 60.0,
                    target_position=player_pos,
                    col_mask=col_mask,
                    pursue=True,
                    vehicles=bandit_obstacles,
                    navigator=self.navigator,
                    player_in_car=in_car,
                    player_car=car,
                )

                dist_to_player = bandit.pos.distance_to(player_pos)
                has_los = self._line_clear(bandit.pos, player_pos, col_mask)

                # Single-shot pistol cadence (1:1 player starter pistol stats)
                if getattr(bandit, "is_reloading", False) or bandit.fire_cooldown > 0.0:
                    continue

                # Use bandit's weapon stats (base pistol / Mathew 37)
                ammo = int(getattr(bandit, "ammo", bandit.magazine_size))
                if ammo <= 0:
                    bandit.ammo = 0
                    bandit.is_reloading = True
                    bandit.reload_timer = bandit.WEAPON_RELOAD_TIME
                    continue
                if not has_los or dist_to_player >= bandit.WEAPON_RANGE:
                    continue
                if hasattr(bandit, "wants_to_fire") and not bandit.wants_to_fire:
                    continue
                projectile = self._create_projectile(
                    bandit.pos,
                    player_pos,
                    "police",
                    speed=bandit.WEAPON_PROJECTILE_SPEED,
                    damage=bandit.WEAPON_DAMAGE,
                    texture=self.bandit_projectile_texture,
                )
                if projectile is not None:
                    projectiles.append(projectile)
                    if hasattr(bandit, "register_shot"):
                        bandit.register_shot()
                    else:
                        bandit.fire_cooldown = bandit.WEAPON_FIRE_DELAY
                        bandit.ammo = ammo - 1
                        if bandit.ammo <= 0:
                            bandit.is_reloading = True
                            bandit.reload_timer = bandit.WEAPON_RELOAD_TIME
                    if shot_sound is not None:
                        try:
                            shot_sound.play()
                        except Exception:
                            pass

            if len(self.bandits) > 1:
                import engine as _engine

                _engine.resolve_npc_collisions(
                    None if in_car else atom,
                    self.bandits,
                    col_mask,
                    dt,
                    vehicles=bandit_obstacles,
                )

            remaining: list = []
            for projectile in projectiles:
                hit = None
                if getattr(projectile, "owner", None) == "player":
                    hit = next(
                        (
                            bandit for bandit in self.bandits
                            if getattr(bandit, "is_alive", False)
                            and bandit.pos.distance_squared_to(projectile.position) < 24**2
                        ),
                        None,
                    )
                if hit is not None:
                    hit.take_damage(
                        projectile.damage,
                        impact_vector=projectile.position - getattr(projectile, "old_position", projectile.position),
                    )
                    continue
                remaining.append(projectile)
            projectiles[:] = remaining
            self.bandits = [b for b in self.bandits if getattr(b, "is_alive", False)]
            if not self.bandits:
                self._finish_ambush()
            return

        if self.stage == self.STAGE_CHASE:
            if in_car and car.pos.distance_to(self.garage_pos) < 100:
                wanted.clear()
                self._start_dialogue(COMPLETE_DIALOGUE)
            return

    def _update_copper_home_route(self, dt: float, col_mask) -> None:
        """Walk Copper independently to (7842, 2311) then to house entry (7723, 2320)."""
        if self.companion is None:
            return
        self.companion.in_car = False
        self.companion._prev_in_car = False
        waypoints = (
            pygame.Vector2(constants.NIGHT_DELIVERY_COPPER_POS),
            pygame.Vector2(constants.NIGHT_DELIVERY_HOUSE_ENTRY_POS),
        )
        if self.copper_home_stage >= len(waypoints):
            self._finish_copper_return()
            return
            return
        target = waypoints[self.copper_home_stage]
        prev_pos = pygame.Vector2(self.copper_pos)
        new_pos = self._smart_step(
            prev_pos,
            target,
            150.0,
            dt,
            col_mask,
            self.companion.nav,
            tolerance=12.0,
        )
        delta = new_pos - prev_pos
        if delta.length_squared() > 1e-4:
            self.companion.angle = math.degrees(math.atan2(delta.y, delta.x))
            self.companion.render_angle = self.companion.angle - 90.0
        self.copper_pos = new_pos
        if self.copper_pos.distance_to(target) <= 16.0:
            self.copper_home_stage += 1
            if self.copper_home_stage >= len(waypoints):
                self._finish_copper_return()

    def _update_copper_ai(
        self,
        dt: float,
        atom,
        car,
        in_car: bool,
        col_mask,
        vehicles=None,
        enemies=None,
    ) -> None:
        """Delegate companion movement to the reusable engine brain."""
        vehicles = vehicles or []
        enemies = enemies or []
        self.companion.update(
            dt, atom, car, in_car, self.navigator, col_mask, vehicles, enemies
        )

    # ---------- ambush cover ----------

    def _finish_ambush(self) -> None:
        """All bandits are down: Copper waits in cover until approached."""
        if self._ambush_cleared:
            return
        self._ambush_cleared = True
        self._copper_cover_pos = pygame.Vector2(self.copper_pos)
        self._copper_waiting_for_player = True

    def _cover_position(self, vehicles, enemies, col_mask, player_pos):
        """Pick a standing point behind the nearest vehicle, away from enemies."""
        vehicles = [v for v in vehicles if v is not None]
        if not vehicles:
            return None
        alive = [
            pygame.Vector2(enemy.pos) for enemy in (enemies or ())
            if getattr(enemy, "is_alive", False)
        ]
        if alive:
            threat = sum(alive, pygame.Vector2(0, 0)) / len(alive)
        elif player_pos is not None:
            threat = pygame.Vector2(player_pos)
        else:
            return None
        vehicle = min(vehicles, key=lambda v: v.pos.distance_squared_to(threat))
        away = pygame.Vector2(vehicle.pos) - threat
        if away.length_squared() < 1e-6:
            away = pygame.Vector2(0, -1)
        else:
            away = away.normalize()
        for distance in (
            self.COPPER_COVER_DISTANCE,
            self.COPPER_COVER_DISTANCE + 14,
            self.COPPER_COVER_DISTANCE + 28,
        ):
            for angle in (0.0, 25.0, -25.0, 50.0, -50.0):
                candidate = pygame.Vector2(vehicle.pos) + away.rotate(angle) * distance
                if col_mask is not None and not self._can_stand(candidate, col_mask, 8):
                    continue
                if self._collides_with_vehicles(candidate, vehicles):
                    continue
                return candidate
        # Fallback: any walkable point out of enemy line of sight.
        for distance in (32.0, 48.0, 64.0):
            for angle in range(0, 360, 30):
                candidate = pygame.Vector2(self.copper_pos) + pygame.Vector2(
                    math.cos(math.radians(angle)), math.sin(math.radians(angle))
                ) * distance
                if col_mask is not None and not self._can_stand(candidate, col_mask, 8):
                    continue
                if self._collides_with_vehicles(candidate, vehicles):
                    continue
                if self._line_clear(candidate, threat, col_mask):
                    continue
                return candidate
        return None

    def _move_copper_to(self, target, dt, col_mask, vehicles, face_point=None) -> None:
        if self.companion is None:
            return
        self.companion.in_car = False
        prev_pos = pygame.Vector2(self.copper_pos)
        new_pos = self._smart_step(
            prev_pos,
            pygame.Vector2(target),
            170.0,
            dt,
            col_mask,
            self.companion.nav,
            tolerance=12.0,
        )
        delta = new_pos - prev_pos
        if delta.length_squared() > 1e-4:
            self.companion.angle = math.degrees(math.atan2(delta.y, delta.x))
            self.companion.render_angle = self.companion.angle - 90.0
        elif face_point is not None:
            facing = pygame.Vector2(face_point) - new_pos
            if facing.length_squared() > 1e-4:
                self.companion.angle = math.degrees(math.atan2(facing.y, facing.x))
                self.companion.render_angle = self.companion.angle - 90.0
        self.copper_pos = new_pos

    def _update_copper_cover(self, dt, atom, car, in_car, col_mask, vehicles, player_pos) -> None:
        """Keep Copper behind cover during the gunfight, then wait for the player."""
        if self.companion is None:
            return
        if self._copper_waiting_for_player:
            # She does not run to Atom on her own; the player must close in.
            self.companion.in_car = False
            approach_pos = car.pos if in_car else atom.pos
            if approach_pos.distance_to(self.copper_pos) <= self.COPPER_APPROACH_RADIUS:
                self._copper_waiting_for_player = False
                self._copper_cover_pos = None
                self._start_dialogue(AFTER_FIGHT_DIALOGUE)
            return
        cover = self._cover_position(vehicles, self.bandits, col_mask, player_pos)
        if cover is None:
            return
        self._copper_cover_pos = cover
        alive = [
            pygame.Vector2(enemy.pos) for enemy in self.bandits
            if getattr(enemy, "is_alive", False)
        ]
        threat = (sum(alive, pygame.Vector2(0, 0)) / len(alive)) if alive else player_pos
        self._move_copper_to(cover, dt, col_mask, vehicles, face_point=threat)

    # Collision/navigation helpers live in engine.WorldNavigator so future
    # missions and NPCs can reuse them. These thin delegates keep the mission
    # logic readable and preserve the existing internal API.
    def _position_walkable(self, pos, col_mask) -> bool:
        return self.navigator.position_walkable(pos, col_mask)

    def _can_stand(self, pos, col_mask, radius: int = 8) -> bool:
        return self.navigator.can_stand(pos, col_mask, radius)

    def _line_clear(self, start, end, col_mask, step: float = 10.0) -> bool:
        return self.navigator.line_clear(start, end, col_mask, step)

    def _move_point(self, start, delta, col_mask) -> pygame.Vector2:
        return self.navigator.move_point(start, delta, col_mask)

    def _move_actor(self, actor, delta, col_mask) -> None:
        self.navigator.move_actor(actor, delta, col_mask)

    def _find_walkable_position(self, pos, col_mask) -> pygame.Vector2:
        return self.navigator.find_walkable_position(pos, col_mask)

    def _smart_step(
        self,
        pos,
        goal,
        speed: float,
        dt: float,
        col_mask,
        state: dict,
        *,
        tolerance: float = 18.0,
    ) -> pygame.Vector2:
        return self.navigator.smart_step(
            pos, goal, speed, dt, col_mask, state, tolerance=tolerance
        )

    def _plan_path(self, start, goal, col_mask) -> list[pygame.Vector2]:
        return self.navigator.plan_path(start, goal, col_mask)

    def _pick_bandit_spawn(
        self,
        existing: Sequence[pygame.Vector2],
        col_mask,
        player_pos=None,
        vehicles=None,
    ) -> pygame.Vector2 | None:
        """Find a free point on the sidewalk by the gun shop entrance.

        Bandits always spawn on walkable sidewalk ground (never on the road,
        never inside walls) in a disk around ``GUNSHOP_POS`` — the exact
        entrance the mission objective and radar marker point at. Separation
        between bandits and distance from the player are preferred but get
        progressively relaxed so that exactly
        ``NIGHT_DELIVERY_BANDIT_COUNT`` bandits always spawn.
        """
        vehicles = vehicles or []
        center = self.bandit_spawn_center  # GUNSHOP_POS — gun shop entrance
        radius = max(1.0, self.bandit_spawn_radius)
        separation = self.bandit_min_separation

        def acceptable(candidate, min_separation: float, min_player_dist: float) -> bool:
            # Walls are a hard constraint, always.
            if not self._can_stand(candidate, col_mask, radius=12):
                return False
            # Sidewalk only: never on the road.
            if self._is_on_road(candidate, col_mask):
                return False
            if self._collides_with_vehicles(candidate, vehicles):
                return False
            if any(candidate.distance_to(other) < min_separation for other in existing):
                return False
            if (
                player_pos is not None
                and candidate.distance_to(player_pos) < min_player_dist
            ):
                return False
            return True

        # Gun shop entrance faces south-west; the sidewalk side is the
        # north/east sector. Bias the random sampling toward it, but relax
        # into the full circle if the sector is exhausted.
        sector = (-math.pi / 4, 3 * math.pi / 4)
        for min_sep, player_dist in (
            (separation, 56.0),
            (separation * 0.6, 36.0),
            (separation * 0.3, 0.0),
            (0.0, 0.0),
        ):
            for _ in range(240):
                angle = self._rng.uniform(*sector)
                distance = radius * math.sqrt(self._rng.random())
                candidate = center + pygame.Vector2(
                    math.cos(angle), math.sin(angle)
                ) * distance
                if acceptable(candidate, min_sep, player_dist):
                    return candidate

        # Deterministic ring scan over the whole circle (sidewalk only).
        for min_sep in (separation * 0.5, 0.0):
            for ring in range(8, int(radius) + 1, 6):
                for step in range(0, 360, 10):
                    angle_rad = math.radians(step)
                    candidate = center + pygame.Vector2(
                        math.cos(angle_rad), math.sin(angle_rad)
                    ) * ring
                    if acceptable(candidate, min_sep, 0.0):
                        return candidate
        return None

    def _is_on_road(self, pos, col_mask) -> bool:
        """Check if position is on yellow road pixels."""
        if col_mask is None:
            return False
        try:
            x, y = int(pos.x), int(pos.y)
            if not col_mask.get_rect().collidepoint(x, y):
                return False
            pixel = col_mask.get_at((x, y))
            r, g, b = pixel.r, pixel.g, pixel.b
            # Yellow road (255, 242, 0)
            return r > 240 and g > 230 and b < 30
        except Exception:
            return False

    def _collides_with_vehicles(self, pos, vehicles) -> bool:
        """Check if position collides with any vehicle."""
        for vehicle in vehicles:
            if not getattr(vehicle, "is_alive", True):
                continue
            try:
                vw, vh = 96, 48
                rel = pos - vehicle.pos
                angle_rad = math.radians(-vehicle.angle)
                local_x = rel.x * math.cos(angle_rad) - rel.y * math.sin(angle_rad)
                local_y = rel.x * math.sin(angle_rad) + rel.y * math.cos(angle_rad)
                margin = 16  # Bandit collision radius + margin
                if abs(local_x) < (vw / 2 + margin) and abs(local_y) < (vh / 2 + margin):
                    return True
            except Exception:
                continue
        return False

    def _prepare_bandits(self, col_mask=None, player_pos=None, vehicles=None) -> None:
        """Create the complete group on available ground near the entrance."""
        vehicles = vehicles or []
        positions: list[pygame.Vector2] = []
        for _ in range(self.bandit_spawn_count):
            spot = self._pick_bandit_spawn(positions, col_mask, player_pos, vehicles)
            if spot is None:
                break
            positions.append(spot)
        if len(positions) != self.bandit_spawn_count:
            self._bandits_prepared = False
            return
        self.bandits = [
            self._bandit_factory((pos.x, pos.y)) for pos in positions
        ]
        self._ambush_cleared = False
        for index, bandit in enumerate(self.bandits):
            bandit.home = pygame.Vector2(bandit.pos)
            bandit.nav = {"path": [], "goal": None, "timer": 0.0}
            # Use base pistol (Mathew 37) stats from HostileOfficer class
            bandit.magazine_size = bandit.WEAPON_MAG_SIZE
            bandit.ammo = bandit.WEAPON_MAG_SIZE
            bandit.fire_cooldown = 0.4 + index * 0.2  # Staggered initial pistol cooldown
            bandit.is_reloading = False
            bandit.reload_timer = 0.0
            if self.bandit_weapon_texture is not None:
                bandit.weapon_texture = self.bandit_weapon_texture
        self._bandits_prepared = True

    # ---------- markers and drawing ----------

    def markers(self, game_state: str = "CITY") -> Iterable[MissionMarker]:
        if self.done:
            return ()
        if game_state == "HOUSE" and self.stage != self.STAGE_PICKUP_UZI:
            return ()
        if self.stage == self.STAGE_NOT_STARTED:
            return (
                MissionMarker(
                    id="mission.copper.start",
                    position=tuple(self.copper_pos),
                    label_default=constants.QUEST_MARKER_LETTERS["copper"],
                    kind="ally",
                    color=(217, 119, 54),
                    radius=12,
                ),
            )
        if self.stage == self.STAGE_PICKUP_UZI:
            inside_house = game_state == "HOUSE"
            return (
                MissionMarker(
                    id="mission.night_delivery.house_uzi",
                    position=tuple(
                        constants.HOUSE_UZI_POS
                        if inside_house else constants.HOUSE_CITY_ENTRY_POS
                    ),
                    label_default=self._tr("marker_uzi" if inside_house else "marker_objective"),
                    kind="objective",
                    color=(255, 112, 0),
                    radius=11,
                ),
            )
        if self.stage == self.STAGE_DRIVE:
            # Two-level navigation: outside -> gun shop entrance; inside -> exact target
            inside_gunshop = game_state == "GUNSHOP"
            return (
                MissionMarker(
                    id="mission.night_delivery.roadside",
                    position=tuple(
                        constants.GUNSHOP_POS
                        if not inside_gunshop else self.roadside_pos
                    ),
                    label_default=self._tr("marker_shop"),
                    kind="destination",
                    color=(255, 214, 0),
                    radius=12,
                ),
            )
        if self.stage == self.STAGE_AMBUSH:
            if self._copper_waiting_for_player:
                return (
                    MissionMarker(
                        id="mission.night_delivery.copper.cover",
                        position=tuple(self.copper_pos),
                        label_default=self._tr("marker_copper"),
                        kind="ally",
                        color=(255, 140, 50),
                        radius=12,
                    ),
                )
            markers = [
                MissionMarker(
                    id=f"mission.night_delivery.bandit.{index}",
                    position=tuple(bandit.pos),
                    label_default="!",
                    kind="enemy",
                    color=(230, 80, 70),
                    radius=10,
                )
                for index, bandit in enumerate(self.bandits)
            ]
            return tuple(markers)
        if self.stage == self.STAGE_CHASE:
            return (
                MissionMarker(
                    id="mission.night_delivery.garage",
                    position=tuple(self.garage_pos),
                    label_default=self._tr("marker_garage"),
                    kind="destination",
                    color=(240, 210, 60),
                    radius=12,
                ),
            )
        return ()

    def draw_world(self, screen: pygame.Surface, offset_x: float, offset_y: float) -> None:
        """Малює Міді біля дому, бандитів та маркери у світові координатах."""
        if self.done and not self.companion_active:
            return
        if not self.copper_in_car and not self.copper_in_house:
            center = (
                round(self.copper_pos.x + offset_x),
                round(self.copper_pos.y + offset_y),
            )
            # Render Copper exactly like the player: 16x16 sprite (1:1 base),
            # rotated with the same convention (atom_angle = atan2 - pi/2).
            sprite = self.copper_sprite
            if sprite.get_size() != (16, 16):
                sprite = pygame.transform.scale(sprite, (16, 16))
            render_angle = getattr(self.companion, "render_angle", 0.0)
            rotated = pygame.transform.rotate(sprite, -render_angle)
            screen.blit(rotated, rotated.get_rect(center=center))
            if self._copper_waiting_for_player:
                prompt = self.small_font.render(
                    self._tr("hint_approach_copper"), True, (255, 186, 120)
                )
                screen.blit(
                    prompt,
                    (center[0] - prompt.get_width() // 2, center[1] - 34),
                )
        if self.done:
            return
        for bandit in self.bandits:
            if getattr(bandit, "is_alive", False):
                bandit.draw(screen, offset_x, offset_y)

    def draw_dialogue(self, screen: pygame.Surface) -> None:
        if self.dialogue is None:
            return
        speaker, emotion, text = self.dialogue[self.dialogue_index]
        width, height = screen.get_size()
        panel = pygame.Rect(24, height - 210, width - 48, 186)
        surface = pygame.Surface(panel.size, pygame.SRCALPHA)
        surface.fill((14, 18, 26, 240))
        pygame.draw.rect(surface, (120, 145, 175, 150), surface.get_rect(), 1, border_radius=10)
        pygame.draw.rect(surface, (212, 91, 18), (0, 0, 4, panel.height), border_radius=10)
        screen.blit(surface, panel.topleft)
        portrait = self._portrait(speaker, emotion)
        screen.blit(portrait, (panel.x + 16, panel.y + 28),
                    special_flags=pygame.BLEND_PREMULTIPLIED)
        text_x = panel.x + 160
        # Speaker banner: localized character name only — the emotion tag is
        # used solely to pick the portrait and is never shown in the UI.
        speaker_name = self._character_name(speaker).upper()
        header = self.title_font.render(speaker_name, True, (212, 91, 18))
        screen.blit(header, (text_x, panel.y + 16))
        lines = _wrap(text, self.game_font, max(1, panel.width - 190))
        elapsed = max(0, pygame.time.get_ticks() - self._dialogue_line_started)
        remaining = int(elapsed * 0.035)
        line_height = self.game_font.get_linesize()
        text_area = pygame.Surface(
            (max(1, panel.width - 190), max(1, line_height * len(lines))),
            pygame.SRCALPHA,
        )
        for index, line in enumerate(lines):
            if remaining <= 0:
                break
            visible = line[:remaining]
            text_area.blit(self.game_font.render(visible, True, (245, 248, 252)),
                           (0, index * line_height))
            remaining -= len(line) + 1
        available_height = max(1, panel.height - 94)
        if text_area.get_height() > available_height:
            ratio = available_height / text_area.get_height()
            text_area = pygame.transform.smoothscale(
                text_area, (max(1, round(text_area.get_width() * ratio)), available_height)
            )
        screen.blit(text_area, (text_x, panel.y + 62))
        hint = self.small_font.render(self._tr("hint_continue"), True, (170, 180, 195))
        screen.blit(hint, (panel.right - hint.get_width() - 18, panel.bottom - 24))
