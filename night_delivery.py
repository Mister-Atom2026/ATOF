"""Mission 01 — «Нічна доставка».

Виконується всередині головного циклу engine.run_open_world (без окремого раннера і
без повторного завантаження великих карт). Портрети завантажуються ліниво з
characters/*_portraits_128x128 за тегом емоції.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Sequence

import pygame

import constants


# Точні теги емоцій, які використовуються у сценарії.
EMOTION_INDEX = {
    "neutral": 1, "serious": 2, "smiling": 3, "cheerful": 4,
    "laughing": 5, "angry": 6, "surprised": 7, "shocked": 8,
    "suspicious": 9, "ironic": 10, "sad": 11, "scared": 12,
    "confused": 13, "thoughtful": 14, "sleepy": 15,
}

NAMES = {"atom": "Атом", "copper": "Мідь", "cesium": "Цезій", "platinum": "Платина"}

# (speaker, emotion, text)
ENTER_DIALOGUE: tuple[tuple[str, str, str], ...] = (
    ("atom", "smiling", "Ну ти й швидко встигла натягнути куртку й вискочити на вулицю."),
    ("atom", "ironic", "Навіть комір не поправила, а на шині досі червоний слід від моїх рук."),
    ("atom", "cheerful", "П'ять хвилин тому в тебе тремтіли коліна, горіла вся спина й збивався подих, а тепер уже стоїш із цигаркою, ніби нічого не було."),
    ("copper", "laughing", "Ой, не лести собі так, коханий — коліна в мене тремтіли тільки від сміху, бо ти здувся швидше, ніж я встигла стягнути з себе куртку!"),
    ("copper", "ironic", "На вулиці ходиш такий важливий і небезпечний, а в спальні влаштував суцільний «фальстарт» на тридцять секунд і одразу впав обличчям у подушку!"),
    ("atom", "confused", "Гей, Мідь, не перекручуй — це була просто розігрівочна партія перед основною ніччю!"),
    ("copper", "laughing", "Ага, так і скажи, що в тебе перегоріли запобіжники на першій же хвилині, от мені й довелося вийти покурити від розчарування!"),
    ("copper", "ironic", "Ще й простирадло так зім'яв, ніби бився там із тигром, хоча весь «бій» тривав менше, ніж заварюється чай!"),
    ("atom", "thoughtful", "Ну тримайся, уночі я тобі пригадаю кожне слово — але зараз бачу, що ти справді чимось стривожена."),
    ("atom", "serious", "Щось помітила біля магазину, поки ми не зачинилися в спальні?"),
    ("copper", "suspicious", "Так, ще до твого «рекордно короткого» виступу в ліжку, біля збойового магазину крутилися якісь підозрілі типи."),
    ("copper", "sad", "Я хотіла просто замовити піцу й дати тобі другий шанс довести, що ти хоч на щось здатен у спальні, але в мене погане передчуття."),
    ("atom", "serious", "Зрозумів тебе, сонце — ніхто не сміє псувати наш вечір."),
    ("atom", "thoughtful", "Зараз заскочу додому й візьму зі столу свій Узі про всяк випадок."),
    ("copper", "ironic", "Дивись тільки, щоб твій Узі не заклинив після перших трьох патронів так само, як ти сам десять хвилин тому!"),
    ("atom", "angry", "Дуже смішно, Мідь, чекай біля машини!"),
    ("copper", "smiling", "Забирай Узі, спринтере — уночі подивимося, чи вистачить тебе хоча б на п'ять хвилин!"),
)

AFTER_FIGHT_DIALOGUE: tuple[tuple[str, str, str], ...] = (
    ("atom", "serious", "Мідь, ти ціла, нічого не зачепило?"),
    ("copper", "ironic", "Коханий, після нашого вечірнього забігу в спальні в мене й так пульс під двісті, тож ці клоуни мене навіть не розігріли."),
    ("copper", "laughing", "Хоча мушу визнати — з Узі ти справляєшся в рази краще, ніж у ліжку, де «відстрілявся» швидше, ніж розрядив цей магазин!"),
    ("copper", "ironic", "На асфальті прям безжальний боєць, а під ковдрою — чемпіон із передчасного фінішу, якому потім пів години потрібна реанімація!"),
    ("atom", "angry", "Гей, Мідь, не ганьби мене при свідках — я просто економив сили на пізній вечір!"),
    ("copper", "laughing", "Ага, так і запишемо — «перегрівся ствол» на тридцятій секунді й вибило пробки!"),
    ("copper", "sad", "От тільки подивись на нашу тачку — весь кузов подряпали!"),
    ("atom", "cheerful", "Залізо полагодимо на парковці біля гаража, головне — що на твоїй гарячій шкірі жодної нової подряпини... крім моєї."),
    ("copper", "scared", "Стривай... чуєш сирени?!"),
    ("copper", "shocked", "Нас засікли після стрілянини — тисни на газ, бо сьогодні вночі замість спальні опинимося в камері!"),
)

COMPLETE_DIALOGUE: tuple[tuple[str, str, str], ...] = (
    ("atom", "neutral", "Усе, чисто. Машина в гаражі, хвіст скинули."),
    ("atom", "smiling", "Тачка на місці, хвіст скинули."),
    ("copper", "cheerful", "Оце так «тиха прогулянка» вийшла. Пішли додому, тепер ти точно винен мені подвійну піцу!"),
    ("copper", "ironic", "Тепер ти винен мені подвійну піцу й цілу ніч без твоїх фірмових «аварійних зупинок»!"),
    ("cesium", "laughing", "Атоме, Мідь, чули по поліцейській хвилі про стрілянину біля магазину — це у вас так пристрасть через край б'є?"),
    ("cesium", "ironic", "Я знав, що у вас у спальні гаряче, але не думав, що аж патрульні машини по всьому району з'їдуться!"),
    ("platinum", "serious", "Мене не цікавлять деталі вашої нестримності, Атоме."),
    ("platinum", "ironic", "Але наступного разу тримайте свої пристрасті й сліди на шині в межах власної спальні, а не на міських вулицях."),
    ("atom", "smiling", "Домовилися, Платино, якраз туди ми зараз і повертаємося реабілітуватися."),
    ("copper", "laughing", "Ага, вечір тільки починається — і цього разу тридцятьма секундами та однією цигаркою ти, коханий, точно не відбудешся!"),
    ("cesium", "cheerful", "Ну, тоді не заважаємо — вдалого вам «другого раунду», голуб'ята!"),
)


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
    ):
        self.copper_sprite = copper_sprite
        self._bandit_factory = bandit_factory
        self._create_projectile = create_projectile
        self.game_font = game_font
        self.small_font = small_font
        self.title_font = title_font
        self.done = bool(done)
        self.stage = int(stage)
        if self.done:
            self.stage = self.STAGE_DONE
        self.copper_pos = pygame.Vector2(constants.HOUSE_ENTRY_SPOT)
        self.roadside_pos = pygame.Vector2(constants.NIGHT_DELIVERY_ROADSIDE_POS)
        self.garage_pos = pygame.Vector2(constants.NIGHT_DELIVERY_GARAGE_POS)
        self.dialogue: tuple[tuple[str, str, str], ...] | None = None
        self.dialogue_index = 0
        self.bandits: list[object] = []
        self.bandit_positions = tuple(
            pygame.Vector2(point) for point in constants.NIGHT_DELIVERY_BANDIT_POSITIONS
        )
        self.uzi_taken = False
        self._ambush_cleared = False
        self._pending_reward = False
        self._portraits: dict[tuple[str, str], pygame.Surface] = {}

    # ---------- persistence ----------

    def state(self) -> dict[str, object]:
        return {"done": self.done, "stage": self.stage}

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
            portrait = pygame.transform.smoothscale(portrait, (128, 128))
            self._portraits[key] = portrait
        return portrait

    def _start_dialogue(self, lines: Sequence[tuple[str, str, str]]) -> None:
        self.dialogue = tuple(lines)
        self.dialogue_index = 0

    def _advance_dialogue(self) -> None:
        self.dialogue_index += 1
        if self.dialogue_index < len(self.dialogue or ()):
            return
        finished = self.dialogue
        self.dialogue = None
        self.dialogue_index = 0
        if finished is ENTER_DIALOGUE:
            self.stage = self.STAGE_PICKUP_UZI
        elif finished is AFTER_FIGHT_DIALOGUE:
            self.stage = self.STAGE_CHASE
        elif finished is COMPLETE_DIALOGUE:
            self.done = True
            self.stage = self.STAGE_DONE
            self._pending_reward = True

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
            if event.type == pygame.KEYDOWN and event.key in (
                pygame.K_e, pygame.K_f, pygame.K_RETURN,
                pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_ESCAPE,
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
    ) -> None:
        if self.done or self.dialogue is not None:
            return
        player_pos = car.pos if in_car else atom.pos

        if self.stage == self.STAGE_DRIVE:
            if in_car and car.pos.distance_to(self.roadside_pos) < 90:
                self._spawn_bandits()
                self.stage = self.STAGE_AMBUSH
            return

        if self.stage == self.STAGE_AMBUSH:
            for bandit in self.bandits:
                if not getattr(bandit, "is_alive", False):
                    continue
                bandit.fire_cooldown = max(0.0, bandit.fire_cooldown - dt)
                if bandit.fire_cooldown <= 0.0 and bandit.pos.distance_to(player_pos) < 650:
                    projectile = self._create_projectile(
                        bandit.pos, player_pos, "police", speed=17.0, damage=12.0
                    )
                    if projectile is not None:
                        projectiles.append(projectile)
                        bandit.fire_cooldown = 60.0
                        if shot_sound is not None:
                            try:
                                shot_sound.play()
                            except Exception:
                                pass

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
            if not self.bandits and not self._ambush_cleared:
                self._ambush_cleared = True
                self._start_dialogue(AFTER_FIGHT_DIALOGUE)
            return

        if self.stage == self.STAGE_CHASE:
            if in_car and car.pos.distance_to(self.garage_pos) < 100:
                wanted.clear()
                self._start_dialogue(COMPLETE_DIALOGUE)
            return

    def _spawn_bandits(self) -> None:
        self.bandits = [
            self._bandit_factory((pos.x, pos.y)) for pos in self.bandit_positions
        ]
        self._ambush_cleared = False

    # ---------- markers and drawing ----------

    def markers(self) -> Iterable[MissionMarker]:
        if self.done:
            return ()
        if self.stage == self.STAGE_NOT_STARTED:
            return (
                MissionMarker(
                    id="mission.copper.start",
                    position=tuple(self.copper_pos),
                    label_default=constants.QUEST_MARKER_LETTERS["copper"],
                    kind="ally",
                    color=(255, 180, 40),
                    radius=12,
                ),
            )
        if self.stage == self.STAGE_PICKUP_UZI:
            return (
                MissionMarker(
                    id="mission.night_delivery.house_uzi",
                    position=tuple(constants.HOUSE_UZI_POS),
                    label_default="Узі",
                    kind="pickup",
                    color=(120, 220, 150),
                    radius=11,
                ),
            )
        if self.stage == self.STAGE_DRIVE:
            return (
                MissionMarker(
                    id="mission.night_delivery.roadside",
                    position=tuple(self.roadside_pos),
                    label_default="Магазин",
                    kind="destination",
                    color=(255, 150, 30),
                    radius=12,
                ),
            )
        if self.stage == self.STAGE_AMBUSH:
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
                    label_default="Гараж",
                    kind="destination",
                    color=(240, 210, 60),
                    radius=12,
                ),
            )
        return ()

    def draw_world(self, screen: pygame.Surface, offset_x: float, offset_y: float) -> None:
        """Малює Міді біля дому, бандитів та маркери у світові координатах."""
        if self.done:
            return
        if self.stage == self.STAGE_NOT_STARTED:
            center = (
                round(self.copper_pos.x + offset_x),
                round(self.copper_pos.y + offset_y),
            )
            pygame.draw.ellipse(
                screen, (255, 170, 40, 120),
                pygame.Rect(center[0] - 26, center[1] + 12, 52, 16), 2,
            )
            sprite = pygame.transform.scale(self.copper_sprite, (48, 48))
            screen.blit(sprite, sprite.get_rect(center=center))
            label = constants.QUEST_MARKER_LETTERS["copper"]
            text = self.title_font.render(label, True, (255, 180, 40))
            screen.blit(text, text.get_rect(center=(center[0], center[1] - 42)))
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
        portrait = pygame.transform.smoothscale(self._portrait(speaker, emotion), (128, 128))
        screen.blit(portrait, (panel.x + 16, panel.y + 28))
        text_x = panel.x + 160
        header = self.game_font.render(f"{NAMES[speaker]} · {emotion}", True, (212, 91, 18))
        screen.blit(header, (text_x, panel.y + 20))
        lines = _wrap(text, self.game_font, panel.width - 190)
        for index, line in enumerate(lines[:3]):
            screen.blit(
                self.game_font.render(line, True, (245, 248, 252)),
                (text_x, panel.y + 62 + index * 32),
            )
        hint = self.small_font.render("E / Enter — далі", True, (170, 180, 195))
        screen.blit(hint, (panel.right - hint.get_width() - 18, panel.bottom - 24))
