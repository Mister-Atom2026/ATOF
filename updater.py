"""Фонова перевірка оновлень ATOF через публічний GitHub Releases API.

Перевірка виконується у фоновому потоці при старті гри. Жодних персональних
даних не збирається й не надсилається — виконується лише анонімний запит до
публічного API. Будь-яка помилка (немає інтернету, таймаут, рейтліміт) мовчки
ігнорується і нічого не блокує.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.request

GITHUB_REPO = "Mister-Atom2026/ATOF"
API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
TIMEOUT_SECONDS = 2.5
_USER_AGENT = "ATOF-Updater/1.0"


def _version_tuple(tag: str) -> tuple[int, ...]:
    """'v9.1.0-beta' -> (9, 1, 0). Non-numeric junk is tolerated."""
    numbers = re.findall(r"\d+", str(tag))
    return tuple(int(part) for part in numbers[:3]) if numbers else (0,)


class UpdateChecker:
    """Starts a daemon thread that resolves the latest GitHub release once."""

    def __init__(self, current_version: str) -> None:
        self.current_version = str(current_version).lstrip("vV")
        self.latest_version: str | None = None
        self.release_url: str | None = None
        self.done = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None:
                return
            self._thread = threading.Thread(
                target=self._run,
                name="atof-update-check",
                daemon=True,
            )
            self._thread.start()

    def available_version(self) -> str | None:
        """Latest release tag if it is newer than the current version."""
        return self.latest_version

    def _run(self) -> None:
        try:
            request = urllib.request.Request(
                API_URL,
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": _USER_AGENT,
                },
            )
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                data = json.load(response)
            tag = str(data.get("tag_name") or "").strip()
            if not tag:
                return
            if _version_tuple(tag) > _version_tuple(self.current_version):
                self.latest_version = tag.lstrip("vV")
                self.release_url = str(data.get("html_url") or RELEASES_URL)
        except Exception:
            # No internet / rate limit / unexpected payload — stay silent.
            pass
        finally:
            self.done = True
