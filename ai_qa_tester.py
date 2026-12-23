#!/usr/bin/env python3
"""
Autonomous background AI QA tester for ATOF (no monitor window, no audio).

Runs the game in headless SDL dummy mode, reads telemetry from /tmp,
asks an LLM cascade for the next action, performs vision checks on the
pygame frame buffer, detects bugs, and writes BUG_REPORT.md.

Usage:
    python3 ai_qa_tester.py
"""
from __future__ import annotations

import base64
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

# ----------------------------- Paths / config -----------------------------

ROOT = Path(__file__).resolve().parent
ENV_PATH = ROOT / ".env"
BUG_REPORT_PATH = ROOT / "BUG_REPORT.md"
STATE_PATH = Path("/tmp/atof_qa_state.json")
CMD_PATH = Path("/tmp/atof_qa_cmd.json")
FRAME_PATH = Path("/tmp/atof_qa_frame.jpg")
FRAME_META_PATH = Path("/tmp/atof_qa_frame.meta.json")
TRACEBACK_LOG_PATH = Path("/tmp/atof_qa_traceback.log")
FATAL_TRACEBACK_PATH = Path("/tmp/atof_qa_fatal_traceback.txt")

DECISION_INTERVAL_SEC = 1.6  # ~37 RPM
FORCED_E_INTERVAL_SEC = 1.5  # mission-start dialogue skip cadence
HOUSE_EXIT_XY = (291.0, 18.0)  # ch_home/him.png exit tile, house_scale=3
MIDI_START_E_DIST = 80.0
VISION_INTERVAL_SEC = 15.0
DECISION_TIMEOUT_SEC = 8.0
VISION_TIMEOUT_SEC = 6.0
MODEL_FAIL_COOLDOWN_SEC = 15.0
VISION_RESERVE_MAX_PER_MIN = 3
STATE_STALE_SEC = 8.0
SOFTLOCK_MOVE_SEC = 3.0
SOFTLOCK_MIN_DIST_PX = 5.0
MIDI_JITTER_STEP_PX = 25.0
MIDI_JITTER_DIR_CHANGES_PER_2S = 6
MAX_RUNTIME_SEC = 20 * 60  # safety cap

# Requested host names are kept as configs; LLMClient resolves them to the
# real OpenAI-compatible API paths (stdlib urllib only).
NVIDIA_BASE_URL = "https://nvidia.com"
GOOGLE_BASE_URL = "https://googleapis.com"

_ENDPOINT_ALIASES = {
    "https://nvidia.com": "https://integrate.api.nvidia.com/v1",
    "https://googleapis.com": "https://generativelanguage.googleapis.com/v1beta/openai",
}

DECISION_MODELS = [
    {"name": "nvidia/nemotron-3.5-super-vl-120b-a12b", "provider": "nvidia", "base_url": NVIDIA_BASE_URL, "env_key": "NVIDIA_API_KEY", "rpm": 40},
    {"name": "minimaxai/minimax-m2.7", "provider": "nvidia", "base_url": NVIDIA_BASE_URL, "env_key": "NVIDIA_API_KEY", "rpm": 40},
    {"name": "gemma-4-31b-it", "provider": "google", "base_url": GOOGLE_BASE_URL, "env_key": "GEMINI_API_KEY", "rpm": 30},
    # gemma-4-31b-it is often 503 (high demand), keep a last-resort reserve.
    {"name": "gemini-3.8-flash", "provider": "google", "base_url": GOOGLE_BASE_URL, "env_key": "GEMINI_API_KEY", "rpm": 30},
]
# Vision models (VL) - every 15s; reserve no more than 3 times/min combined.
VISION_MODELS = [
    {"name": "nvidia/nemotron-3.5-super-vl-120b-a12b", "provider": "nvidia", "base_url": NVIDIA_BASE_URL, "env_key": "NVIDIA_API_KEY", "rpm": 40},
    {"name": "gemini-4-hydrogen", "provider": "google", "base_url": GOOGLE_BASE_URL, "env_key": "GEMINI_API_KEY", "rpm": 30, "reserve_only": True},
    {"name": "gemini-3.8-flash", "provider": "google", "base_url": GOOGLE_BASE_URL, "env_key": "GEMINI_API_KEY", "rpm": 30, "reserve_only": True},
]

START_TIME = time.time()


# ----------------------------- Utilities ----------------------------------

