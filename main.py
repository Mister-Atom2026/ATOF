import os
os.environ.setdefault("SDL_VIDEO_CENTERED", "1")
import sys
import webbrowser
from pathlib import Path

import pygame

import engine_ui
from settings_manager import load_settings, load_statistics, save_settings

import constants

VERSION = constants.GAME_VERSION
RELEASE_NAME = f"Release {constants.GAME_VERSION}"
APP_SETTINGS = load_settings()

constants.WIDTH = APP_SETTINGS["video_width"]
constants.HEIGHT = APP_SETTINGS["video_height"]
constants.FPS = APP_SETTINGS["fps_limit"]
WIDTH, HEIGHT = constants.WIDTH, constants.HEIGHT

pygame.init()

try:
    pygame.mixer.init()
except pygame.error:
    pass

display_flags = pygame.RESIZABLE
try:
    screen = pygame.display.set_mode((WIDTH, HEIGHT), display_flags)
except pygame.error:
    APP_SETTINGS.update({"video_width": 1280, "video_height": 720})
    constants.WIDTH, constants.HEIGHT = 1280, 720
    WIDTH, HEIGHT = constants.WIDTH, constants.HEIGHT
    screen = pygame.display.set_mode((WIDTH, HEIGHT))

pygame.display.set_caption("ATOF")

import engine
import open_world
import updater
from video_intro import play_intro_videos, play_splash_screens
LANGUAGES = list(engine.SUPPORTED_LANGUAGES)
_UPDATE_CHECKER = updater.UpdateChecker(constants.GAME_VERSION)
_RELEASES_URL = "https://github.com/Mister-Atom2026/ATOF/releases"

COLOR_BG = (0, 0, 0)
COLOR_WHITE = (255, 255, 255)
COLOR_ORANGE = (212, 91, 18)
COLOR_BROWN = (60, 40, 30)
def _menu_font_path(weight="regular"):
    try:
        return str(engine._resolve_font_path(weight))
    except Exception:
        return str(engine._FONT_PATH)


def _logo_font(size):
    """Display font (Tektur Bold) for the ATOF logo; Inter bold as fallback."""
    try:
        return engine.load_display_font(size)
    except Exception:
        try:
            return pygame.font.Font(_menu_font_path("bold"), size)
        except (pygame.error, OSError):
            return pygame.font.Font(None, size)


try:
    logo_font = _logo_font(150)
    menu_font = pygame.font.Font(_menu_font_path("semibold"), 70)
    settings_font = pygame.font.Font(_menu_font_path("regular"), 42)
    update_font = pygame.font.Font(_menu_font_path("medium"), 22)
except (pygame.error, OSError):
    logo_font = pygame.font.Font(None, 150)
    menu_font = pygame.font.Font(None, 70)
    settings_font = pygame.font.Font(None, 42)
    update_font = pygame.font.Font(None, 22)


