"""Reusable HUD/prompt/glass UI primitives for engine-side rendering."""

from __future__ import annotations

from functools import lru_cache

import pygame


AUTOSAVE_LABELS = {
    "English": ("Autosave", "ON", "OFF"),
    "Українська": ("Автозбереження", "УВІМК", "ВИМК"),
    "Русский": ("Автосохранение", "ВКЛ", "ВЫКЛ"),
    "Español": ("Guardado automático", "SÍ", "NO"),
    "Deutsch": ("Automatisches Speichern", "AN", "AUS"),
    "Français": ("Sauvegarde automatique", "ON", "OFF"),
}

RADIO_HINTS = {
    "English": "4  on/off   5  next",
    "Українська": "4  увімк./вимк.   5  далі",
    "Русский": "4  вкл./выкл.   5  далее",
    "Español": "4  activar/desactivar   5  siguiente",
    "Deutsch": "4  an/aus   5  weiter",
    "Français": "4  marche/arrêt   5  suivant",
}

SAVE_MENU_LABELS = {
    "English": ("Load game", "Save game", "Autosave", "Slot", "Empty slot", "Free roam",
                "Choose", "Load", "Save", "Delete", "Clear autosave", "Back",
                "Delete autosave?", "Delete save in slot #{slot}?", "Overwrite slot #{slot}?", "Yes", "No"),
    "Українська": ("Завантаження гри", "Збереження гри", "Автозбереження", "Слот", "Порожній слот", "Вільний режим",
                   "Вибір", "Завантажити", "Зберегти", "Видалити", "Очистити авто", "Назад",
                   "Видалити автозбереження?", "Видалити збереження зі слота #{slot}?", "Перезаписати слот #{slot}?", "Так", "Ні"),
    "Русский": ("Загрузка игры", "Сохранение игры", "Автосохранение", "Слот", "Пустой слот", "Свободный режим",
                "Выбор", "Загрузить", "Сохранить", "Удалить", "Очистить авто", "Назад",
                "Удалить автосохранение?", "Удалить сохранение из слота #{slot}?", "Перезаписать слот #{slot}?", "Да", "Нет"),
    "Español": ("Cargar partida", "Guardar partida", "Guardado automático", "Ranura", "Ranura vacía", "Modo libre",
                "Elegir", "Cargar", "Guardar", "Eliminar", "Borrar automático", "Atrás",
                "¿Eliminar el guardado automático?", "¿Eliminar la ranura #{slot}?", "¿Sobrescribir la ranura #{slot}?", "Sí", "No"),
    "Deutsch": ("Spiel laden", "Spiel speichern", "Automatisches Speichern", "Platz", "Leerer Platz", "Freies Spiel",
                "Wählen", "Laden", "Speichern", "Löschen", "Autosave löschen", "Zurück",
                "Autosave löschen?", "Spielstand auf Platz #{slot} löschen?", "Platz #{slot} überschreiben?", "Ja", "Nein"),
    "Français": ("Charger une partie", "Sauvegarder", "Sauvegarde automatique", "Emplacement", "Emplacement vide", "Mode libre",
                 "Choisir", "Charger", "Sauvegarder", "Supprimer", "Effacer l’auto", "Retour",
                 "Supprimer la sauvegarde automatique ?", "Supprimer l’emplacement n°{slot} ?", "Écraser l’emplacement n°{slot} ?", "Oui", "Non"),
}


def save_menu_labels(language):
    keys = ("load_title", "save_title", "auto", "slot", "empty", "free", "choose",
            "load", "save", "delete", "clear_auto", "back", "confirm_auto",
            "confirm_delete", "confirm_overwrite", "yes", "no")
    return dict(zip(keys, SAVE_MENU_LABELS.get(language, SAVE_MENU_LABELS["English"])))


def autosave_label(language, enabled):
    label, on, off = AUTOSAVE_LABELS.get(language, AUTOSAVE_LABELS["English"])
    return f"{label}: < {on if enabled else off} >"


