"""Storage for the automatic save and four manual game slots."""

from datetime import datetime
import json

import settings_manager

MANUAL_SLOTS = range(1, 5)
AUTOSAVE = "autosave"
BED_SPAWN = (163, 158)


def restore_night_delivery_state(state):
    """A completed mission loads with Copper at home and outside the world."""
    if not isinstance(state, dict):
        state = {}
    restored = dict(state)
    if restored.get("done", False) or restored.get("stage") == 5:
        restored.update(done=True, stage=5, copper_in_house=True)
    return restored


def slot_path(slot):
    if slot == AUTOSAVE:
        return settings_manager.SAVE_SLOTS_DIR / "autosave.json"
    if type(slot) is not int or slot not in MANUAL_SLOTS:
        raise ValueError("Manual slot must be 1–4")
    return settings_manager.get_save_slot_path(slot)


def load_slot(slot):
    return settings_manager.load_game_save(slot_path(slot))


def slot_info(slot):
    path = slot_path(slot)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        return {"slot": slot, "empty": True}
    return {
        "slot": slot,
        "empty": False,
        "money": data.get("money", 0),
        "mission": data.get("mission_title") or data.get("last_mission"),
        "saved_at": data.get("saved_at", ""),
    }


def list_slots():
    return [slot_info(slot) for slot in (AUTOSAVE, *MANUAL_SLOTS)]


def _write_slot(slot, state):
    path = slot_path(slot)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dict(state, saved_at=datetime.now().isoformat(timespec="seconds"))
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def save_manual(slot, state):
    if type(slot) is not int or slot not in MANUAL_SLOTS:
        raise ValueError("Only manual slots can be written")
    _write_slot(slot, state)


def save_autosave(state):
    _write_slot(AUTOSAVE, state)


def delete_manual(slot):
    if type(slot) is not int or slot not in MANUAL_SLOTS:
        raise ValueError("Only manual slots can be deleted")
    slot_path(slot).unlink(missing_ok=True)


def delete_autosave():
    """Remove the autosave slot file if it exists."""
    slot_path(AUTOSAVE).unlink(missing_ok=True)


def load_latest():
    """Continue the most recently written valid save, including legacy saves."""
    paths = [slot_path(slot) for slot in (AUTOSAVE, *MANUAL_SLOTS)]
    paths.append(settings_manager.GAME_SAVE_PATH)
    existing = []
    for path in paths:
        try:
            existing.append((path.stat().st_mtime_ns, path))
        except OSError:
            pass
    for _, path in sorted(existing, key=lambda item: item[0], reverse=True):
        state = settings_manager.load_game_save(path)
        if state is not None:
            return state
    return None