def rebuild_fonts():
    global logo_font, menu_font, settings_font
    try:
        logo_font = _logo_font(min(150, max(80, HEIGHT // 6)))
        menu_font = pygame.font.Font(_menu_font_path("semibold"), min(70, max(40, HEIGHT // 10)))
        settings_font = pygame.font.Font(_menu_font_path("regular"), min(42, max(24, HEIGHT // 17)))
    except (pygame.error, OSError):
        logo_font = pygame.font.Font(None, min(150, max(80, HEIGHT // 6)))
        menu_font = pygame.font.Font(None, min(70, max(40, HEIGHT // 10)))
        settings_font = pygame.font.Font(None, min(42, max(24, HEIGHT // 17)))

rebuild_fonts()

APP_STATS = load_statistics()
engine.configure_audio(APP_SETTINGS)


MAIN_MENU_MUSIC_PATH = Path("music") / "main_menu_theme.mp3"
MENU_MUSIC_FADEOUT_MS = 600


def get_menu_music_path():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return root / MAIN_MENU_MUSIC_PATH


def load_and_play_menu_music():
    try:
        track_path = get_menu_music_path()
        if not track_path.exists():
            return False
        pygame.mixer.music.load(str(track_path))
        engine.configure_audio(APP_SETTINGS)
        pygame.mixer.music.play(-1)
        return True
    except (pygame.error, OSError):
        return False


def fade_out_menu_music(fade_ms=MENU_MUSIC_FADEOUT_MS):
    try:
        if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
            pygame.mixer.music.fadeout(max(0, int(fade_ms)))
        else:
            pygame.mixer.music.stop()
    except pygame.error:
        pass

translations = {
    "English": {
        "play": "Play",
        "settings": "Settings",
        "tutorial": "Tutorial",
        "additional_content": "Additional Content",
        "exit": "Exit",
        "hint": "[F] Enter Car",
        "enter": "[E] Enter House",
        "exit_h": "[E] Exit House",
        "resume": "Resume",
        "stats": "Stats",
        "last_session_stats": "Last Session Statistics",
        "stats_money": "Balance: {money} ₭",
        "stats_time": "In-game time: {time}",
        "stats_treasures": "Treasures found: {treasures}",
        "stats_earned": "Total earned: {amount} ₭",
        "stats_spent": "Total spent: {amount} ₭",
        "stats_hint": "Press Esc or Enter to return",
        "load_save": "Load Save",
        "no_save": "No saved game was found",
        "stats_honor": "Honor: {value}",
        "stats_respect": "Respect: {value}",
        "fine": "Fine", "bribe": "Police bribe",
        "menu": "To Menu",
        "music_vol": "Music Volume",
        "npc_vol": "NPC Volume",
        "crash_vol": "Crash Volume",
        "button_vol": "Button Volume",
        "footsteps_vol": "Footsteps Volume",
        "volume": "Volume",
        "audio_hint": "Up/Down selects a sound; Left/Right adjusts it; Esc returns",
        "lang": "Language",
        "back": "Back",
        "confirm_q": "Exit the game?",
        "confirm_w": "The game will close.",
        "yes": "YES",
        "no": "NO",
    },
    "Українська": {
        "play": "Грати",
        "settings": "Налаштування",
        "tutorial": "Навчання",
        "additional_content": "Додатковий контент",
        "exit": "Вихід",
        "hint": "[F] Сісти в авто",
        "enter": "[E] Увійти в дім",
        "exit_h": "[E] Вийти з дому",
        "resume": "Продовжити",
        "stats": "Статистика",
        "last_session_stats": "Статистика останньої сесії",
        "stats_money": "Баланс: {money} ₭",
        "stats_time": "Ігровий час: {time}",
        "stats_treasures": "Знайдено скарбів: {treasures}",
        "stats_earned": "Всього зароблено: {amount} ₭",
        "stats_spent": "Всього витрачено: {amount} ₭",
        "stats_hint": "Натисніть Esc або Enter, щоб повернутися",
        "load_save": "Завантажити збереження",
        "no_save": "Збереження не знайдено",
        "stats_honor": "Честь: {value}",
        "stats_respect": "Повага: {value}",
        "fine": "Штраф", "bribe": "Хабар поліції",
        "menu": "В меню",
        "music_vol": "Гучність музики",
        "npc_vol": "Гучність НПС",
        "crash_vol": "Гучність аварій",
        "button_vol": "Гучність кнопок",
        "footsteps_vol": "Гучність кроків",
        "volume": "Гучність",
        "audio_hint": "←/→ змінює гучність; ↑/↓ обирає звук; Esc — назад",
        "lang": "Мова",
        "back": "Назад",
        "confirm_q": "Вийти з гри?",
        "confirm_w": "Гру буде закрито.",
        "yes": "ТАК",
        "no": "НІ",
    },
    "Русский": {
        "play": "Играть",
        "settings": "Настройки",
        "tutorial": "Обучение",
        "additional_content": "Дополнительный контент",
        "exit": "Выход",
        "hint": "[F] Сесть в авто",
        "enter": "[E] Войти в дом",
        "exit_h": "[E] Выйти из дома",
        "resume": "Продолжить",
        "stats": "Статистика",
        "last_session_stats": "Статистика последней сессии",
        "stats_money": "Баланс: {money} ₭",
        "stats_time": "Игровое время: {time}",
        "stats_treasures": "Найдено сокровищ: {treasures}",
        "stats_earned": "Всего заработано: {amount} ₭",
        "stats_spent": "Всего потрачено: {amount} ₭",
        "stats_hint": "Нажмите Esc или Enter, чтобы вернуться",
        "load_save": "Загрузить сохранение",
        "no_save": "Сохранение не найдено",
        "stats_honor": "Честь: {value}",
        "stats_respect": "Уважение: {value}",
        "fine": "Штраф", "bribe": "Взятка полиции",
        "menu": "В меню",
        "music_vol": "Громкость музыки",
        "npc_vol": "Громкость НПС",
        "crash_vol": "Громкость аварий",
        "button_vol": "Громкость кнопок",
        "footsteps_vol": "Громкость шагов",
        "volume": "Громкость",
        "audio_hint": "←/→ меняет громкость; ↑/↓ выбирает звук; Esc — назад",
        "lang": "Язык",
        "back": "Назад",
        "confirm_q": "Выйти из игры?",
        "confirm_w": "Игра будет закрыта.",
        "yes": "ДА",
        "no": "НЕТ",
    },
    "Español": {
        "play": "Jugar",
        "settings": "Ajustes",
        "tutorial": "Tutorial",
        "additional_content": "Contenido adicional",
        "exit": "Salir",
        "hint": "[F] Subir al coche",
        "enter": "[E] Entrar en casa",
        "exit_h": "[E] Salir de casa",
        "resume": "Reanudar",
        "stats": "Estadísticas",
        "last_session_stats": "Estadísticas de la última sesión",
        "stats_money": "Saldo: {money} ₭",
        "stats_time": "Hora del juego: {time}",
        "stats_treasures": "Tesoros encontrados: {treasures}",
        "stats_earned": "Total ganado: {amount} ₭",
        "stats_spent": "Total gastado: {amount} ₭",
        "stats_hint": "Pulsa Esc o Enter para volver",
        "load_save": "Cargar partida",
        "no_save": "No se encontró ninguna partida guardada",
        "stats_honor": "Honor: {value}",
        "stats_respect": "Respeto: {value}",
        "fine": "Multa", "bribe": "Soborno policial",
        "menu": "Volver al menú",
        "music_vol": "Volumen de la música",
        "npc_vol": "Volumen de los NPC",
        "crash_vol": "Volumen de choques",
        "button_vol": "Volumen de botones",
        "footsteps_vol": "Volumen de pasos",
        "volume": "Volumen",
        "audio_hint": "↑/↓ elegir sonido; ←/→ ajustar volumen; Esc para volver",
        "lang": "Idioma",
        "back": "Atrás",
        "confirm_q": "¿Salir del juego?",
        "confirm_w": "El juego se cerrará.",
        "yes": "SÍ",
        "no": "NO",
    },
    "Deutsch": {
        "play": "Spielen",
        "settings": "Einstellungen",
        "tutorial": "Tutorial",
        "additional_content": "Zusatzinhalte",
        "exit": "Beenden",
        "hint": "[F] Ins Auto steigen",
        "enter": "[E] Haus betreten",
        "exit_h": "[E] Haus verlassen",
        "resume": "Fortsetzen",
        "stats": "Statistik",
        "last_session_stats": "Statistik der letzten Sitzung",
        "stats_money": "Kontostand: {money} ₭",
        "stats_time": "Uhrzeit im Spiel: {time}",
        "stats_treasures": "Gefundene Schätze: {treasures}",
        "stats_earned": "Insgesamt verdient: {amount} ₭",
        "stats_spent": "Insgesamt ausgegeben: {amount} ₭",
        "stats_hint": "Esc oder Enter drücken, um zurückzukehren",
        "load_save": "Spielstand laden",
        "no_save": "Kein Spielstand gefunden",
        "stats_honor": "Ehre: {value}",
        "stats_respect": "Ansehen: {value}",
        "fine": "Bußgeld", "bribe": "Polizei-Bestechung",
        "menu": "Zum Hauptmenü",
        "music_vol": "Musiklautstärke",
        "npc_vol": "NPC-Lautstärke",
        "crash_vol": "Lautstärke für Unfälle",
        "button_vol": "Tastenlautstärke",
        "footsteps_vol": "Schrittlautstärke",
        "volume": "Lautstärke",
        "audio_hint": "↑/↓ Ton wählen; ←/→ Lautstärke ändern; Esc zurück",
        "lang": "Sprache",
        "back": "Zurück",
        "confirm_q": "Spiel beenden?",
        "confirm_w": "Das Spiel wird geschlossen.",
        "yes": "JA",
        "no": "NEIN",
    },
    "Français": {
        "play": "Jouer",
        "settings": "Paramètres",
        "tutorial": "Tutoriel",
        "additional_content": "Contenu supplémentaire",
        "exit": "Quitter",
        "hint": "[F] Monter en voiture",
        "enter": "[E] Entrer dans la maison",
        "exit_h": "[E] Sortir de la maison",
        "resume": "Reprendre",
        "stats": "Statistiques",
        "last_session_stats": "Statistiques de la dernière session",
        "stats_money": "Solde : {money} ₭",
        "stats_time": "Heure en jeu : {time}",
        "stats_treasures": "Trésors trouvés : {treasures}",
        "stats_earned": "Total gagné : {amount} ₭",
        "stats_spent": "Total dépensé : {amount} ₭",
        "stats_hint": "Appuyez sur Échap ou Entrée pour revenir",
        "load_save": "Charger la sauvegarde",
        "no_save": "Aucune sauvegarde trouvée",
        "stats_honor": "Honneur : {value}",
        "stats_respect": "Respect : {value}",
        "fine": "Amende", "bribe": "Pot-de-vin policier",
        "menu": "Menu principal",
        "music_vol": "Volume de la musique",
        "npc_vol": "Volume des PNJ",
        "crash_vol": "Volume des collisions",
        "button_vol": "Volume des boutons",
        "footsteps_vol": "Volume des pas",
        "volume": "Volume",
        "audio_hint": "↑/↓ choisir le son ; ←/→ régler le volume ; Échap pour revenir",
        "lang": "Langue",
        "back": "Retour",
        "confirm_q": "Quitter le jeu ?",
        "confirm_w": "Le jeu va se fermer.",
        "yes": "OUI",
        "no": "NON",
    },
}

_RECORD_TRANSLATIONS = {
    "English": {
        "stats_max_speed": "Top speed: {value} km/h",
        "stats_longest_drift": "Longest drift: {value} m",
        "stats_no_crash": "Longest drive without a crash: {value} m",
    },
    "Українська": {
        "stats_max_speed": "Максимальна швидкість: {value} км/год",
        "stats_longest_drift": "Найдовший занос: {value} м",
        "stats_no_crash": "Найдовша поїздка без аварій: {value} м",
    },
    "Русский": {
        "stats_max_speed": "Максимальная скорость: {value} км/ч",
        "stats_longest_drift": "Самый длинный занос: {value} м",
        "stats_no_crash": "Самая длинная поездка без аварий: {value} м",
    },
    "Español": {
        "stats_max_speed": "Velocidad máxima: {value} km/h",
        "stats_longest_drift": "Derrape más largo: {value} m",
        "stats_no_crash": "Trayecto más largo sin choque: {value} m",
    },
    "Deutsch": {
        "stats_max_speed": "Höchstgeschwindigkeit: {value} km/h",
        "stats_longest_drift": "Längster Drift: {value} m",
        "stats_no_crash": "Längste Fahrt ohne Unfall: {value} m",
    },
    "Français": {
        "stats_max_speed": "Vitesse maximale : {value} km/h",
        "stats_longest_drift": "Dérapage le plus long : {value} m",
        "stats_no_crash": "Trajet le plus long sans accident : {value} m",
    },
}
for _language, _labels in _RECORD_TRANSLATIONS.items():
    translations[_language].update(_labels)

_VIDEO_TRANSLATIONS = {
    "English": {
        "video": "Video", "window_mode": "Window mode", "window_mode_value": "Resizable",
        "resolution": "Resolution", "fps_limit": "Frame rate limit", "fps_unlimited": "Unlimited",
        "video_hint": "FPS is not monitor Hz. Use □ in the title bar to maximize.",
    },
    "Українська": {
        "video": "Відео", "window_mode": "Режим вікна", "window_mode_value": "Змінний розмір",
        "resolution": "Роздільність", "fps_limit": "Ліміт кадрів (FPS)", "fps_unlimited": "Без обмежень",
        "video_hint": "FPS — не герци монітора. Натисніть □ у заголовку, щоб розгорнути вікно.",
    },
    "Русский": {
        "video": "Видео", "window_mode": "Режим окна", "window_mode_value": "Изменяемый размер",
        "resolution": "Разрешение", "fps_limit": "Лимит кадров (FPS)", "fps_unlimited": "Без ограничений",
        "video_hint": "FPS — не герцы монитора. Нажмите □ в заголовке, чтобы развернуть окно.",
    },
    "Español": {
        "video": "Vídeo", "window_mode": "Modo de ventana", "window_mode_value": "Redimensionable",
        "resolution": "Resolución", "fps_limit": "Límite de fotogramas (FPS)", "fps_unlimited": "Sin límite",
        "video_hint": "FPS no son los Hz. Usa □ en la barra superior para maximizar.",
    },
    "Deutsch": {
        "video": "Video", "window_mode": "Fenstermodus", "window_mode_value": "Größe änderbar",
        "resolution": "Auflösung", "fps_limit": "Bildratenlimit (FPS)", "fps_unlimited": "Unbegrenzt",
        "video_hint": "FPS sind nicht Monitor-Hz. Mit □ in der Titelleiste maximieren.",
    },
    "Français": {
        "video": "Vidéo", "window_mode": "Mode fenêtre", "window_mode_value": "Redimensionnable",
        "resolution": "Résolution", "fps_limit": "Limite d’images (FPS)", "fps_unlimited": "Illimitée",
        "video_hint": "Les FPS ne sont pas les Hz. Cliquez sur □ dans la barre de titre.",
    },
}
for _language, _labels in _VIDEO_TRANSLATIONS.items():
    translations[_language].update(_labels)

_CONTROLS_TRANSLATIONS = {
    "English": {
        "controls_up": "Up / Forward",
        "controls_down": "Down / Brake",
        "controls_left": "Left",
        "controls_right": "Right",
        "controls_interact": "Interact (E)",
        "controls_enter_vehicle": "Enter/Exit vehicle (F)",
        "controls_reload": "Reload (R)",
        "controls_sprint": "Sprint (Shift)",
        "controls_map": "Map (Tab)",
        "controls_phone": "Phone (P)",
        "controls_handbrake": "Handbrake (Space)",
        "controls_quick_nav": "Quick locations (K)",
        "controls_journal": "Journal (J)",
        "controls_hint": "Enter: rebind, Esc: back",
    },
    "Українська": {
        "controls_up": "Вгору / Вперед",
        "controls_down": "Вниз / Гальмо",
        "controls_left": "Вліво",
        "controls_right": "Вправо",
        "controls_interact": "Взаємодія (E)",
        "controls_enter_vehicle": "Сісти/вийти з авто (F)",
        "controls_reload": "Перезарядка (R)",
        "controls_sprint": "Біг (Shift)",
        "controls_map": "Мапа (Tab)",
        "controls_phone": "Телефон (P)",
        "controls_handbrake": "Ручник (Space)",
        "controls_quick_nav": "Швидкі точки (K)",
        "controls_journal": "Журнал (J)",
        "controls_hint": "Enter: змінити, Esc: назад",
    },
    "Русский": {
        "controls_up": "Вверх / Вперед",
        "controls_down": "Вниз / Тормоз",
        "controls_left": "Влево",
        "controls_right": "Вправо",
        "controls_interact": "Взаимодействие (E)",
        "controls_enter_vehicle": "Сесть/выйти из авто (F)",
        "controls_reload": "Перезарядка (R)",
        "controls_sprint": "Бег (Shift)",
        "controls_map": "Карта (Tab)",
        "controls_phone": "Телефон (P)",
        "controls_handbrake": "Ручник (Space)",
        "controls_quick_nav": "Быстрые точки (K)",
        "controls_journal": "Журнал (J)",
        "controls_hint": "Enter: изменить, Esc: назад",
    },
    "Español": {
        "controls_up": "Arriba / Adelante",
        "controls_down": "Abajo / Frenar",
        "controls_left": "Izquierda",
        "controls_right": "Derecha",
        "controls_interact": "Interactuar (E)",
        "controls_enter_vehicle": "Entrar/salir del coche (F)",
        "controls_reload": "Recargar (R)",
        "controls_sprint": "Correr (Shift)",
        "controls_map": "Mapa (Tab)",
        "controls_phone": "Teléfono (P)",
        "controls_handbrake": "Freno de mano (Space)",
        "controls_quick_nav": "Puntos rápidos (K)",
        "controls_journal": "Diario (J)",
        "controls_hint": "Enter: reasignar, Esc: volver",
    },
    "Deutsch": {
        "controls_up": "Oben / Vorwärts",
        "controls_down": "Unten / Bremsen",
        "controls_left": "Links",
        "controls_right": "Rechts",
        "controls_interact": "Interagieren (E)",
        "controls_enter_vehicle": "Ein-/Aussteigen (F)",
        "controls_reload": "Nachladen (R)",
        "controls_sprint": "Sprinten (Shift)",
        "controls_map": "Karte (Tab)",
        "controls_phone": "Telefon (P)",
        "controls_handbrake": "Handbremse (Space)",
        "controls_quick_nav": "Schnellpunkte (K)",
        "controls_journal": "Journal (J)",
        "controls_hint": "Enter: neu belegen, Esc: zurück",
    },
    "Français": {
        "controls_up": "Haut / Avant",
        "controls_down": "Bas / Frein",
        "controls_left": "Gauche",
        "controls_right": "Droite",
        "controls_interact": "Interagir (E)",
        "controls_enter_vehicle": "Monter/descendre de voiture (F)",
        "controls_reload": "Recharger (R)",
        "controls_sprint": "Courir (Shift)",
        "controls_map": "Carte (Tab)",
        "controls_phone": "Téléphone (P)",
        "controls_handbrake": "Frein à main (Space)",
        "controls_quick_nav": "Points rapides (K)",
        "controls_journal": "Journal (J)",
        "controls_hint": "Entrée : réattribuer, Échap : retour",
    },
}
for _language, _labels in _CONTROLS_TRANSLATIONS.items():
    translations[_language].update(_labels)

_UPDATE_LEGAL_TRANSLATIONS = {
    "English": {
        "update_available": "Update available: v{version} — click to download",
        "legal_docs": "Licenses & Legal",
        "legal_title": "Licenses, EULA & Privacy",
        "legal_hint": "Left/Right documents  ·  Up/Down/wheel scroll  ·  Esc — back",
    },
    "Українська": {
        "update_available": "Доступне оновлення: v{version} — натисніть, щоб завантажити",
        "legal_docs": "Ліцензії та право",
        "legal_title": "Ліцензії, EULA та конфіденційність",
        "legal_hint": "←/→ документи  ·  ↑/↓/коліщатко прокрутка  ·  Esc — назад",
    },
    "Русский": {
        "update_available": "Доступно обновление: v{version} — нажмите, чтобы скачать",
        "legal_docs": "Лицензии и право",
        "legal_title": "Лицензии, EULA и конфиденциальность",
        "legal_hint": "←/→ документы  ·  ↑/↓/колесо прокрутка  ·  Esc — назад",
    },
    "Español": {
        "update_available": "Actualización disponible: v{version} — haz clic para descargar",
        "legal_docs": "Licencias y aspectos legales",
        "legal_title": "Licencias, EULA y privacidad",
        "legal_hint": "←/→ documentos  ·  ↑/↓/rueda desplazarse  ·  Esc — atrás",
    },
    "Deutsch": {
        "update_available": "Update verfügbar: v{version} — klicken zum Herunterladen",
        "legal_docs": "Lizenzen & Rechtliches",
        "legal_title": "Lizenzen, EULA & Datenschutz",
        "legal_hint": "←/→ Dokumente  ·  ↑/↓/Rad blättern  ·  Esc — zurück",
    },
    "Français": {
        "update_available": "Mise à jour disponible : v{version} — cliquez pour télécharger",
        "legal_docs": "Licences et mentions légales",
        "legal_title": "Licences, EULA et confidentialité",
        "legal_hint": "←/→ documents  ·  ↑/↓/molette défiler  ·  Échap — retour",
    },
}
for _language, _labels in _UPDATE_LEGAL_TRANSLATIONS.items():
    translations[_language].update(_labels)



def draw_logo():
    # Subtle soft drop shadow + crisp ATOF display logo with version pill
    atom_shadow = logo_font.render("ATO", True, (8, 8, 12))
    f_shadow = logo_font.render("F", True, (8, 8, 12))
    atom_surface = logo_font.render("ATO", True, (242, 120, 32))
    f_surface = logo_font.render("F", True, (255, 198, 112))
    lx, ly = 56, 36
    screen.blit(atom_shadow, (lx + 3, ly + 4))
    screen.blit(f_shadow, (lx + atom_surface.get_width() + 3, ly + 4))
    screen.blit(atom_surface, (lx, ly))
    screen.blit(f_surface, (lx + atom_surface.get_width(), ly))
    # Subtle accent underline bar under logo
    bar_w = atom_surface.get_width() + f_surface.get_width()
    bar_y = ly + atom_surface.get_height() + 2
    pygame.draw.rect(screen, engine_ui.MENU_ACCENT, (lx, bar_y, min(bar_w, 120), 4), border_radius=2)
    # Version pill in top-right corner
    ver_surf = update_font.render(f"v{VERSION}", True, (220, 228, 240))
    pw, ph = ver_surf.get_width() + 22, ver_surf.get_height() + 10
    pr = pygame.Rect(WIDTH - pw - 36, 34, pw, ph)
    pill = pygame.Surface((pw, ph), pygame.SRCALPHA)
    pill.fill((18, 22, 34, 175))
    screen.blit(pill, pr.topleft)
    pygame.draw.rect(screen, (255, 174, 72, 130), pr, 1, border_radius=ph // 2)
    screen.blit(ver_surf, ver_surf.get_rect(center=pr.center))


def get_menu_rects(options):
    rows = engine_ui.menu_rows(screen.get_size(), len(options), top=216, bottom=56, max_width=520, max_height=62)
    for row in rows:
        row.x = min(56, max(0, screen.get_width() - 1))
        row.width = max(1, min(520, screen.get_width() - row.x - 36))
    return rows


def get_menu_hitboxes(options, layout_rects):
    """Create click targets around the visible menu labels, not arbitrary rows."""
    hitboxes = []
    for option, layout_rect in zip(options, layout_rects):
        label_rect = engine_ui.render_fitted(
            menu_font, option, COLOR_WHITE, layout_rect.width
        ).get_rect(topleft=layout_rect.topleft)
        hitboxes.append(label_rect.inflate(32, 24).move(0, -18))
    return hitboxes


def render_main_menu_labels(options, max_width, color=COLOR_WHITE):
    """Render every menu option at one shared font size that fits max_width."""
    max_width = max(1, max_width)
    scale = 1.0
    for option in options:
        width = menu_font.size(option)[0]
        if width > max_width:
            scale = min(scale, max_width / width)
    surfaces = []
    for option in options:
        surface = menu_font.render(option, True, color)
        if scale < 1.0:
            surface = pygame.transform.smoothscale(
                surface,
                (max(1, round(surface.get_width() * scale)),
                 max(1, round(surface.get_height() * scale))),
            )
        surfaces.append(surface)
    return surfaces


def apply_video_settings():
    global screen, WIDTH, HEIGHT, logo_font, menu_font, settings_font
    screen = engine.apply_video_settings(APP_SETTINGS)
    WIDTH, HEIGHT = screen.get_size()
    pygame.display.set_caption("ATOF")
    rebuild_fonts()
    save_settings(APP_SETTINGS)


def launch_open_world(continue_game, save_data=None):
    global screen, WIDTH, HEIGHT
    fade_out_menu_music()
    load_options = {"save_data": save_data} if save_data is not None else {}
    result = open_world.run(
        screen,
        APP_SETTINGS,
        continue_game=continue_game,
        **load_options,
    )
    screen = pygame.display.get_surface()
    WIDTH, HEIGHT = screen.get_size()
    rebuild_fonts()
    APP_STATS.clear()
    APP_STATS.update(load_statistics())
    engine.configure_audio(APP_SETTINGS)
    if result == "EXIT":
        return False
    load_and_play_menu_music()
    return True


def start_open_world():
    import save_system
    game_save = save_system.load_latest()
    if game_save is None:
        game_save = engine.load_game_save()
    if game_save is not None:
        return launch_open_world(continue_game=True, save_data=game_save)
    return launch_open_world(continue_game=False)


def choose_saved_game():
    import save_system
    slot = engine.save_slot_menu(screen, settings_font, settings_font, APP_SETTINGS,
                                 translations, LANGUAGES, load_mode=True)
    if slot == "EXIT":
        return False
    if slot == "BACK":
        return "BACK"
    data = save_system.load_slot(slot)
    if data is None:
        return "BACK"
    return launch_open_world(continue_game=True, save_data=data)


def activate_menu_option(index):
    global screen, WIDTH, HEIGHT
    if index == 5:
        return choose_saved_game()
    if index == 0:
        return start_open_world()

    if index == 1:
        engine.fade_menu_out(screen)
        result = engine.settings_sub_menu(
            screen,
            settings_font,
            APP_SETTINGS,
            translations,
            LANGUAGES,
            on_change=save_settings,
            fade_in=True,
        )
        if result == "VIDEO_CHANGED":
            apply_video_settings()
        return "BACK" if result != "EXIT" else "EXIT"

    if index == 2:
        engine.fade_menu_out(screen)
        result = engine.tutorial_menu(
            screen,
            settings_font,
            APP_SETTINGS,
            translations,
            LANGUAGES,
            fade_in=True,
        )
        return "BACK" if result != "EXIT" else "EXIT"

    if index == 3:
        language = LANGUAGES[APP_SETTINGS["lang_idx"]]
        result = additional_content_menu(screen, translations[language])
        return result if result in ("EXIT", "BACK") else "BACK"

    language = LANGUAGES[APP_SETTINGS["lang_idx"]]
    return False if engine.confirm_dialog(
        screen,
        settings_font,
        settings_font,
        translations[language],
    ) else "BACK"


def _wrap_text(text, font, max_width):
    words = text.split()
    lines = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and font.size(candidate)[0] > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _legal_documents():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    docs = []
    for name in ("EULA.txt", "PRIVACY.md", "LICENSE", "CREDITS.md"):
        path = root / name
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            content = f"[{name} is not available in this build]"
        docs.append((name, content))
    return docs


def legal_viewer(screen, text):
    """In-game reader for EULA / Privacy Policy / License / Credits."""
    docs = _legal_documents()
    body_font = pygame.font.Font(_menu_font_path("regular"), 18)
    title_font = engine.load_display_font(30)
    small = pygame.font.Font(_menu_font_path("regular"), 15)
    line_h = 25
    index = 0
    scroll = 0

    clock = pygame.time.Clock()
    pygame.mouse.set_visible(True)
    while True:
        width, height = screen.get_size()
        index %= len(docs)
        body_width = width - 140
        name, body_text = docs[index]
        # Re-wrap for the current window width (cheap enough for these docs).
        lines = []
        for raw in body_text.splitlines():
            if not raw.strip():
                lines.append("")
            else:
                lines.extend(_wrap_text(raw, body_font, body_width))
        panel = pygame.Rect(44, 128, width - 88, height - 128 - 62)
        visible = max(1, (panel.height - 24) // line_h)
        max_scroll = max(0, len(lines) - visible)
        scroll = max(0, min(scroll, max_scroll))

        screen.fill((16, 16, 22))
        title = title_font.render(text["legal_title"], True, (238, 200, 120))
        screen.blit(title, (44, 22))

        tab_x = 44
        tab_rects = []
        for tab_index, (doc_name, _) in enumerate(docs):
            label = small.render(doc_name, True, (24, 20, 12) if tab_index == index else (205, 208, 218))
            rect = pygame.Rect(tab_x, 74, label.get_width() + 30, 32)
            pygame.draw.rect(
                screen,
                (212, 145, 60) if tab_index == index else (40, 42, 54),
                rect,
                border_radius=8,
            )
            screen.blit(label, (rect.x + 15, rect.y + 8))
            tab_rects.append(rect)
            tab_x += rect.width + 10

        pygame.draw.rect(screen, (26, 27, 36), panel, border_radius=10)
        pygame.draw.rect(screen, (58, 58, 72), panel, 1, border_radius=10)
        previous_clip = screen.get_clip()
        screen.set_clip(panel.inflate(-14, -10))
        line_y = panel.y + 14
        for line in lines[scroll:scroll + visible]:
            rendered = body_font.render(line, True, (225, 225, 230))
            screen.blit(rendered, (panel.x + 18, line_y))
            line_y += line_h
        screen.set_clip(previous_clip)

        if max_scroll:
            track = pygame.Rect(panel.right - 8, panel.y + 10, 4, panel.height - 20)
            pygame.draw.rect(screen, (48, 48, 60), track, border_radius=2)
            thumb_h = max(24, int(track.height * visible / len(lines)))
            thumb_y = track.y + int((track.height - thumb_h) * (scroll / max_scroll))
            pygame.draw.rect(screen, (212, 145, 60), pygame.Rect(track.x, thumb_y, 4, thumb_h), border_radius=2)

        hint = small.render(text["legal_hint"], True, (150, 152, 160))
        screen.blit(hint, (44, height - 32))
        pygame.display.flip()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return "EXIT"
            if event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                    return "BACK"
                elif event.key in (pygame.K_LEFT, pygame.K_a):
                    index = (index - 1) % len(docs)
                    scroll = 0
                elif event.key in (pygame.K_RIGHT, pygame.K_d):
                    index = (index + 1) % len(docs)
                    scroll = 0
                elif event.key == pygame.K_UP:
                    scroll -= 1
                elif event.key == pygame.K_DOWN:
                    scroll += 1
                elif event.key == pygame.K_PAGEUP:
                    scroll -= visible
                elif event.key == pygame.K_PAGEDOWN:
                    scroll += visible
                elif event.key == pygame.K_HOME:
                    scroll = 0
                elif event.key == pygame.K_END:
                    scroll = max_scroll
            elif event.type == pygame.MOUSEWHEEL:
                scroll -= event.y * 2
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for tab_index, rect in enumerate(tab_rects):
                    if rect.collidepoint(event.pos) and tab_index != index:
                        index = tab_index
                        scroll = 0
                        break
        clock.tick(60)


def additional_content_menu(screen, text):
    """Submenu behind “Additional Content”: stats + legal documents."""
    while True:
        choice, _ = engine.selection_menu(
            screen,
            text["additional_content"],
            [text["stats"], text["legal_docs"]],
            settings_font,
            settings_font,
            text["back"],
            APP_SETTINGS,
        )
        if choice == "EXIT":
            return "EXIT"
        if choice == "BACK":
            return "BACK"
        if choice == 0:
            stats_text = dict(text)
            stats_text["stats_title"] = text["last_session_stats"]
            engine.fade_menu_out(screen)
            result = engine.stats_dialog(
                screen, settings_font, settings_font, stats_text, APP_STATS, fade_in=True
            )
            if result == "EXIT":
                return "EXIT"
        elif choice == 1:
            result = legal_viewer(screen, text)
            if result == "EXIT":
                return "EXIT"


def main():
    global screen, WIDTH, HEIGHT
    selected_index = 0
    last_hover_key = None
    clock = pygame.time.Clock()
    needs_fade_in = False

    _UPDATE_CHECKER.start()
    try:
        music_enabled = APP_SETTINGS.get("music_volume", 20) > 0
        if not play_splash_screens(screen, LANGUAGES[APP_SETTINGS.get("lang_idx", 1)], music_enabled=music_enabled):
            return
        if not play_intro_videos(screen):
            return
        load_and_play_menu_music()
        while True:
            language = LANGUAGES[APP_SETTINGS["lang_idx"]]
            text = translations[language]
            option_ids = [0, 5, 1, 2, 3, 4]
            options = [text["play"], text["load_save"], text["settings"], text.get("tutorial", "Tutorial"), text["additional_content"], text["exit"]]

            screen.blit(engine_ui.get_menu_backdrop(screen.get_size()), (0, 0))
            engine_ui.draw_menu_glow_orbs(screen, pygame.time.get_ticks() / 1000.0)
            draw_logo()
            rects = get_menu_rects(options)
            mouse_pos = pygame.mouse.get_pos()

            # Uniform font size and even vertical grid for all 6 menu items.
            row_width = max(1, (rects[0].width - 48) if rects else 460)
            white_labels = render_main_menu_labels(options, row_width, (238, 242, 248))
            orange_labels = render_main_menu_labels(options, row_width, (255, 206, 128))
            hitboxes = [layout_rect.copy() for layout_rect in rects]

            hovered_index = next(
                (index for index, rect in enumerate(hitboxes) if rect.collidepoint(mouse_pos)),
                None,
            )
            hover_key = (hovered_index,)
            if hovered_index is not None and hover_key != last_hover_key:
                selected_index = hovered_index
                engine.play_menu_sound("hover")
            last_hover_key = hover_key

            for index in range(len(options)):
                highlighted = index == selected_index
                rendered = orange_labels[index] if highlighted else white_labels[index]
                engine_ui.draw_gta_menu_button(
                    screen,
                    rects[index],
                    rendered,
                    active=highlighted,
                    radius=10,
                    left_pad=26,
                )

            # Subtle bottom-left key hint line
            hint_surf = update_font.render("↑ / ↓   ·   Enter   ·   Mouse", True, (152, 166, 188))
            screen.blit(hint_surf, (56, HEIGHT - 38))

            update_version = _UPDATE_CHECKER.available_version()
            update_rect = None
            if update_version:
                update_label = text["update_available"].format(version=update_version)
                label_surface = update_font.render(update_label, True, (255, 214, 110))
                pad_x, pad_y = 20, 12
                rect_w = label_surface.get_width() + pad_x * 2
                rect_h = label_surface.get_height() + pad_y * 2
                update_rect = pygame.Rect((WIDTH - rect_w) // 2, HEIGHT - rect_h - 26, rect_w, rect_h)
                hovered_update = update_rect.collidepoint(mouse_pos)
                pygame.draw.rect(
                    screen,
                    (64, 48, 14) if hovered_update else (36, 29, 12),
                    update_rect,
                    border_radius=12,
                )
                pygame.draw.rect(
                    screen,
                    (232, 174, 74) if hovered_update else (128, 100, 44),
                    update_rect,
                    2,
                    border_radius=12,
                )
                screen.blit(label_surface, (update_rect.x + pad_x, update_rect.y + pad_y))

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return

                if event.type == pygame.VIDEORESIZE:
                    screen = engine.apply_window_resize(event.size, APP_SETTINGS)
                    WIDTH, HEIGHT = screen.get_size()
                    rebuild_fonts()
                    save_settings(APP_SETTINGS)

                if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if update_rect is not None and update_rect.collidepoint(event.pos):
                        engine.play_menu_sound("click")
                        webbrowser.open(_UPDATE_CHECKER.release_url or _RELEASES_URL)
                        continue
                    for index, rect in enumerate(hitboxes):
                        if rect.collidepoint(event.pos):
                            selected_index = index
                            engine.play_menu_sound("click")
                            result = activate_menu_option(option_ids[index])
                            if result is False or result == "EXIT":
                                return
                            if result == "BACK":
                                needs_fade_in = True
                            break

                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_UP:
                        selected_index = (selected_index - 1) % len(options)
                        engine.play_menu_sound("hover")
                    elif event.key == pygame.K_DOWN:
                        selected_index = (selected_index + 1) % len(options)
                        engine.play_menu_sound("hover")
                    elif event.key == pygame.K_RETURN:
                        engine.play_menu_sound("click")
                        result = activate_menu_option(option_ids[selected_index])
                        if result is False or result == "EXIT":
                            return
                        if result == "BACK":
                            needs_fade_in = True

            if needs_fade_in:
                engine.fade_menu_in(screen)
                needs_fade_in = False
            else:
                pygame.display.flip()
            clock.tick(constants.FPS)
    finally:
        try:
            save_settings(APP_SETTINGS)
        finally:
            pygame.quit()


if __name__ == "__main__":
    main()
