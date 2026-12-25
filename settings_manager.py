import json
import math
from pathlib import Path
from traffic_patrol_policy import TrafficPatrolPolicy


import os

_SETTINGS_DIR = Path(os.path.expanduser("~/.atof"))
_SETTINGS_DIR.mkdir(parents=True, exist_ok=True)

SETTINGS_PATH = _SETTINGS_DIR / "config.json"
STATISTICS_PATH = _SETTINGS_DIR / "statistics.json"
GAME_SAVE_PATH = _SETTINGS_DIR / "savegame.json"
PHONE_SETTINGS_PATH = _SETTINGS_DIR / "phone_settings.json"
SAVE_SLOTS_DIR = _SETTINGS_DIR / "saves"
SAVE_SLOTS_DIR.mkdir(parents=True, exist_ok=True)

SAVE_SLOT_COUNT = 5
DEFAULT_KEYS: dict[str, int] = {
    "up": 1073741906,
    "down": 1073741905,
    "left": 1073741904,
    "right": 1073741903,
    "map": 9,
}
DEFAULT_SETTINGS = {
    "music_volume": 20,
    "npc_volume": 100,
    "crash_volume": 100,
    "button_volume": 100,
    "footsteps_volume": 100,
    "lang_idx": 1,
    "video_width": 1280,
    "video_height": 720,
    "fps_limit": 60,
    "autosave_enabled": True,
    "keys": DEFAULT_KEYS,
}
_VOLUME_KEYS = ("music_volume", "npc_volume", "crash_volume", "button_volume", "footsteps_volume")
_LANGUAGE_COUNT = 6
_FPS_LIMITS = (0, 30, 60, 75, 90, 120, 144, 165, 240)
_STATISTICS_NUMBER_KEYS = ("money", "earned", "spent", "treasures")
_STATISTICS_RECORD_KEYS = (
    "max_speed_kmh",
    "longest_drift_m",
    "distance_without_crash_m",
)
_HONOR_MIN, _HONOR_MAX = -100.0, 100.0
_WEAPON_MAGAZINE_CAPACITIES = {
    "pistol": 7,
    "uzi": 30,
    "shotgun": 5,
    "rifle": 50,
    "machinegun": 100,
}
_WEAPON_RESERVE_CAPACITIES = {
    "pistol": 49,
    "uzi": 180,
    "shotgun": 25,
    "rifle": 150,
    "machinegun": 300,
}
_WEAPON_MODS = {
    "extended_magazine",
    "quick_extractor",
    "silencer",
    "collimator",
    "compensator",
    "reinforced_barrel",
}
_VEHICLE_CLASSES = {"sport", "stolen-sedan", "stolen-police"}


def _bounded_int(value, default, minimum, maximum):
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        number = default
    return max(minimum, min(maximum, number))


def _finite_number(value, default=0.0, minimum=0.0, maximum=1_000_000_000.0):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    try:
        number = float(value)
    except OverflowError:
        return default
    if not math.isfinite(number):
        return default
    return max(minimum, min(maximum, number))


def _normalize_weapon_ammo(values, field, capacities):
    raw = values.get(field)
    if not isinstance(raw, dict):
        return {}
    return {
        weapon: _bounded_int(raw[weapon], capacity, 0, capacity)
        for weapon, capacity in capacities.items()
        if weapon in raw
    }


def _normalize_weapon_item(item):
    if not isinstance(item, dict):
        return None
    wtype = item.get("type")
    if wtype == "knife":
        return {"type": "knife"}
    if wtype not in _WEAPON_MAGAZINE_CAPACITIES:
        return None
    raw_mods = item.get("mods", [])
    mods = list(dict.fromkeys(
        mod for mod in raw_mods
        if isinstance(mod, str)
        and mod in _WEAPON_MODS
        and (mod != "quick_extractor" or wtype == "shotgun")
        and (mod != "extended_magazine" or wtype != "shotgun")
    )) if isinstance(raw_mods, list) else []
    capacity = _WEAPON_MAGAZINE_CAPACITIES[wtype]
    if "extended_magazine" in mods:
        capacity = round(capacity * 1.35)
    return {
        "type": wtype,
        "ammo": _bounded_int(item.get("ammo"), capacity, 0, capacity),
        "reserve": _bounded_int(item.get("reserve"), 0, 0, _WEAPON_RESERVE_CAPACITIES[wtype]),
        "mods": mods,
    }


def _normalize_weapon_items(items, limit):
    if not isinstance(items, list):
        return []
    normalized = []
    for item in items[:limit]:
        norm = _normalize_weapon_item(item)
        if norm is not None:
            normalized.append(norm)
    return normalized


