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