def menu_rows(size, count, *, top=24, bottom=48, max_width=900, max_height=70):
    """Keep every menu row inside the available window."""
    width, height = size
    if count <= 0:
        return []
    available = max(count, height - top - bottom)
    step = min(100, max(1, available // count))
    row_height = min(max_height, max(1, step - 6))
    row_width = max(1, min(max_width, width - 40))
    first_y = top + (available - ((count - 1) * step + row_height)) // 2
    return [pygame.Rect((width - row_width) // 2, first_y + i * step,
                        row_width, row_height) for i in range(count)]


def render_fitted(font, text, color, max_width):
    """Render a label within its horizontal space."""
    surface = font.render(text, True, color)
    if surface.get_width() > max(1, max_width):
        ratio = max(1, max_width) / surface.get_width()
        surface = pygame.transform.smoothscale(
            surface, (max(1, max_width), max(1, round(surface.get_height() * ratio)))
        )
    return surface


@lru_cache(maxsize=64)
def get_glass_panel_surface(size: tuple[int, int], *, alpha: int = 205, radius: int = 12) -> pygame.Surface:
    """Return a cached glass panel surface for a given size/style bucket."""
    width, height = max(1, int(size[0])), max(1, int(size[1]))
    alpha = max(0, min(255, int(alpha)))
    radius = max(0, int(radius))

    panel = pygame.Surface((width, height), pygame.SRCALPHA)
    panel.fill((16, 22, 30, alpha))
    sheen = pygame.Surface((width, height), pygame.SRCALPHA)
    pygame.draw.ellipse(
        sheen,
        (255, 255, 255, 22),
        (-width * 0.18, -height * 0.60, width * 0.85, height * 1.10),
    )
    pygame.draw.rect(
        sheen,
        (255, 255, 255, 10),
        (0, 0, width, max(1, height // 2)),
        border_radius=radius,
    )
    panel.blit(sheen, (0, 0))
    return panel.copy()


def draw_glass_panel(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    alpha: int = 205,
    radius: int = 12,
    border_color=(120, 145, 175, 120),
    inner_border_color=(255, 255, 255, 40),
    accent=(212, 91, 18),
    accent_width: int = 3,
) -> None:
    """Draw a reusable glass-style panel matching engine HUD prompt aesthetics."""
    panel = get_glass_panel_surface(rect.size, alpha=alpha, radius=radius)
    surface.blit(panel, rect.topleft)
    pygame.draw.rect(surface, border_color, rect, 1, border_radius=radius)
    pygame.draw.rect(
        surface,
        inner_border_color,
        rect.inflate(-2, -2),
        1,
        border_radius=max(0, radius - 1),
    )
    if accent_width > 0 and accent is not None:
        pygame.draw.rect(
            surface,
            accent,
            (rect.x, rect.y, accent_width, rect.height),
            border_radius=radius,
        )


# ---------------------------------------------------------------------------
# GTA V / VI inspired atmospheric menu helpers (cached for 60 FPS)
# ---------------------------------------------------------------------------

MENU_ACCENT = (232, 112, 26)
MENU_ACCENT_BRIGHT = (255, 174, 72)


@lru_cache(maxsize=8)
def get_menu_backdrop(size: tuple[int, int]) -> pygame.Surface:
    """Build a cinematic midnight-to-sunset GTA V/VI style menu background."""
    width, height = max(1, int(size[0])), max(1, int(size[1]))
    bg = pygame.Surface((width, height))

    # Vertical gradient: deep midnight slate -> twilight indigo -> warm dusk
    top = (11, 14, 24)
    mid = (22, 21, 38)
    bot = (42, 24, 28)
    for y in range(height):
        t = y / max(1, height - 1)
        if t < 0.6:
            k = t / 0.6
            col = tuple(int(top[i] + (mid[i] - top[i]) * k) for i in range(3))
        else:
            k = (t - 0.6) / 0.4
            col = tuple(int(mid[i] + (bot[i] - mid[i]) * k) for i in range(3))
        pygame.draw.line(bg, col, (0, y), (width, y))

    overlay = pygame.Surface((width, height), pygame.SRCALPHA)
    # Soft radial sunset & skyline glows (layered ellipses, zero hard seams)
    for step in range(18):
        k = step / 17.0
        rx = int(width * (0.78 - k * 0.52))
        ry = int(height * (0.62 - k * 0.42))
        cx, cy = int(width * 0.78), int(height * 0.76)
        pygame.draw.ellipse(overlay, (232, 108, 32, int(4 + k * 4)), (cx - rx, cy - ry, rx * 2, ry * 2))

    for step in range(14):
        k = step / 13.0
        rx = int(width * (0.58 - k * 0.38))
        ry = int(height * (0.48 - k * 0.30))
        cx, cy = int(width * 0.74), int(height * 0.24)
        pygame.draw.ellipse(overlay, (56, 128, 224, int(3 + k * 3)), (cx - rx, cy - ry, rx * 2, ry * 2))

    # Diagonal architectural light bands for sleek modern depth
    band1 = [(int(width * 0.56), 0), (int(width * 0.70), 0), (int(width * 0.44), height), (int(width * 0.30), height)]
    band2 = [(int(width * 0.74), 0), (int(width * 0.79), 0), (int(width * 0.53), height), (int(width * 0.48), height)]
    pygame.draw.polygon(overlay, (255, 255, 255, 6), band1)
    pygame.draw.polygon(overlay, (255, 174, 72, 7), band2)

    # Subtle stylized city-grid horizon lines (bottom third)
    grid_top = int(height * 0.74)
    for i in range(1, 9):
        gy = grid_top + int(((i / 8.0) ** 1.6) * (height - grid_top))
        pygame.draw.line(overlay, (255, 190, 120, 8 + i * 2), (0, gy), (width, gy), 1)
    vp_x = int(width * 0.68)
    for i in range(-8, 10):
        bx = vp_x + int(i * width * 0.11)
        pygame.draw.line(overlay, (255, 190, 120, 10), (vp_x, grid_top), (bx, height), 1)

    bg.blit(overlay, (0, 0))

    # Smooth left-side dark scrim (separate surface so alpha blends seamlessly with bg)
    scrim = pygame.Surface((width, height), pygame.SRCALPHA)
    scrim_w = int(width * 0.66)
    for x in range(scrim_w):
        ratio = x / max(1, scrim_w)
        alpha = int(155 * (1.0 - ratio) ** 1.8)
        pygame.draw.line(scrim, (8, 10, 18, alpha), (x, 0), (x, height))
    bg.blit(scrim, (0, 0))
    return bg.copy()


def draw_menu_glow_orbs(surface: pygame.Surface, elapsed_sec: float) -> None:
    """Render very subtle soft-edged drifting bokeh light orbs on menu backdrops."""
    import math
    width, height = surface.get_size()
    layer = pygame.Surface((width, height), pygame.SRCALPHA)
    orbs = (
        (0.76, 0.30, 210, (56, 148, 240), 0.18, 0.0),
        (0.84, 0.68, 240, (238, 118, 36), 0.14, 1.8),
        (0.60, 0.52, 165, (192, 92, 178), 0.21, 3.3),
    )
    for bx, by, max_r, rgb, speed, phase in orbs:
        ox = int(width * bx + math.sin(elapsed_sec * speed + phase) * 28)
        oy = int(height * by + math.cos(elapsed_sec * speed * 0.8 + phase) * 18)
        for step in range(8):
            r = int(max_r * (1.0 - step * 0.11))
            alpha = 4 if step < 4 else 5
            pygame.draw.circle(layer, (*rgb, alpha), (ox, oy), max(8, r))
    surface.blit(layer, (0, 0))


def capture_blurred_backdrop(screen: pygame.Surface) -> pygame.Surface:
    """Freeze, softly blur, and dim the current game frame for pause/modals."""
    width, height = screen.get_size()
    snapshot = screen.copy()
    tiny_w = max(12, width // 18)
    tiny_h = max(12, height // 18)
    blurred = pygame.transform.smoothscale(
        pygame.transform.smoothscale(snapshot, (tiny_w, tiny_h)),
        (width, height),
    )

    # Layer 1: uniform dark translucent scrim
    scrim = pygame.Surface((width, height), pygame.SRCALPHA)
    scrim.fill((10, 13, 21, 178))
    blurred.blit(scrim, (0, 0))

    # Layer 2: smooth soft-edged warm glow on the right (no hard arc edge)
    glow = pygame.Surface((width, height), pygame.SRCALPHA)
    for step in range(14):
        k = step / 13.0
        rx = int(width * (0.68 - k * 0.44))
        ry = int(height * (0.72 - k * 0.44))
        cx, cy = int(width * 0.88), int(height * 0.56)
        pygame.draw.ellipse(glow, (224, 102, 28, 3), (cx - rx, cy - ry, rx * 2, ry * 2))
    blurred.blit(glow, (0, 0))

    # Layer 3: smooth left-side darkening strip (separate surface -> zero vertical seam)
    strip = pygame.Surface((width, height), pygame.SRCALPHA)
    strip_w = int(width * 0.58)
    for x in range(strip_w):
        ratio = x / max(1, strip_w)
        alpha = int(118 * (1.0 - ratio) ** 1.8)
        pygame.draw.line(strip, (6, 8, 14, alpha), (x, 0), (x, height))
    blurred.blit(strip, (0, 0))
    return blurred


# ---------------------------------------------------------------------------
# In-game atmospheric post-FX (cached, zero map/radar impact)
# ---------------------------------------------------------------------------


@lru_cache(maxsize=8)
def get_cinematic_vignette(size: tuple[int, int]) -> pygame.Surface:
    """Return a smooth radial edge vignette surface for in-game depth."""
    width, height = max(1, int(size[0])), max(1, int(size[1]))
    vignette = pygame.Surface((width, height), pygame.SRCALPHA)
    vignette.fill((8, 10, 18, 92))
    # Carve out a smooth bright center ellipse using stepped subtractive alpha rings.
    cut = pygame.Surface((width, height), pygame.SRCALPHA)
    steps = 16
    for i in range(steps):
        k = i / (steps - 1)
        rx = int(width * (0.76 - k * 0.42))
        ry = int(height * (0.82 - k * 0.46))
        alpha = int(92 * (0.20 + 0.80 * (k ** 1.4)))
        pygame.draw.ellipse(cut, (0, 0, 0, min(92, alpha)), (width // 2 - rx, height // 2 - ry, rx * 2, ry * 2))
    vignette.blit(cut, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    return vignette.copy()


@lru_cache(maxsize=8)
def get_sun_wash_overlay(size: tuple[int, int]) -> pygame.Surface:
    """Return a soft warm golden-hour sunlight bloom from top-right."""
    width, height = max(1, int(size[0])), max(1, int(size[1]))
    wash = pygame.Surface((width, height), pygame.SRCALPHA)
    cx, cy = int(width * 0.90), int(height * 0.12)
    for step in range(16):
        k = step / 15.0
        rx = int(width * (0.95 - k * 0.62))
        ry = int(height * (0.88 - k * 0.56))
        pygame.draw.ellipse(wash, (255, 168, 76, 4), (cx - rx, cy - ry, rx * 2, ry * 2))
    return wash.copy()


@lru_cache(maxsize=8)
def get_night_player_halo(radius: int = 190) -> pygame.Surface:
    """Soft warm focus halo around the player/car during dusk & night."""
    r = max(32, int(radius))
    halo = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
    for step in range(12):
        k = step / 11.0
        cr = int(r * (1.0 - k * 0.72))
        pygame.draw.circle(halo, (255, 224, 178, 3), (r, r), max(8, cr))
    return halo.copy()


@lru_cache(maxsize=8)
def get_low_health_vignette(size: tuple[int, int]) -> pygame.Surface:
    """Soft crimson edge pulse shown only when player health is critical."""
    width, height = max(1, int(size[0])), max(1, int(size[1]))
    edge = pygame.Surface((width, height), pygame.SRCALPHA)
    edge.fill((175, 24, 24, 90))
    cut = pygame.Surface((width, height), pygame.SRCALPHA)
    for i in range(14):
        k = i / 13.0
        rx = int(width * (0.72 - k * 0.40))
        ry = int(height * (0.76 - k * 0.42))
        alpha = int(90 * (0.25 + 0.75 * k))
        pygame.draw.ellipse(cut, (0, 0, 0, min(90, alpha)), (width // 2 - rx, height // 2 - ry, rx * 2, ry * 2))
    edge.blit(cut, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
    return edge.copy()


def draw_gta_menu_button(
    surface: pygame.Surface,
    rect: pygame.Rect,
    label_surface: pygame.Surface,
    *,
    active: bool = False,
    accent=MENU_ACCENT,
    radius: int = 10,
    left_pad: int = 24,
) -> pygame.Rect:
    """Draw a modern GTA V/VI style glass menu row button."""
    draw_rect = rect.move(10, 0) if active else rect
    card = pygame.Surface((max(1, draw_rect.width), max(1, draw_rect.height)), pygame.SRCALPHA)
    if active:
        card.fill((36, 28, 24, 224))
        # Subtle warm sheen across active button
        pygame.draw.rect(
            card,
            (*accent, 42),
            (0, 0, draw_rect.width, draw_rect.height),
            border_radius=radius,
        )
        border = (*MENU_ACCENT_BRIGHT, 165)
    else:
        card.fill((16, 20, 30, 165))
        border = (115, 132, 160, 72)
    surface.blit(card, draw_rect.topleft)
    pygame.draw.rect(surface, border, draw_rect, 1, border_radius=radius)
    if active:
        bar = pygame.Rect(draw_rect.x, draw_rect.y + 6, 5, max(8, draw_rect.height - 12))
        pygame.draw.rect(surface, MENU_ACCENT_BRIGHT, bar, border_radius=3)
    label_y = draw_rect.centery - label_surface.get_height() // 2
    surface.blit(label_surface, (draw_rect.x + left_pad, label_y))
    return draw_rect