def _normalize_garage_cars(values):
    raw_cars = values.get("garage_cars")
    if not isinstance(raw_cars, list):
        return None

    cars = []
    for raw_car in raw_cars[:6]:
        if not isinstance(raw_car, dict):
            continue
        vehicle_class = raw_car.get("vehicle_class")
        if vehicle_class not in _VEHICLE_CLASSES:
            vehicle_class = "sport"
        name = raw_car.get("name")
        cars.append({
            "name": name if isinstance(name, str) else vehicle_class.replace("-", " ").title(),
            "vehicle_class": vehicle_class,
            "engine_upgrade": _bounded_int(raw_car.get("engine_upgrade"), 0, 0, 5),
            "wheel_upgrade": _bounded_int(raw_car.get("wheel_upgrade"), 0, 0, 5),
            "health": _finite_number(raw_car.get("health"), default=200.0, maximum=200.0),
            "is_broken": bool(raw_car.get("is_broken", False)),
        })
    return cars


def _normalize_statistics(values: dict) -> dict[str, int | float | str]:
    statistics: dict[str, int | float | str] = {
        "money": 0,
        "earned": 0,
        "spent": 0,
        "time": "00:00",
        "treasures": 0,
        "max_speed_kmh": 0.0,
        "longest_drift_m": 0.0,
        "distance_without_crash_m": 0.0,
        "honor": 0.0,
        "respect": 0.0,
    }
    if not isinstance(values, dict):
        return statistics

    for key in _STATISTICS_NUMBER_KEYS:
        statistics[key] = _bounded_int(values.get(key), 0, 0, 2**31 - 1)
    for key in _STATISTICS_RECORD_KEYS:
        statistics[key] = _finite_number(values.get(key))
    statistics["honor"] = _finite_number(
        values.get("honor"), minimum=_HONOR_MIN, maximum=_HONOR_MAX
    )
    statistics["respect"] = _finite_number(
        values.get("respect"), minimum=_HONOR_MIN, maximum=_HONOR_MAX
    )
    game_time = values.get("time")
    statistics["time"] = game_time if isinstance(game_time, str) else "00:00"
    return statistics


