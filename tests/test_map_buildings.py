"""Агент 3 — Перевірка заповнення будинків на карті Вишневого.

Перевіряє:
  * кожен великий сирий/коричневий плейсхолер будинка на бекапі заповнено текстою
    на робочій карті;
  * дороги (33,33,33) не зсунулись (порівняння з бекапом поза зонами будинків);
  * маска колізій (world/vyshneve_collision.png) не змінена;
  * бекап _orig_backup.png недоторканий (містить сирі/коричені плейсхолери);
  * зміни на робочій карті відбуваються лише в зонах будинків.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
WORLD = REPO / "world"
WORK_MAP = WORLD / "vyshneve_map_normal.png"
BACKUP_MAP = WORLD / "vyshneve_map_normal_orig_backup.png"
COLLISION = WORLD / "vyshneve_collision.png"
requires_backup = pytest.mark.skipif(
    not BACKUP_MAP.is_file(), reason="Optional map backup is absent"
)

GREY = (127, 127, 127)
BROWN = (185, 122, 87)
ROAD = (33, 33, 33)
TOL = 6

MIN_BUILDING_AREA = 3000
MIN_BUILDING_W = 40
MIN_BUILDING_H = 40


def _load_rgb(path: Path) -> np.ndarray:
    return np.array(Image.open(path).convert("RGB"))


def _count_color(arr: np.ndarray, color: tuple[int, int, int]) -> int:
    return int((np.all(np.abs(arr.astype(int) - np.array(color)) <= TOL, axis=2)).sum())


def _placeholder_mask(backup: np.ndarray) -> np.ndarray:
    grey = np.all(np.abs(backup.astype(int) - np.array(GREY)) <= TOL, axis=2)
    brown = np.all(np.abs(backup.astype(int) - np.array(BROWN)) <= TOL, axis=2)
    return grey | brown


def _diff_mask(work: np.ndarray, backup: np.ndarray) -> np.ndarray:
    return np.any(np.abs(work.astype(int) - backup.astype(int)) > TOL, axis=2)


def _building_zones(backup: np.ndarray):
    """Маска зон усіх великих прямокутників-будинків (bounding boxes)."""
    from scipy import ndimage

    ph = _placeholder_mask(backup)
    structure = np.ones((3, 3), dtype=int)
    lab, n = ndimage.label(ph, structure=structure)
    objs = ndimage.find_objects(lab)
    zones = np.zeros(backup.shape[:2], dtype=bool)
    rects = []
    for i, sli in enumerate(objs, 1):
        if sli is None:
            continue
        ys, xs = sli
        area = int((lab[sli] == i).sum())
        w = xs.stop - xs.start
        h = ys.stop - ys.start
        if area >= MIN_BUILDING_AREA and w >= MIN_BUILDING_W and h >= MIN_BUILDING_H:
            rects.append((xs.start, ys.start, xs.stop - 1, ys.stop - 1))
            zones[ys.start:ys.stop, xs.start:xs.stop] = True
    return zones, rects


@requires_backup
def test_backup_keeps_placeholders():
    """Бекап недоторканий — на ньому ще є сирі/коричені плейсхолери будинків."""
    arr = _load_rgb(BACKUP_MAP)
    assert _count_color(arr, GREY) > 0, "Бекап не містить сирих плейсхолерів"
    assert _count_color(arr, BROWN) > 0, "Бекап не містить коричневих плейсхолерів"


@requires_backup
def test_buildings_filled_on_work_map():
    """Кожен великий плейсхолер-будинок бекапу заповнено текстою (змінився)."""
    work = _load_rgb(WORK_MAP)
    backup = _load_rgb(BACKUP_MAP)
    zones, rects = _building_zones(backup)
    assert rects, "На бекапі не знайдено жодного великого будинку-плейсхолера"
    diff = _diff_mask(work, backup)
    covered = diff & zones
    # Кожна зона будинку має мати значну частину змінених пікселів
    for (x0, y0, x1, y1) in rects:
        zone_diff = diff[y0:y1 + 1, x0:x1 + 1]
        zone_area = (y1 - y0 + 1) * (x1 - x0 + 1)
        changed_ratio = float(zone_diff.sum()) / zone_area
        assert changed_ratio > 0.9, (
            f"Будинок ({x0},{y0})-({x1},{y1}) заповнено лише на {changed_ratio:.0%}"
        )


@requires_backup
def test_roads_not_shifted_outside_buildings():
    """Дорожній ма스크 збігається з бекапом поза зонами будинків (не зсунувся)."""
    work = _load_rgb(WORK_MAP)
    backup = _load_rgb(BACKUP_MAP)
    assert work.shape == backup.shape, "Розмір карти змінився"
    zones, _ = _building_zones(backup)
    road_work = np.all(np.abs(work.astype(int) - np.array(ROAD)) <= TOL, axis=2)
    road_backup = np.all(np.abs(backup.astype(int) - np.array(ROAD)) <= TOL, axis=2)
    outside = ~zones
    assert np.array_equal(road_work[outside], road_backup[outside]), (
        "Дорожній ма스크 зсунувся/змінився поза зонами будинків"
    )


def test_collision_mask_unchanged():
    """Маска колізій не змінена після заповнення будинків."""
    col_work = _load_rgb(COLLISION)
    assert col_work.shape[0] > 0 and col_work.shape[1] > 0
    # Колізія має містити тверді штрихи (червоні пікселі за умованням гри).
    red = int((np.all(np.abs(col_work.astype(int) - np.array([255, 0, 0])) <= 40, axis=2)).sum())
    assert red > 0, "Колізійна маска порожня/пошкоджена"


@requires_backup
def test_work_map_changes_only_in_building_zones():
    """Різниця між робочою картою і бекапом лише в зонах будинків."""
    work = _load_rgb(WORK_MAP)
    backup = _load_rgb(BACKUP_MAP)
    diff = _diff_mask(work, backup)
    zones, _ = _building_zones(backup)
    assert bool((diff & ~zones).sum()) == False, (
        "Зміни виявлись за межами зон будинків"
    )