def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def load_dotenv(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def read_json(path: Path) -> Optional[dict[str, Any]]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def append_bug(report_lines: list[dict[str, Any]], title: str, severity: str, details: str,
               state: Optional[dict[str, Any]] = None, repro: Optional[list[str]] = None) -> dict[str, Any]:
    entry = {
        "time": utc_now(),
        "title": title,
        "severity": severity,
        "details": details,
        "state": {
            "game_state": (state or {}).get("game_state"),
            "atom": (state or {}).get("atom"),
            "midi": (state or {}).get("midi"),
            "distance_to_midi": (state or {}).get("distance_to_midi"),
            "stage": (state or {}).get("night_delivery_stage_name"),
            "gps_target": (state or {}).get("gps_target"),
            "in_car": (state or {}).get("in_car"),
            "alive_enemies": (state or {}).get("alive_enemies"),
        } if state else None,
        "repro": repro or [],
    }
    report_lines.append(entry)
    return entry


def render_bug_report(entries: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    out: list[str] = []
    out.append("# ATOF AI QA Bug Report")
    out.append("")
    out.append(f"- Generated: {utc_now()}")
    out.append("- Tester: autonomous headless AI QA (`ai_qa_tester.py`)")
    out.append("- Game launch: `ATOF_AI_QA=1 SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy`")
    out.append(f"- Scenario: {meta.get('scenario', '')}")
    out.append(f"- Runtime: {meta.get('runtime_sec', 0):.1f}s")
    out.append(f"- Final stage: {meta.get('final_stage', 'unknown')}")
    out.append(f"- Result: {meta.get('result', 'unknown')}")
    out.append("")
    out.append("## Findings")
    out.append("")
    if not entries:
        out.append("No automated bugs were detected during this run.")
        out.append("")
        return "\n".join(out) + "\n"

    for i, e in enumerate(entries, 1):
        out.append(f"### {i}. [{e.get('severity','medium').upper()}] {e.get('title','Bug')}")
        out.append("")
        out.append(f"- Time: {e.get('time')}")
        out.append(f"- Details: {e.get('details')}")
        st = e.get("state") or {}
        out.append(f"- Game state: `{st.get('game_state')}` | Stage: `{st.get('stage')}` | In car: `{st.get('in_car')}`")
        out.append(f"- Atom: `{st.get('atom')}` | Midi: `{st.get('midi')}` | Distance to Midi: `{st.get('distance_to_midi')}`")
        out.append(f"- GPS target: `{st.get('gps_target')}` | Alive enemies: `{st.get('alive_enemies')}`")
        repro = e.get("repro") or []
        if repro:
            out.append("- Repro steps:")
            for idx, s in enumerate(repro, 1):
                out.append(f"  {idx}. {s}")
        out.append("")
    return "\n".join(out) + "\n"


# ----------------------------- LLM client ---------------------------------

class LLMClient:
    """Minimal OpenAI-compatible client built on stdlib urllib.request."""

    def __init__(self, env: dict[str, str]):
        self.env = env
        self._urllib_available = True

    def chat(self, model_cfg: dict[str, Any], messages: list[dict[str, Any]],
             max_tokens: int = 300, temperature: float = 0.2,
             timeout: float = 15.0) -> str:
        api_key = self.env.get(model_cfg["env_key"], "")
        if not api_key:
            raise RuntimeError(f"Missing API key: {model_cfg['env_key']}")
        base = model_cfg["base_url"].rstrip("/")
        base = _ENDPOINT_ALIASES.get(base, base)
        url = base + "/chat/completions"
        payload = {
            "model": model_cfg["name"],
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        # HTTPError (including 429/503) propagates to the cascade fallback.
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        obj = json.loads(raw)
        choice = (obj.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        content = message.get("content")
        # Nemotron reasoning models may return the payload in
        # reasoning_content while content is null.
        if not content:
            content = message.get("reasoning_content") or ""
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = []
            for p in content:
                if isinstance(p, dict):
                    parts.append(str(p.get("text", "")))
                else:
                    parts.append(str(p))
            return "".join(parts).strip()
        return str(content or "").strip()


# ----------------------------- QA logic -----------------------------------

@dataclass
class QARuntime:
    env: dict[str, str]
    llm: LLMClient
    bugs: list[dict[str, Any]] = field(default_factory=list)
    seen_bug_keys: set[str] = field(default_factory=set)
    decision_history: list[dict[str, Any]] = field(default_factory=list)
    last_state: Optional[dict[str, Any]] = None
    last_state_at: float = 0.0
    last_atom: Optional[tuple[float, float]] = None
    last_atom_move_at: float = 0.0
    last_move_cmd_at: float = 0.0
    midi_positions: list[tuple[float, float, float]] = field(default_factory=list)
    midi_vector_changes: list[float] = field(default_factory=list)
    last_vision_at: float = 0.0
    last_forced_cmd_at: float = 0.0
    vision_reserve_uses: list[float] = field(default_factory=list)
    model_fail_at: dict[str, float] = field(default_factory=dict)
    scenario_phase: str = "spawn_walk"
    stuck_reported_at: float = 0.0
    gps_missing_reported_at: float = 0.0
    midi_jitter_reported_at: float = 0.0

    def log_bug(self, title: str, severity: str, details: str,
                state: Optional[dict[str, Any]] = None, repro: Optional[list[str]] = None,
                key: Optional[str] = None) -> None:
        k = key or f"{title}|{details[:120]}"
        if k in self.seen_bug_keys:
            return
        self.seen_bug_keys.add(k)
        append_bug(self.bugs, title, severity, details, state=state, repro=repro)
        print(f"[BUG] {severity.upper()} {title}: {details}")
        meta = {
            "scenario": "spawn -> exit house -> C/E -> check Midi -> GPS to gun shop -> eliminate enemies -> return to Atom house door -> enter and pick up UZI -> exit",
            "runtime_sec": time.time() - START_TIME,
            "final_stage": ((state or self.last_state or {}).get("night_delivery_stage_name")),
            "result": "in_progress",
        }
        BUG_REPORT_PATH.write_text(render_bug_report(self.bugs, meta), encoding="utf-8")


def make_repro(phase: str, extra: Optional[list[str]] = None) -> list[str]:
    base = [
        "Запустити гру в режимі ATOF_AI_QA=1 (headless, без вікна).",
        f"Довести сценарій до фази: {phase}.",
    ]
    if extra:
        base.extend(extra)
    base.append("Спостерігати стан у /tmp/atof_qa_state.json та кадр /tmp/atof_qa_frame.jpg.")
    return base


def detect_bugs(rt: QARuntime, state: dict[str, Any]) -> None:
    now = time.time()

    # Tracebacks / exceptions from engine
    excs = state.get("exceptions") or []
    if isinstance(excs, list):
        for tb in excs[-5:]:
            if isinstance(tb, str) and ("Traceback" in tb or "Exception" in tb or "Error" in tb):
                line = tb.strip().splitlines()[-1] if tb.strip() else "Python exception"
                rt.log_bug(
                    "Python traceback in engine", "high", line[:500], state=state,
                    repro=make_repro(rt.scenario_phase, ["Відтворити дії, після яких у /tmp/atof_qa_traceback.log з'являється traceback."]),
                    key=f"traceback:{line[:120]}",
                )

    if FATAL_TRACEBACK_PATH.exists():
        try:
            tb = FATAL_TRACEBACK_PATH.read_text(encoding="utf-8", errors="replace")
            if tb.strip():
                line = tb.strip().splitlines()[-1]
                rt.log_bug("Fatal Python traceback on game startup/runtime", "critical", line[:500], state=state,
                           repro=make_repro(rt.scenario_phase, ["Запустити ai_qa_tester.py і дочекатися аварії процесу гри."]),
                           key=f"fatal:{line[:120]}")
        except Exception:
            pass

    # GPS / HUD broken
    gps = state.get("gps_target")
    stage = state.get("night_delivery_stage_name")
    hud = state.get("hud_text") or []
    gps_bad = False
    if stage in ("DRIVE", "CHASE", "PICKUP_UZI") and (
        gps is None or gps == {"x": 0.0, "y": 0.0} or gps == {"x": 0, "y": 0}
    ):
        gps_bad = True
    if gps_bad and (now - rt.gps_missing_reported_at > 20):
        rt.gps_missing_reported_at = now
        rt.log_bug(
            "Broken GPS/HUD target", "medium",
            f"GPS target is empty or (0,0) during stage {stage}: gps={gps}, hud={hud[:3]}",
            state=state,
            repro=make_repro(rt.scenario_phase, [f"Довести місію до стадії {stage}.", "Перевірити GPS-ціль у телеметрії/HUD."]),
            key=f"gps:{stage}",
        )

    # Midi jitter / direction changes
    midi = state.get("midi")
    atom = state.get("atom")
    if isinstance(midi, dict) and isinstance(atom, dict):
        mp = (float(midi.get("x", 0)), float(midi.get("y", 0)))
        rt.midi_positions.append((now, mp[0], mp[1]))
        rt.midi_positions = [(t, x, y) for (t, x, y) in rt.midi_positions if now - t <= 10.0]
        if len(rt.midi_positions) >= 2:
            _, x1, y1 = rt.midi_positions[-2]
            _, x2, y2 = rt.midi_positions[-1]
            step = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
            recent = [(t, x, y) for (t, x, y) in rt.midi_positions if now - t <= 2.0]
            dir_changes = 0
            prev_vec = None
            for i in range(1, len(recent)):
                dx = recent[i][1] - recent[i - 1][1]
                dy = recent[i][2] - recent[i - 1][2]
                mag = (dx * dx + dy * dy) ** 0.5
                if mag < 0.5:
                    continue
                v = (dx / mag, dy / mag)
                if prev_vec is not None:
                    dot = max(-1.0, min(1.0, prev_vec[0] * v[0] + prev_vec[1] * v[1]))
                    if dot < 0.7:
                        dir_changes += 1
                prev_vec = v
            copper_step = float(state.get("copper_step_px") or 0.0)
            atom_still = True
            if rt.last_atom is not None:
                ax, ay = float(atom.get("x", 0)), float(atom.get("y", 0))
                atom_still = ((ax - rt.last_atom[0]) ** 2 + (ay - rt.last_atom[1]) ** 2) ** 0.5 < 8.0
            # The QA bridge teleports the avatar, so Copper's follow AI makes
            # large catch-up steps. Only flag jitter when we are not driving.
            qa_driving = (now - rt.last_move_cmd_at < 2.0
                          or state.get("pending_command") == "move_toward")
            if (not qa_driving) and (
                copper_step > MIDI_JITTER_STEP_PX
                or (dir_changes > MIDI_JITTER_DIR_CHANGES_PER_2S and atom_still)
            ) and (now - rt.midi_jitter_reported_at > 15):
                rt.midi_jitter_reported_at = now
                rt.log_bug(
                    "Midi jitter / erratic movement", "high",
                    f"Midi movement anomaly: copper_step_px={copper_step:.2f}, direction_changes_2s={dir_changes}, atom_still={atom_still}, stage={stage}",
                    state=state,
                    repro=make_repro(rt.scenario_phase, ["Знайти Мідь біля дому/у місії.", "Стояти на місці 2-3 секунди та спостерігати за рухом Міді."]),
                    key=f"midi_jitter:{stage}:{int(now // 15)}",
                )

    # Softlock / stuck (only while controlling the city avatar)
    if isinstance(atom, dict) and state.get("game_state") == "CITY":
        ax, ay = float(atom.get("x", 0)), float(atom.get("y", 0))
        if rt.last_atom is None:
            rt.last_atom = (ax, ay)
            rt.last_atom_move_at = now
        else:
            moved = ((ax - rt.last_atom[0]) ** 2 + (ay - rt.last_atom[1]) ** 2) ** 0.5
            if moved >= SOFTLOCK_MIN_DIST_PX:
                rt.last_atom = (ax, ay)
                rt.last_atom_move_at = now
            elif (
                now - rt.last_move_cmd_at <= SOFTLOCK_MOVE_SEC + 1.0
                and now - rt.last_atom_move_at > SOFTLOCK_MOVE_SEC
                and now - rt.stuck_reported_at > 15
            ):
                rt.stuck_reported_at = now
                rt.log_bug(
                    "Possible softlock (player stuck)", "high",
                    f"Move command active but player moved < {SOFTLOCK_MIN_DIST_PX}px for > {SOFTLOCK_MOVE_SEC}s. pos=({ax:.1f},{ay:.1f}), stage={stage}",
                    state=state,
                    repro=make_repro(rt.scenario_phase, ["Дати команду руху до цілі.", "Перевірити, чи координати Атома змінюються."]),
                    key=f"softlock:{stage}:{int(ax / 50)}:{int(ay / 50)}:{int(now // 15)}",
                )


def _dist(a: Optional[dict[str, Any]], b: Optional[dict[str, Any]]) -> Optional[float]:
    if not isinstance(a, dict) or not isinstance(b, dict):
        return None
    try:
        return ((float(a["x"]) - float(b["x"])) ** 2 + (float(a["y"]) - float(b["y"])) ** 2) ** 0.5
    except Exception:
        return None


def heuristic_command(state: dict[str, Any], phase: str) -> tuple[dict[str, Any], str]:
    """Fallback policy when LLM is unavailable."""
    stage = state.get("night_delivery_stage_name")
    atom = state.get("atom")
    midi = state.get("midi")
    gps = state.get("gps_target")
    in_car = bool(state.get("in_car"))
    game_state = state.get("game_state")

    if game_state == "HOUSE":
        d = _dist(atom, {"x": HOUSE_EXIT_XY[0], "y": HOUSE_EXIT_XY[1]})
        if d is not None and d > 10:
            return {"action": "move_toward", "x": HOUSE_EXIT_XY[0], "y": HOUSE_EXIT_XY[1]}, "exit_house_move"
        return {"action": "press_e", "also_space": True}, "exit_house_press_e"

    if stage == "NOT_STARTED":
        d = _dist(atom, midi)
        if d is not None and d > 70 and isinstance(midi, dict):
            return {"action": "move_toward", "x": midi["x"], "y": midi["y"]}, "go_to_midi"
        return {"action": "press_e", "also_space": True}, "press_e_to_start_mission"

    if stage == "PICKUP_UZI":
        if isinstance(gps, dict):
            d = _dist(atom, gps)
            if d is not None and d > 55:
                return {"action": "move_toward", "x": gps["x"], "y": gps["y"]}, "go_to_gunshop_or_uzi"
        return {"action": "press_e"}, "interact_pickup_uzi"

    if stage == "DRIVE":
        if isinstance(gps, dict):
            d = _dist(atom, gps)
            if d is not None and d > 70:
                return {"action": "move_toward", "x": gps["x"], "y": gps["y"]}, "go_to_gunshop"
        return {"action": "press_e"}, "drive_stage_interact"

    if stage == "AMBUSH":
        if isinstance(gps, dict):
            d = _dist(atom, gps)
            if d is not None and d > 120:
                return {"action": "move_toward", "x": gps["x"], "y": gps["y"]}, "approach_ambush"
        if isinstance(gps, dict):
            return {"action": "shoot_at", "x": gps["x"], "y": gps["y"]}, "shoot_bandits"
        if isinstance(atom, dict):
            return {"action": "shoot_at", "x": atom["x"] + 100, "y": atom["y"]}, "shoot_bandits_forward"
        return {"action": "press_e"}, "ambush_fallback"

    if stage == "CHASE":
        if isinstance(gps, dict):
            d = _dist(atom, gps)
            if d is not None and d > 60:
                return {"action": "move_toward", "x": gps["x"], "y": gps["y"]}, "return_home_for_uzi"
        return {"action": "press_e"}, "interact_home_uzi"

    if stage == "DONE":
        return {"action": "quit"}, "mission_done_quit"

    if isinstance(atom, dict):
        return {"action": "move_toward", "x": float(atom["x"]) + 120, "y": float(atom["y"]) + 40}, "explore_spawn"
    return {"action": "stop"}, "noop"


def forced_command(rt: QARuntime, state: dict[str, Any], now: float) -> Optional[tuple[dict[str, Any], str]]:
    """Actions that must never be replaced by the LLM cascade.

    - Leave the starting house so the bot can physically reach Copper.
    - In CITY/NOT_STARTED, walk to Midi. This also moves the player out of the
      house-door zone: in CITY pressing E within 80px of (7738, 2330) re-enters
      the house, so the LLM must not be allowed to press E here.
    - Once distance_to_midi < 80, send E + Space every 1.5s (skipping the intro
      dialogue) until the mission leaves NOT_STARTED and Copper follows us out.
    """
    game_state = state.get("game_state")
    stage = state.get("night_delivery_stage_name")
    atom = state.get("atom")

    if game_state == "HOUSE":
        d = _dist(atom, {"x": HOUSE_EXIT_XY[0], "y": HOUSE_EXIT_XY[1]})
        if d is not None and d > 10.0:
            return ({"action": "move_toward", "x": HOUSE_EXIT_XY[0], "y": HOUSE_EXIT_XY[1]},
                    "exit_house_move")
        # E + Space at the exit tile switches to CITY.
        return {"action": "press_e", "also_space": True}, "exit_house_press_e"

    if game_state == "CITY" and stage == "NOT_STARTED":
        midi = state.get("midi")
        dist_midi = state.get("distance_to_midi")
        # Near Midi: mandatory E/Space cadence until the stage changes.
        if isinstance(dist_midi, (int, float)) and dist_midi < MIDI_START_E_DIST:
            return {"action": "press_e", "also_space": True}, "force_mission_start_e"
        # Otherwise approach Midi (never press E while still at the door).
        if isinstance(midi, dict):
            return ({"action": "move_toward", "x": float(midi["x"]), "y": float(midi["y"])},
                    "approach_midi")

    return None


def parse_command(text: str) -> Optional[dict[str, Any]]:
    text = (text or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict) and "action" in obj:
            return obj
    except Exception:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            obj = json.loads(text[start:end + 1])
            if isinstance(obj, dict) and "action" in obj:
                return obj
        except Exception:
            return None
    return None


def build_decision_prompt(state: dict[str, Any], phase: str, recent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    schema = (
        'Return ONLY JSON: {"action":"move_toward","x":number,"y":number} '
        'or {"action":"press_e"} or {"action":"shoot_at","x":number,"y":number} '
        'or {"action":"enter_car"} or {"action":"exit_car"} or {"action":"stop"} or {"action":"quit"}.'
    )
    scenario = (
        "Scenario: walk around spawn; go to marker C (Midi) and press E; check Midi behavior; "
        "go/drive by GPS to gun shop; eliminate enemies; return to Atom's house door; enter and pick up UZI; then quit."
    )
    user = {
        "phase": phase,
        "state": state,
        "recent_actions": recent[-6:],
        "instructions": scenario,
        "notes": [
            "Use gps_target when available.",
            "If near Midi and mission not started, press_e.",
            "If in AMBUSH and enemies alive, shoot_at gps_target or enemy area.",
            "If DONE, quit.",
            "Prefer small safe steps.",
        ],
        "output_schema": schema,
    }
    return [
        {"role": "system", "content": "You are an autonomous QA game tester for ATOF. Output only a single JSON action object."},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]


def call_with_cascade(rt: QARuntime, messages: list[dict[str, Any]], *,
                      vision: bool = False, image_path: Optional[Path] = None) -> tuple[Optional[str], Optional[str]]:
    models = VISION_MODELS if vision else DECISION_MODELS
    now = time.time()
    for cfg in models:
        # A model that just failed (503/410/timeout) is skipped briefly so the
        # cascade does not burn 15s per decision on a known-broken endpoint.
        fail_at = rt.model_fail_at.get(cfg["name"], 0.0)
        if fail_at and now - fail_at < MODEL_FAIL_COOLDOWN_SEC:
            continue
        if cfg.get("reserve_only") and vision:
            rt.vision_reserve_uses = [t for t in rt.vision_reserve_uses if now - t < 60]
            if len(rt.vision_reserve_uses) >= VISION_RESERVE_MAX_PER_MIN:
                continue
        msg_payload = messages
        if vision and image_path and image_path.exists():
            b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
            text = ""
            for m in messages:
                if m.get("role") == "user":
                    text = str(m.get("content", ""))
            msg_payload = [
                {"role": "system", "content": "You are a QA vision checker for a game screenshot. Return concise JSON."},
                {"role": "user", "content": [
                    {"type": "text", "text": text},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ]},
            ]
        try:
            # Nemotron is a reasoning model: reasoning_content consumes most
            # of the budget, so leave room for the final JSON payload.
            out = rt.llm.chat(cfg, msg_payload, max_tokens=4096, temperature=0.1,
                              timeout=VISION_TIMEOUT_SEC if vision else DECISION_TIMEOUT_SEC)
            print(f"[LLM] response from {cfg['name']}: {out[:220]!r}")
            rt.model_fail_at.pop(cfg["name"], None)
            if cfg.get("reserve_only") and vision:
                rt.vision_reserve_uses.append(time.time())
            return out, cfg["name"]
        except Exception as e:
            rt.model_fail_at[cfg["name"]] = time.time()
            print(f"[LLM] fallback from {cfg['name']}: {str(e)[:160]}")
            continue
    return None, None


# ----------------------------- Vision --------------------------------------

def run_vision_check(rt: QARuntime, state: dict[str, Any],
                     bugs_out: Optional[list[tuple[str, str, str]]] = None) -> None:
    """Check the current frame for visual bugs.

    When ``bugs_out`` is given, findings are appended there instead of being
    logged directly, so this can run safely on a background thread.
    """
    if not FRAME_PATH.exists():
        return
    try:
        age = time.time() - FRAME_PATH.stat().st_mtime
        if age > 30:
            return
    except Exception:
        return

    prompt = {
        "task": "Find visual bugs in this ATOF game frame.",
        "look_for": [
            "broken HUD/text rendering (overlapping, garbled, missing characters, wrong encoding, clipped text)",
            "missing or obviously broken GPS/minimap/objective markers",
            "black screen or frozen render artifacts",
            "UI elements drawn outside intended areas",
        ],
        "game_state": {
            "stage": state.get("night_delivery_stage_name"),
            "hud_text": state.get("hud_text"),
            "gps_target": state.get("gps_target"),
            "in_car": state.get("in_car"),
        },
        "output": 'Return ONLY JSON: {"bugs":[{"title":"...","severity":"low|medium|high","details":"..."}], "ok":true/false}'
    }
    messages = [
        {"role": "system", "content": "You are a strict visual QA checker for game screenshots. Output only JSON."},
        {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
    ]
    out, model = call_with_cascade(rt, messages, vision=True, image_path=FRAME_PATH)
    if not out:
        return
    print(f"[VISION] model={model} out={out[:180]}")
    obj = parse_command(out)
    if obj is None:
        try:
            obj = json.loads(out)
        except Exception:
            start, end = out.find("{"), out.rfind("}")
            if start != -1 and end > start:
                try:
                    obj = json.loads(out[start:end + 1])
                except Exception:
                    obj = None
    if not isinstance(obj, dict):
        return
    bugs = obj.get("bugs")
    if isinstance(bugs, list):
        for b in bugs[:5]:
            if not isinstance(b, dict):
                continue
            title = str(b.get("title") or "Visual artifact").strip()
            details = str(b.get("details") or "").strip()
            sev = str(b.get("severity") or "medium").lower()
            if sev not in ("low", "medium", "high", "critical"):
                sev = "medium"
            if title and details:
                if bugs_out is not None:
                    bugs_out.append((f"Vision: {title}", sev, details))
                else:
                    rt.log_bug(
                        f"Vision: {title}", sev, details, state=state,
                        repro=make_repro(rt.scenario_phase, ["Відкрити той самий стан місії/екрана.", "Порівняти з кадром /tmp/atof_qa_frame.jpg."]),
                        key=f"vision:{title[:80]}:{state.get('night_delivery_stage_name')}",
                    )


# ----------------------------- Game process -------------------------------

def launch_game(env: dict[str, str]) -> subprocess.Popen:
    for p in (STATE_PATH, CMD_PATH, FRAME_PATH, FRAME_META_PATH, TRACEBACK_LOG_PATH, FATAL_TRACEBACK_PATH):
        try:
            if p.exists():
                p.unlink()
        except Exception:
            pass

    child_env = os.environ.copy()
    child_env.update({
        "ATOF_AI_QA": "1",
        "SDL_VIDEODRIVER": "dummy",
        "SDL_AUDIODRIVER": "dummy",
        "AUDIODEV": "null",
        "SDL_VIDEO_WINDOW_POS": "0,0",
    })
    cmd = [sys.executable, "main.py"]
    print(f"[QA] Launching game: {' '.join(cmd)} (cwd={ROOT})")
    return subprocess.Popen(
        cmd, cwd=str(ROOT), env=child_env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, bufsize=1,
    )


def stop_game(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        write_json_atomic(CMD_PATH, {"action": "quit"})
    except Exception:
        pass
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


# ----------------------------- Main --------------------------------------

def choose_phase(state: dict[str, Any]) -> str:
    stage = state.get("night_delivery_stage_name")
    if state.get("game_state") == "HOUSE" and stage == "NOT_STARTED":
        return "exit_house_to_city"
    if stage == "NOT_STARTED":
        return "go_to_copper_and_press_e"
    if stage == "PICKUP_UZI":
        return "pickup_uzi"
    if stage == "DRIVE":
        return "drive_to_gunshop"
    if stage == "AMBUSH":
        return "eliminate_bandits"
    if stage == "CHASE":
        return "return_home_pickup_uzi"
    if stage == "DONE":
        return "done"
    return "spawn_walk"


def main() -> int:
    global START_TIME
    START_TIME = time.time()

    # Make `timeout 20s python3 ai_qa_tester.py` finish gracefully.
    def _on_sigterm(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, _on_sigterm)

    env = load_dotenv(ENV_PATH)
    for k in ("NVIDIA_API_KEY", "GEMINI_API_KEY"):
        if os.environ.get(k) and not env.get(k):
            env[k] = os.environ[k]

    rt = QARuntime(env=env, llm=LLMClient(env))
    if not rt.llm._urllib_available:
        print("[QA] WARNING: urllib.request not available; using heuristic-only policy.")
    if not env.get("NVIDIA_API_KEY"):
        print("[QA] WARNING: NVIDIA_API_KEY missing in .env")
    if not env.get("GEMINI_API_KEY"):
        print("[QA] WARNING: GEMINI_API_KEY missing in .env")

    proc = launch_game(env)
    # Seed the timers at startup (not 0.0): otherwise the very first loop
    # iteration fires a 15s-per-model vision cascade and an LLM decision that
    # block the high-priority mission-start E/Space cadence.
    last_decision_at = START_TIME
    last_vision_at = START_TIME
    last_stderr = ""

    # Vision calls use long network timeouts. Run them on a daemon thread so a
    # slow/failing model can never stall the 1.5s E/Space command cadence.
    vision_queue: queue.Queue[list[tuple[str, str, str]]] = queue.Queue()
    vision_running = threading.Event()

    def _vision_worker(state_snapshot: dict[str, Any]) -> None:
        found: list[tuple[str, str, str]] = []
        try:
            run_vision_check(rt, state_snapshot, bugs_out=found)
        except Exception as e:
            print(f"[VISION] error: {e}")
        finally:
            vision_queue.put(found)
            vision_running.clear()

    try:
        while True:
            now = time.time()

            # Collect findings from completed background vision checks.
            while not vision_queue.empty():
                for title, sev, details in vision_queue.get_nowait():
                    rt.log_bug(
                        title, sev, details, state=rt.last_state,
                        repro=make_repro(rt.scenario_phase, [
                            "Відкрити той самий стан місії/екрана.",
                            "Порівняти з кадром /tmp/atof_qa_frame.jpg.",
                        ]),
                        key=f"vision:{title[:80]}:{(rt.last_state or {}).get('night_delivery_stage_name')}",
                    )
            if now - START_TIME > MAX_RUNTIME_SEC:
                rt.log_bug("QA timeout", "medium", f"Scenario did not finish within {MAX_RUNTIME_SEC}s", state=rt.last_state,
                           repro=make_repro(rt.scenario_phase, ["Дочекатися таймауту QA-сценарію."]), key="timeout")
                break

            if proc.poll() is not None:
                try:
                    out = proc.stdout.read() if proc.stdout else ""
                    err = proc.stderr.read() if proc.stderr else ""
                except Exception:
                    out, err = "", ""
                if err.strip():
                    last_stderr = (last_stderr + "\n" + err)[-8000:]
                    for line in err.splitlines()[-30:]:
                        if "Traceback" in line or "Error" in line or "Exception" in line:
                            rt.log_bug("Game process stderr error", "high", line[:500], state=rt.last_state,
                                       repro=make_repro(rt.scenario_phase, ["Запустити гру в headless QA режимі.", "Перевірити stderr процесу."]),
                                       key=f"stderr:{line[:120]}")
                if FATAL_TRACEBACK_PATH.exists():
                    tb = FATAL_TRACEBACK_PATH.read_text(encoding="utf-8", errors="replace")
                    if tb.strip():
                        line = tb.strip().splitlines()[-1]
                        rt.log_bug("Game crashed with traceback", "critical", line[:500], state=rt.last_state,
                                   repro=make_repro(rt.scenario_phase, ["Запустити гру та дочекатися падіння."]),
                                   key=f"crash:{line[:120]}")
                print(f"[QA] Game process exited with code {proc.returncode}")
                break

            state = read_json(STATE_PATH)
            if isinstance(state, dict):
                rt.last_state = state
                rt.last_state_at = now
                rt.scenario_phase = choose_phase(state)
                detect_bugs(rt, state)

            if rt.last_state_at and (now - rt.last_state_at > STATE_STALE_SEC):
                rt.log_bug("Telemetry stale / game frozen", "high",
                           f"No telemetry update for {now - rt.last_state_at:.1f}s (possible freeze).",
                           state=rt.last_state,
                           repro=make_repro(rt.scenario_phase, ["Запустити QA режим.", "Дочекатися відсутності оновлень /tmp/atof_qa_state.json."]),
                           key=f"stale:{int(now // 20)}")

            # Forced mission-start bridge: E/Space every 1.5s, never gated by LLM.
            forced = forced_command(rt, rt.last_state, now) if isinstance(rt.last_state, dict) else None
            if forced is not None:
                forced_cmd, forced_reason = forced
                last_decision_at = now  # do not spend an LLM request here
                if now - rt.last_forced_cmd_at >= FORCED_E_INTERVAL_SEC:
                    rt.last_forced_cmd_at = now
                    safe = {"action": forced_cmd["action"]}
                    if forced_cmd["action"] in ("move_toward", "shoot_at"):
                        safe["x"] = float(forced_cmd["x"])
                        safe["y"] = float(forced_cmd["y"])
                    if forced_cmd.get("also_space"):
                        safe["also_space"] = True
                    write_json_atomic(CMD_PATH, safe)
                    if safe["action"] == "move_toward":
                        rt.last_move_cmd_at = now
                    rt.decision_history.append({
                        "t": utc_now(), "phase": rt.scenario_phase,
                        "model": f"forced:{forced_reason}", "cmd": safe,
                        "stage": rt.last_state.get("night_delivery_stage_name"),
                        "atom": rt.last_state.get("atom"),
                    })
                    del rt.decision_history[:-100]
                    print(f"[QA] FORCED reason={forced_reason} stage={rt.last_state.get('night_delivery_stage_name')} cmd={safe}")

            # Normal LLM decision loop (1.6s, ~37 RPM).
            elif now - last_decision_at >= DECISION_INTERVAL_SEC and isinstance(rt.last_state, dict):
                last_decision_at = now
                state = rt.last_state
                cmd = None
                model_used = None

                if rt.llm._urllib_available and (env.get("NVIDIA_API_KEY") or env.get("GEMINI_API_KEY")):
                    messages = build_decision_prompt(state, rt.scenario_phase, rt.decision_history)
                    out, model_used = call_with_cascade(rt, messages, vision=False)
                    if out:
                        cmd = parse_command(out)
                        if cmd is None:
                            print(f"[LLM] unparsable decision: {out[:160]}")

                if cmd is None:
                    cmd, reason = heuristic_command(state, rt.scenario_phase)
                    model_used = model_used or f"heuristic:{reason}"

                action = str(cmd.get("action", "stop"))
                safe = {"action": action}
                if action in ("move_toward", "shoot_at"):
                    if "x" in cmd and "y" in cmd:
                        safe["x"] = float(cmd["x"])
                        safe["y"] = float(cmd["y"])
                    else:
                        safe = {"action": "stop"}
                if action == "press_e" and cmd.get("also_space"):
                    safe["also_space"] = True
                if action not in ("move_toward", "press_e", "press_space", "shoot_at",
                                  "enter_car", "exit_car", "stop", "quit"):
                    safe = {"action": "stop"}

                write_json_atomic(CMD_PATH, safe)
                if safe["action"] == "move_toward":
                    rt.last_move_cmd_at = now
                rt.decision_history.append({
                    "t": utc_now(), "phase": rt.scenario_phase, "model": model_used, "cmd": safe,
                    "stage": state.get("night_delivery_stage_name"), "atom": state.get("atom"),
                })
                del rt.decision_history[:-100]
                print(f"[QA] phase={rt.scenario_phase} stage={state.get('night_delivery_stage_name')} cmd={safe} model={model_used}")

                if safe["action"] == "quit" and state.get("night_delivery_stage_name") == "DONE":
                    time.sleep(2)
                    break

            # Vision runs in the background: it must never delay the mandatory
            # 1.5s E/Space cadence or the post-mission movement/GPS decisions.
            if (not vision_running.is_set() and now - last_vision_at >= VISION_INTERVAL_SEC
                    and isinstance(rt.last_state, dict)):
                last_vision_at = now
                vision_running.set()
                threading.Thread(
                    target=_vision_worker, args=(dict(rt.last_state),), daemon=True
                ).start()

            time.sleep(0.2)

    except KeyboardInterrupt:
        print("[QA] Interrupted by user")
    finally:
        try:
            if proc.poll() is None:
                stop_game(proc)
            out, err = proc.communicate(timeout=3)
        except Exception:
            out, err = "", ""
            try:
                stop_game(proc)
            except Exception:
                pass
        if err:
            for line in err.splitlines():
                if "Traceback" in line or "Error" in line or "Exception" in line:
                    rt.log_bug("Game process stderr error", "high", line[:500], state=rt.last_state,
                               repro=make_repro(rt.scenario_phase, ["Перевірити stderr процесу гри."]),
                               key=f"stderr_final:{line[:120]}")
        meta = {
            "scenario": "spawn -> exit house -> C/E -> check Midi -> GPS to gun shop -> eliminate enemies -> return to Atom house door -> enter and pick up UZI -> exit",
            "runtime_sec": time.time() - START_TIME,
            "final_stage": ((rt.last_state or {}).get("night_delivery_stage_name")),
            "result": "completed" if (rt.last_state or {}).get("night_delivery_stage_name") == "DONE" else "finished_with_issues" if rt.bugs else "finished",
        }
        BUG_REPORT_PATH.write_text(render_bug_report(rt.bugs, meta), encoding="utf-8")
        print(f"[QA] Bug report saved: {BUG_REPORT_PATH}")
        print(f"[QA] Bugs found: {len(rt.bugs)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