def load_game_save(path=None):
    try:
        values = json.loads((path or GAME_SAVE_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    if not isinstance(values, dict):
        return None

    player = values.get("player")
    car = values.get("car")
    if not isinstance(player, dict) or not isinstance(car, dict):
        return None

    house_player = values.get("house_player", {})
    if not isinstance(house_player, dict):
        house_player = {}
    house_x = _finite_number(house_player.get("x"), default=163.0, maximum=750.0)
    house_y = _finite_number(house_player.get("y"), default=158.0, maximum=300.0)
    if "x" not in house_player or "y" not in house_player or (
        abs(house_x - 723) < 40 and abs(house_y - 128) < 40
    ):
        house_x, house_y = 163.0, 158.0
    required_positions = (player.get("x"), player.get("y"), car.get("x"), car.get("y"))
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or _finite_number(value, default=None, minimum=-1e9) is None
        for value in required_positions
    ):
        return None

    treasures = values.get("collected_treasures", [])
    if not isinstance(treasures, list) or any(not isinstance(item, str) for item in treasures):
        treasures = []
    game_time = _finite_number(values.get("game_time"), maximum=1439.999)

    carried_firearms = _normalize_weapon_items(values.get("carried_firearms", []), 2)
    carried_knife = bool(values.get("carried_knife", False))
    home_storage = _normalize_weapon_items(values.get("home_storage", []), 7)
    carrying_out = _normalize_weapon_items(values.get("carrying_out", []), 3)
    raw_car_storage = values.get("car_storage", {})
    car_storage = {}
    if isinstance(raw_car_storage, dict):
        for key, items in list(raw_car_storage.items())[:20]:
            if isinstance(key, str):
                car_storage[key] = _normalize_weapon_items(items, 20)

    weapon = values.get("weapon")
    if weapon == "smg":
        weapon = "pistol"
    if weapon not in ("none", *_WEAPON_MAGAZINE_CAPACITIES, "knife"):
        weapon = "pistol"
    weapon_pickups = values.get("weapon_pickups", [])
    if not isinstance(weapon_pickups, list):
        weapon_pickups = []

    quests = values.get("quests")
    if not isinstance(quests, dict):
        quests = {}
    night_delivery = values.get("night_delivery")
    if not isinstance(night_delivery, dict):
        night_delivery = {}

    return {
        "hero_health": _finite_number(values.get("hero_health"), default=100.0, maximum=100.0),
        "hunger": _finite_number(values.get("hunger"), default=100.0, maximum=100.0),
        "survival_minute_progress": _finite_number(
            values.get("survival_minute_progress"),
            default=game_time % 60,
            maximum=59.999,
        ),
        "ammo": _bounded_int(values.get("ammo"), 7, 0, 50),
        "reserve_ammo": _bounded_int(values.get("reserve_ammo"), 30, 0, 150),
        "ammo_by_weapon": _normalize_weapon_ammo(
            values, "ammo_by_weapon", _WEAPON_MAGAZINE_CAPACITIES
        ),
        "reserve_ammo_by_weapon": _normalize_weapon_ammo(
            values, "reserve_ammo_by_weapon", _WEAPON_RESERVE_CAPACITIES
        ),
        "weapon": weapon,
        "carried_firearms": carried_firearms,
        "carried_knife": carried_knife,
        "home_storage": home_storage,
        "car_storage": car_storage,
        "carrying_out": carrying_out,
        "weapon_pickups": [item for item in weapon_pickups if item == "uzi"],
        "honor": _finite_number(values.get("honor"), minimum=_HONOR_MIN, maximum=_HONOR_MAX),
        "respect": _finite_number(values.get("respect"), minimum=_HONOR_MIN, maximum=_HONOR_MAX),
        "wanted_level": _bounded_int(values.get("wanted_level"), 0, 0, 7),
        "wanted_escape_timer": _finite_number(values.get("wanted_escape_timer"), maximum=100_000.0),
        "wanted_scanner_alert": values.get("wanted_scanner_alert") is True,
        "wanted_fines": _bounded_int(values.get("wanted_fines"), 0, 0, 50_000),
        "traffic_patrol_percent": _bounded_int(
            values.get("traffic_patrol_percent"), TrafficPatrolPolicy.DEFAULT_PERCENT,
            0, TrafficPatrolPolicy.MAX_PERCENT
        ),
        "traffic_day_had_crime": values.get("traffic_day_had_crime") is True,
        "city_news": values.get("city_news") if isinstance(values.get("city_news"), dict) else {},
        "game_state": values.get("game_state")
        if values.get("game_state") in ("CITY", "HOUSE", "GUNSHOP")
        else "CITY",
        "player": {
            "x": _finite_number(player["x"], minimum=-1_000_000_000.0),
            "y": _finite_number(player["y"], minimum=-1_000_000_000.0),
            "angle": _finite_number(player.get("angle"), minimum=-360_000.0, maximum=360_000.0),
        },
        "car": {
            "x": _finite_number(car["x"], minimum=-1_000_000_000.0),
            "y": _finite_number(car["y"], minimum=-1_000_000_000.0),
            "angle": _finite_number(car.get("angle"), minimum=-360_000.0, maximum=360_000.0),
            "speed": _finite_number(car.get("speed"), minimum=-15.0, maximum=15.0),
            "health": _finite_number(car.get("health"), default=200.0, maximum=200.0),
            "is_broken": bool(car.get("is_broken", False)),
            "vehicle_class": car.get("vehicle_class")
            if car.get("vehicle_class") in _VEHICLE_CLASSES
            else "sport",
            "engine_upgrade": _bounded_int(car.get("engine_upgrade"), 0, 0, 5),
            "wheel_upgrade": _bounded_int(car.get("wheel_upgrade"), 0, 0, 5),
        },
        "garage_cars": _normalize_garage_cars(values),
        "house_player": {
            "x": house_x,
            "y": house_y,
            "angle": _finite_number(
                house_player.get("angle"),
                minimum=-360_000.0,
                maximum=360_000.0,
            ),
        },
        "money": _bounded_int(values.get("money"), 100, 0, 2**31 - 1),
        "earned": _bounded_int(values.get("earned"), 0, 0, 2**31 - 1),
        "spent": _bounded_int(values.get("spent"), 0, 0, 2**31 - 1),
        "game_time": game_time,
        "last_mission": values.get("last_mission", "Вільний режим")
        if isinstance(values.get("last_mission", "Вільний режим"), str) else "Вільний режим",
        "mission_title": values.get("mission_title")
        if isinstance(values.get("mission_title"), str) and values.get("mission_title")
        else (
            values.get("last_mission", "Вільний режим")
            if isinstance(values.get("last_mission", "Вільний режим"), str)
            else "Вільний режим"
        ),
        "saved_at": values.get("saved_at", "")
        if isinstance(values.get("saved_at", ""), str) else "",
        "shop_income_day": _bounded_int(values.get("shop_income_day"), 0, 0, 2**31 - 1),
        "collected_treasures": treasures,
        "distance_streak": _finite_number(values.get("distance_streak")),
        "drift_streak": _finite_number(values.get("drift_streak")),
        "quests": quests,
        "night_delivery": {
            "done": bool(night_delivery.get("done", False)),
            "stage": _bounded_int(night_delivery.get("stage", 0), 0, 0, 5),
            "copper_in_house": bool(night_delivery.get("copper_in_house", False)),
        },
    }


def save_game_save(game_state):
    GAME_SAVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = GAME_SAVE_PATH.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(game_state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(GAME_SAVE_PATH)


def get_save_slot_path(slot_index: int) -> Path:
    """Get the path for a specific save slot (0-4)."""
    if not 0 <= slot_index < SAVE_SLOT_COUNT:
        raise ValueError(f"Slot index must be 0-{SAVE_SLOT_COUNT-1}, got {slot_index}")
    return SAVE_SLOTS_DIR / f"save_slot_{slot_index}.json"


def load_save_slot(slot_index: int):
    """Load a specific save slot. Returns None if slot is empty or invalid."""
    try:
        slot_path = get_save_slot_path(slot_index)
        values = json.loads(slot_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    if not isinstance(values, dict):
        return None
    return values


def save_to_slot(slot_index: int, game_state: dict):
    """Save game state to a specific slot."""
    slot_path = get_save_slot_path(slot_index)
    slot_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = slot_path.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(game_state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(slot_path)
    # Keep the selected slot as the continue-game save after restarting.
    save_game_save(game_state)


def get_all_save_slots() -> list:
    """Return list of save slot info (None if empty, dict with metadata if occupied)."""
    slots = []
    for i in range(SAVE_SLOT_COUNT):
        slot_data = load_save_slot(i)
        if slot_data:
            slots.append({
                "index": i,
                "money": slot_data.get("money", 0),
                "game_time": slot_data.get("game_time", 0),
                "game_state": slot_data.get("game_state", "CITY"),
            })
        else:
            slots.append({"index": i, "empty": True})
    return slots


def _normalize_settings(values):
    settings = dict(DEFAULT_SETTINGS)
    settings["keys"] = DEFAULT_KEYS.copy()

    if isinstance(values, dict):
        settings.update(values)
        if "music_volume" not in values and "volume" in values:
            settings["music_volume"] = values["volume"]
        raw_keys = values.get("keys")
        if isinstance(raw_keys, dict):
            merged_keys = DEFAULT_KEYS.copy()
            merged_keys.update(raw_keys)
            settings["keys"] = merged_keys
        else:
            settings["keys"] = DEFAULT_KEYS.copy()

    for key in _VOLUME_KEYS:
        settings[key] = _bounded_int(settings.get(key), DEFAULT_SETTINGS[key], 0, 100)
    settings["lang_idx"] = _bounded_int(settings.get("lang_idx"), DEFAULT_SETTINGS["lang_idx"], 0, _LANGUAGE_COUNT - 1)
    settings["video_width"] = _bounded_int(settings.get("video_width"), DEFAULT_SETTINGS["video_width"], 800, 7680)
    settings["video_height"] = _bounded_int(settings.get("video_height"), DEFAULT_SETTINGS["video_height"], 600, 4320)
    fps_limit = _bounded_int(settings.get("fps_limit"), DEFAULT_SETTINGS["fps_limit"], 0, 240)
    settings["fps_limit"] = fps_limit if fps_limit in _FPS_LIMITS else DEFAULT_SETTINGS["fps_limit"]
    settings["autosave_enabled"] = bool(settings.get("autosave_enabled", DEFAULT_SETTINGS["autosave_enabled"]))
    settings.pop("fullscreen", None)
    settings.pop("volume", None)
    return settings


def load_settings():
    try:
        values = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        values = {}
    return _normalize_settings(values)


def save_settings(settings):
    normalized = _normalize_settings(settings)
    temporary_path = SETTINGS_PATH.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(normalized, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(SETTINGS_PATH)
    settings.clear()
    settings.update(normalized)


def load_statistics():
    try:
        values = json.loads(STATISTICS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        values = {}

    return _normalize_statistics(values)


def save_statistics(statistics):
    normalized = _normalize_statistics(statistics)

    temporary_path = STATISTICS_PATH.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(normalized, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(STATISTICS_PATH)
