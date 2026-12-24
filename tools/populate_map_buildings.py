#!/usr/bin/env python3
"""Агент 2 — Генерація будинків на карті Вишневого.

Заповнює на робочій карті (world/vyshneve_map_normal.png) усі сирі
(127,127,127) та коричені (185,122,87) прямокутники будинків відповідними
текстурами будинків із ґанком зверху або знизу залежно від положення дороги.

Не чіпає world/vyshneve_map_normal_orig_backup.png (недоторканний бекап) і не
замальовує мелкі дорожні деталі (лінії/маркування) — лише справжні будинки
(компоненти площею >= 3000 і розміром >= 40x40).

Використання:
    python3 tools/populate_map_buildings.py
"""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
WORK_MAP = REPO / "world" / "vyshneve_map_normal.png"
BACKUP_MAP = REPO / "world" / "vyshneve_map_normal_orig_backup.png"

# Колірний код будинків на карті (RGB)
GREY = (127, 127, 127)      # сірий будинок
BROWN = (185, 122, 87)      # коричневий будинок
ROAD = (33, 33, 33)         # асфальт дороги

TOL = 6  # колірний допуск при пошуку плейсхолерів

# Текстури будинків (ch_home). h_non_cuper — без Medi, h_m — з нею.
TEXTURE_TOP = REPO / "ch_home" / "hm_non_cuper.png"    # ґанок зверху
TEXTURE_BOTTOM = REPO / "ch_home" / "hm.png"           # ґанок знизу

MIN_BUILDING_AREA = 3000
MIN_BUILDING_W = 40
MIN_BUILDING_H = 40


def load_rgb(path: Path) -> np.ndarray:
    return np.array(Image.open(path).convert("RGB"))


def find_building_rects(arr: np.ndarray, color: tuple[int, int, int]):
    """Зв'язані компоненти за кольором → список великих прямокутників-будинків."""
    from scipy import ndimage

    mask = np.all(np.abs(arr.astype(int) - np.array(color)) <= TOL, axis=2)
    structure = np.ones((3, 3), dtype=int)
    lab, _ = ndimage.label(mask, structure=structure)
    objs = ndimage.find_objects(lab)
    rects = []
    for i, sli in enumerate(objs, 1):
        if sli is None:
            continue
        ys, xs = sli
        area = int((lab[sli] == i).sum())
        w = xs.stop - xs.start
        h = ys.stop - ys.start
        if area < MIN_BUILDING_AREA or w < MIN_BUILDING_W or h < MIN_BUILDING_H:
            continue
        rects.append((xs.start, ys.start, xs.stop - 1, ys.stop - 1, area, w, h))
    return rects


def road_is_above(backup_arr: np.ndarray, x0: int, x1: int, y0: int, y1: int) -> bool:
    """Чи є дорога (ROAD) вище (північніше) за центр будівлі в її x-діапазоні."""
    region = backup_arr[:y1, x0:x1 + 1]
    road_rows = np.where(
        np.all(np.abs(region.astype(int) - np.array(ROAD)) <= TOL, axis=2).any(axis=1)
    )[0]
    if len(road_rows) == 0:
        return False
    road_y = int(road_rows.min())
    building_cy = (y0 + y1) // 2
    return road_y < building_cy


def tile_texture(texture: np.ndarray, tw: int, th: int) -> np.ndarray:
    """Повторює тектуру (tile) і масштабує до розміру (tw × th)."""
    th_tex, tw_tex = texture.shape[:2]
    reps_x = max(1, -(-tw // tw_tex))
    reps_y = max(1, -(-th // th_tex))
    tiled = np.tile(texture, (reps_y, reps_x, 1))[:th, :tw]
    return tiled


def populate() -> int:
    if not WORK_MAP.exists():
        print(f"ПОМИЛКА: робоча карта не знайдена: {WORK_MAP}", file=sys.stderr)
        return 1
    if not BACKUP_MAP.exists():
        print(f"ПОМИЛКА: бекап не знайдено: {BACKUP_MAP}", file=sys.stderr)
        return 1
    print(f"Бекап знайдено (недоторканно): {BACKUP_MAP}")

    work = np.array(Image.open(WORK_MAP).convert("RGB")).copy()
    backup = np.array(Image.open(BACKUP_MAP).convert("RGB"))
    h, w = work.shape[:2]
    print(f"Карта: {w}×{h}")

    # Збір усіх великих прямокутників-будинків з бекапу (джерело плейсхолерів)
    jobs = []
    for color, label in ((GREY, "сірий"), (BROWN, "коричневий")):
        for r in find_building_rects(backup, color):
            x0, y0, x1, y1, area, bw, bh = r
            jobs.append((label, x0, y0, x1, y1, bw, bh))

    print(f"Знайдено плейсхолерів будинків на бекапі: {len(jobs)}")

    # Завантажуємо тектури раз
    tex_top = load_rgb(TEXTURE_TOP)      # ґанок зверху
    tex_bottom = load_rgb(TEXTURE_BOTTOM)  # ґанок знизу

    filled = 0
    for label, x0, y0, x1, y1, bw, bh in jobs:
        # Визначаємо бік ґанка за положенням дороги на БЕКАПі (оригінал)
        above = road_is_above(backup, x0, x1, y0, y1)
        texture = tex_top if above else tex_bottom
        side = "зверху" if above else "знизу"

        tw = bw
        th = bh
        filled_tex = tile_texture(texture, tw, th)
        work[y0:y1 + 1, x0:x1 + 1] = filled_tex
        filled += 1
        print(f"  [{label}] ({x0},{y0})-({x1},{y1}) {bw}×{bh} -> ґанок {side}")

    out = Image.fromarray(work, "RGB")
    out.save(WORK_MAP)
    print(f"Готово. Заповнено {filled} будинків на робочій карті: {WORK_MAP}")
    print("Бекап _orig_backup.png не змінено.")
    return 0


if __name__ == "__main__":
    sys.exit(populate())
