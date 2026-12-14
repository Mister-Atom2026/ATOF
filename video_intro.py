"""Splash screens and legacy video support for the ATOF startup sequence.

``play_splash_screens`` shows four pre-menu screens (Studio, legal notice,
tech credits and the 16+ disclaimer). Every element fades in/out over ~0.6s.
Space/Left-click advances to the next slide. Esc skips all slides.
Background music plays with fadeout before main menu.
``play_intro_videos`` remains for backwards compatibility.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pygame

from engine import VIDEO_DIRECTORY, VIDEO_EXTENSIONS, play_intro_videos

__all__ = ["VIDEO_DIRECTORY", "VIDEO_EXTENSIONS", "play_intro_videos", "play_splash_screens"]

_ASSET_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
_TEKTUR_PATH = _ASSET_ROOT / "assets" / "fonts" / "tektur" / "static" / "Tektur-Bold.ttf"
_INTER_PATH = _ASSET_ROOT / "assets" / "fonts" / "Inter" / "Inter-Regular.ttf"
_INTER_MEDIUM_PATH = _ASSET_ROOT / "assets" / "fonts" / "Inter" / "Inter-Medium.ttf"
_NS_LOGO_PATH = _ASSET_ROOT / "assets" / "ns_logo.png"
_PYGAME_LOGO_PATH = _ASSET_ROOT / "assets" / "pygame_logo.png"

_BLACK = (5, 5, 7)
_GOLD = (227, 178, 60)
_GOLD_BRIGHT = (255, 222, 130)
_GOLD_DIM = (173, 132, 42)
_CREAM = (238, 232, 220)
_GREY = (150, 148, 140)
_RED = (255, 96, 64)

_TEXT = {
    "uk": {
        "studio_caption": "NAYRA STUDIO",
        "legal_kicker": "ЮРИДИЧНЕ ПОВІДОМЛЕННЯ",
        "legal_body": (
            "© 2026 NAYRA STUDIO. Усі права захищено.\n"
            "ATOF та логотип NS належать Nayra Studio.\n"
            "Вихідний код поширюється за ліцензією MIT; оригінальні персонажі,\n"
            "сюжет, діалоги та арт захищені авторським правом."
        ),
        "tech_kicker": "ТЕХНОЛОГІЇ",
        "tech_body": (
            "Побудовано на Python та Pygame.\n"
            "Звукові ефекти та аудіо: Pixabay (Pixabay Content License).\n"
            "Шрифти: Tektur (SIL Open Font License 1.1)."
        ),
        "age_heading": "УВАГА: РЕКОМЕНДОВАНО ДЛЯ АУДИТОРІЇ 16+.",
        "age_body": (
            "Ця відеогра є художнім твором. Усі імена, персонажі, локації, "
            "машини та події є вигаданими. Будь-який збіг із реальними копами, "
            "бандитами, водіями на світлофорах чи законами фізики є випадковим. "
            "Не повторюйте трюки з гри в реальному житті (особливо на бабусиному "
            "седані). Жоден піксель чи хімічний елемент під час розробки гри не "
            "постраждали."
        ),
        "age_warning": (
            "ПОПЕРЕДЖЕННЯ: Не закривайте вікно гри під час збереження "
            "прогресу — інакше доведеться перепроходити перестрілку заново."
        ),
        "skip_hint": "ПРОБІЛ — наступний  ·  Esc — пропустити все",
    },
    "en": {
        "studio_caption": "NAYRA STUDIO",
        "legal_kicker": "LEGAL NOTICE",
        "legal_body": (
            "© 2026 NAYRA STUDIO. All rights reserved.\n"
            "ATOF and the NS logo are the property of Nayra Studio.\n"
            "Source code is distributed under the MIT License; the original\n"
            "characters, story, dialogue and artwork are protected by copyright."
        ),
        "tech_kicker": "TECHNOLOGY",
        "tech_body": (
            "Built with Python and Pygame.\n"
            "Sound effects and audio: Pixabay (Pixabay Content License).\n"
            "Fonts: Tektur (SIL Open Font License 1.1)."
        ),
        "age_heading": "WARNING: INTENDED FOR AUDIENCES 16+.",
        "age_body": (
            "This video game is a work of fiction. All names, characters, "
            "locations, vehicles and events are fictional. Any resemblance to "
            "real police officers, bandits, drivers at traffic lights or the "
            "laws of physics is purely coincidental. Do not attempt the stunts "
            "from the game in real life (especially in your grandma's sedan). "
            "No pixel or chemical element was harmed during development."
        ),
        "age_warning": (
            "WARNING: Do not close the game window while progress is being "
            "saved — otherwise you will have to replay the shootout from the start."
        ),
        "skip_hint": "SPACE — next  ·  Esc — skip all",
    },
}

_FADE_SECONDS = 0.6
# (duration_seconds, draw function key)
_SCREENS = (("studio", 4.0), ("legal", 5.0), ("tech", 5.0), ("age", 10.0))

# Splash screen music candidates (atmospheric tracks from radio/)
_SPLASH_MUSIC_CANDIDATES = [
    "radio/night_shift/soft_and_furious_queen.ogg",
    "radio/night_shift/all_the_fight_left.mp3",
    "radio/asphalt_fm/rooms_for_music.mp3",
    "radio/nrk/medieval_theme.mp3",
    "radio/nrk/kings_feast.mp3",
]


def _load_font(path: Path, size: int) -> pygame.font.Font:
    try:
        return pygame.font.Font(str(path), size)
    except (pygame.error, OSError):
        return pygame.font.Font(None, size)


def _set_letterspacing(font: pygame.font.Font, pixels: int) -> None:
    try:
        font.set_letterspacing(pixels)
    except (AttributeError, TypeError):
        pass


def _wrap(font: pygame.font.Font, text: str, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        current = ""
        for word in paragraph.split():
            candidate = f"{current} {word}".strip()
            if font.size(candidate)[0] <= max_width or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def _fit_font(path_loader, text: str, start_size: int, max_width: int, min_size: int = 18):
    size = start_size
    while size > min_size:
        font = path_loader(size)
        if font.size(text)[0] <= max_width:
            return font
        size -= 2
    return path_loader(min_size)


class _SplashRenderer:
    """Builds the four splash screens once, then blits them with fade alpha."""

    def __init__(self, size: tuple[int, int], lang: str) -> None:
        self.width, self.height = size
        self.text = _TEXT.get(lang, _TEXT["en"])
        self.tektur = lambda s: _load_font(_TEKTUR_PATH, s)
        self.inter = lambda s: _load_font(_INTER_PATH, s)
        self.inter_medium = lambda s: _load_font(_INTER_MEDIUM_PATH, s)

    # ---------- screens ----------

    def build(self, which: str) -> pygame.Surface:
        surf = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        getattr(self, f"_build_{which}")(surf)
        return surf

    def _blit_centered(self, surf, rendered, y):
        rect = rendered.get_rect(center=(self.width // 2, y))
        surf.blit(rendered, rect)
        return rect

    def _build_studio(self, surf: pygame.Surface) -> None:
        w, h = self.width, self.height
        cx = w // 2
        # Logo (image when available, drawn emblem otherwise)
        logo = self._load_ns_logo(max_dim=int(h * 0.52))
        logo_rect = logo.get_rect(center=(cx, int(h * 0.42)))
        surf.blit(logo, logo_rect)
        caption = _load_font(_TEKTUR_PATH, max(28, h // 16))
        _set_letterspacing(caption, 10)
        cap = caption.render(self.text["studio_caption"], True, _GOLD)
        self._blit_centered(surf, cap, logo_rect.bottom + int(h * 0.09))

    def _build_legal(self, surf: pygame.Surface) -> None:
        w, h = self.width, self.height
        t = self.text
        kicker = _load_font(_TEKTUR_PATH, max(24, h // 24))
        _set_letterspacing(kicker, 8)
        head = kicker.render(t["legal_kicker"], True, _GOLD)
        body_font = _load_font(_INTER_PATH, max(17, h // 34))
        lines = _wrap(body_font, t["legal_body"], min(880, w - 160))
        line_h = int(body_font.get_height() * 1.45)
        block_h = head.get_height() + 46 + line_h * len(lines) + 46
        y = (h - block_h) // 2
        # Gold rules above and below the block (Better Call Saul-style).
        rule_w = min(520, w - 240)
        for ry in (y, y + block_h):
            pygame.draw.rect(surf, _GOLD, (w / 2 - rule_w / 2, ry, rule_w, 3))
            pygame.draw.rect(surf, _GOLD_DIM, (w / 2 - rule_w / 2, ry + 5, rule_w, 1))
        self._blit_centered(surf, head, y + 8 + head.get_height() // 2)
        text_y = y + head.get_height() + 30
        for i, line in enumerate(lines):
            rendered = body_font.render(line, True, _CREAM)
            self._blit_centered(surf, rendered, text_y + i * line_h + line_h // 2)

    def _build_tech(self, surf: pygame.Surface) -> None:
        w, h = self.width, self.height
        # Only the real pygame logo, centered at the top.
        logo = self._load_pygame_logo(int(h * 0.40))
        logo_rect = logo.get_rect(center=(w // 2, int(h * 0.45)))
        surf.blit(logo, logo_rect)

    def _build_age(self, surf: pygame.Surface) -> None:
        w, h = self.width, self.height
        t = self.text
        cx = w // 2
        # Warning triangle
        tri_cy = int(h * 0.16)
        tri_r = int(h * 0.055)
        points = [
            (cx, tri_cy - tri_r),
            (cx - int(tri_r * 1.15), tri_cy + int(tri_r * 0.75)),
            (cx + int(tri_r * 1.15), tri_cy + int(tri_r * 0.75)),
        ]
        pygame.draw.polygon(surf, _GOLD, points, 6)
        bang = _load_font(_TEKTUR_PATH, int(tri_r * 1.15))
        rendered_bang = bang.render("!", True, _GOLD)
        surf.blit(rendered_bang, rendered_bang.get_rect(center=(cx, tri_cy + 6)))
        # Heading (auto-fitted)
        head_font = _fit_font(self.tektur, t["age_heading"], int(h * 0.045), w - 120)
        _set_letterspacing(head_font, 2)
        head = head_font.render(t["age_heading"], True, (255, 200, 80))
        self._blit_centered(surf, head, int(h * 0.30))
        # Body
        body_font = _load_font(_INTER_PATH, max(17, h // 34))
        lines = _wrap(body_font, t["age_body"], min(940, w - 150))
        line_h = int(body_font.get_height() * 1.45)
        y = int(h * 0.40)
        for i, line in enumerate(lines):
            rendered = body_font.render(line, True, _CREAM)
            self._blit_centered(surf, rendered, y + i * line_h + line_h // 2)
        # Final warning sentence highlighted
        y += len(lines) * line_h + 18
        warn_font = _load_font(_INTER_MEDIUM_PATH, max(17, h // 34))
        warn_lines = _wrap(warn_font, t["age_warning"], min(940, w - 150))
        for i, line in enumerate(warn_lines):
            rendered = warn_font.render(line, True, (255, 190, 90))
            self._blit_centered(surf, rendered, y + i * line_h + line_h // 2)

    # ---------- assets ----------

    def _load_ns_logo(self, max_dim: int) -> pygame.Surface:
        try:
            raw = pygame.image.load(str(_NS_LOGO_PATH)).convert_alpha()
            scale = min(max_dim / raw.get_height(), (self.width * 0.7) / raw.get_width())
            size = (max(1, int(raw.get_width() * scale)), max(1, int(raw.get_height() * scale)))
            return pygame.transform.smoothscale(raw, size)
        except (pygame.error, OSError):
            return self._draw_ns_emblem(max_dim)

    def _draw_ns_emblem(self, height: int) -> pygame.Surface:
        """Fallback NS monogram when assets/ns_logo.png is missing."""
        size = height
        surf = pygame.Surface((size, size), pygame.SRCALPHA)
        cx = cy = size // 2
        radius = int(size * 0.46)

        def hex_points(r, rot=math.pi / 2):
            return [
                (cx + r * math.cos(rot + i * math.tau / 6),
                 cy + r * math.sin(rot + i * math.tau / 6))
                for i in range(6)
            ]

        pygame.draw.polygon(surf, _GOLD, hex_points(radius), max(3, size // 26))
        pygame.draw.polygon(surf, _GOLD_DIM, hex_points(int(radius * 0.8)), max(2, size // 48))
        font = _load_font(_TEKTUR_PATH, int(size * 0.42))
        text = font.render("NS", True, _GOLD_BRIGHT)
        surf.blit(text, text.get_rect(center=(cx, cy + size // 40)))
        return surf

    def _load_pygame_logo(self, height: int) -> pygame.Surface:
        """Load the real pygame logo only; no fallback drawing."""
        raw = pygame.image.load(str(_PYGAME_LOGO_PATH)).convert_alpha()
        scale = min(height / raw.get_height(), (self.width * 0.6) / raw.get_width())
        size = (max(1, int(raw.get_width() * scale)), max(1, int(raw.get_height() * scale)))
        return pygame.transform.smoothscale(raw, size)


def play_splash_screens(screen, language: str | None = None, music_enabled: bool = True) -> bool:
    """Play the four intro splash screens.

    Returns ``True`` when the sequence finished or was skipped by the player,
    ``False`` when the player asked to quit the game.
    
    Controls:
    - Space / Left-click / Enter: advance to next slide
    - Esc: skip all remaining slides
    """
    lang = "uk" if (language or "").lower().startswith(("укр", "uk")) else "en"
    text = _TEXT[lang]
    renderer = _SplashRenderer(screen.get_size(), lang)
    clock = pygame.time.Clock()

    skip_hint_font = _load_font(_TEKTUR_PATH, max(14, screen.get_height() // 48))
    hint = skip_hint_font.render(text["skip_hint"], True, (180, 180, 180))

    # Load and play splash music
    music_started = False
    if music_enabled:
        for music_path in _SPLASH_MUSIC_CANDIDATES:
            try:
                full_path = str(_ASSET_ROOT / music_path)
                pygame.mixer.music.load(full_path)
                pygame.mixer.music.play(-1)
                music_started = True
                break
            except (pygame.error, OSError):
                continue

    cache: dict[str, pygame.Surface] = {}
    screen_index = 0
    total_screens = len(_SCREENS)
    
    while screen_index < total_screens:
        name, duration = _SCREENS[screen_index]
        content = cache.get(name)
        if content is None:
            content = renderer.build(name)
            cache[name] = content
        elapsed = 0.0
        while elapsed < duration:
            dt = clock.tick(60) / 1000.0
            elapsed += dt
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    if music_started:
                        pygame.mixer.music.fadeout(600)
                    return False
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        # Esc skips all remaining slides
                        if music_started:
                            pygame.mixer.music.fadeout(600)
                        return True
                    if event.key in (pygame.K_SPACE, pygame.K_RETURN, pygame.K_KP_ENTER):
                        # Space/Enter advances to next slide
                        break  # breaks inner while, moves to next screen
                if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    # Left click advances to next slide
                    break  # breaks inner while, moves to next screen
            else:
                # Normal frame update (no break from event loop)
                fade = min(1.0, elapsed / _FADE_SECONDS, (duration - elapsed) / _FADE_SECONDS)
                alpha = max(0, min(255, int(255 * fade)))
                screen.fill(_BLACK)
                content.set_alpha(alpha)
                screen.blit(content, (0, 0))
                hint.set_alpha(int(alpha * 0.85))
                screen.blit(hint, hint.get_rect(center=(screen.get_width() // 2, screen.get_height() - 34)))
                pygame.display.flip()
                continue
            # Break from event loop = advance to next slide
            break
        screen_index += 1

    # Fade out music before returning to main menu
    if music_started:
        pygame.mixer.music.fadeout(600)
        # Wait a bit for fadeout to start
        pygame.time.delay(100)
    return True
