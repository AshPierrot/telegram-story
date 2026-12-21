"""Personal settings, read from story.toml (git-ignored). See story.example.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_PATH = Path("story.toml")


class SettingsError(Exception):
    """story.toml is missing or has a value the tool can't use."""


@dataclass(frozen=True)
class Settings:
    full_export: Path  # all chats, text only
    main_export: Path  # the main chat, with media
    zone: ZoneInfo
    gap_hours: float = 5.0
    recap_messages: int = 2
    margin_minutes: float = 30.0
    book_dir: Path = Path("output/book")
    title: str = "Telegram Story"
    main_name: str | None = None  # None: the chat's name, or "Main" for a deleted account
    your_name: str = "You"

    @property
    def gap_seconds(self) -> int:
        return round(self.gap_hours * 3600)

    @property
    def margin_seconds(self) -> int:
        return round(self.margin_minutes * 60)


def load_settings(path: str | Path = DEFAULT_PATH) -> Settings:
    path = Path(path)
    if not path.is_file():
        raise SettingsError(
            f"No settings file at {path}. Copy story.example.toml to story.toml and fill in "
            "your export folders and time zone."
        )
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise SettingsError(f"{path} isn't valid TOML: {e}") from e

    base = path.parent
    exports = _table(data, "exports", path)
    time = _table(data, "time", path)
    chapters = data.get("chapters", {})
    side = data.get("side_messages", {})
    book = data.get("book", {})

    zone_name = time.get("zone")
    if not isinstance(zone_name, str) or not zone_name.strip():
        raise SettingsError(
            f'{path}: set [time] zone to your time zone, like "Europe/London" or '
            '"America/New_York". Every date and hour in the book depends on it.')
    try:
        zone = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise SettingsError(
            f'{path}: unknown time zone "{zone_name}". Use a name like "Europe/London" or '
            '"America/New_York".'
        ) from e

    settings = Settings(
        full_export=_path(base, _get(exports, "full", str, "exports", path)),
        main_export=_path(base, _get(exports, "main", str, "exports", path)),
        zone=zone,
        gap_hours=_number(chapters, "gap_hours", Settings.gap_hours, "chapters", path),
        recap_messages=int(_number(chapters, "recap_messages", Settings.recap_messages,
                                   "chapters", path)),
        margin_minutes=_number(side, "margin_minutes", Settings.margin_minutes,
                               "side_messages", path),
        book_dir=_path(base, str(book.get("out") or "output/book")),
        title=str(book.get("title") or Settings.title),
        main_name=str(book["main_name"]) if book.get("main_name") else None,
        your_name=str(book.get("your_name") or Settings.your_name),
    )
    if settings.gap_hours <= 0:
        raise SettingsError(f"{path}: chapters.gap_hours must be more than 0.")
    if settings.recap_messages < 0 or settings.margin_minutes < 0:
        raise SettingsError(f"{path}: recap_messages and margin_minutes can't be negative.")
    return settings


def _table(data: dict[str, Any], name: str, path: Path) -> dict[str, Any]:
    table = data.get(name)
    if not isinstance(table, dict):
        raise SettingsError(f"{path}: missing the [{name}] section. See story.example.toml.")
    return table


def _get(table: dict[str, Any], key: str, kind: type, section: str, path: Path) -> Any:
    value = table.get(key)
    if not isinstance(value, kind) or value == "":
        raise SettingsError(f"{path}: missing {section}.{key}. See story.example.toml.")
    return value


def _path(base: Path, value: str) -> Path:
    p = Path(value).expanduser()
    return p if p.is_absolute() else base / p


def _number(table: dict, key: str, default: float, section: str, path: Path) -> float:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SettingsError(f"{path}: [{section}] {key} must be a number, like {default:g}.")
    return float(value)
