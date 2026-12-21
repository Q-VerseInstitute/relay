"""Message-type and priority definitions, built from the JSON config.

Adding a new message type or priority is a single entry in ``config.json`` —
no code changes required. The registry is the single source of truth for
prefixes, titles, colours and the footer "division" line.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

DEFAULT_DIVISION = "QVI // COMMUNICATION SYSTEM"


def parse_color(value: str | int) -> int:
    """Convert a ``#RRGGBB`` hex string (or int) into an integer colour."""
    if isinstance(value, int):
        return value
    return int(value.strip().lstrip("#"), 16)


@dataclass(frozen=True)
class MessageType:
    key: str
    prefix: str
    title: str
    color: int
    division: str


@dataclass(frozen=True)
class Priority:
    key: str
    label: str


class MessageTypeRegistry:
    """Holds every configured message type and priority."""

    def __init__(self, app_config: Mapping[str, Any]) -> None:
        self._types: dict[str, MessageType] = {}
        for key, spec in app_config.get("message_types", {}).items():
            self._types[key] = MessageType(
                key=key,
                prefix=spec.get("prefix", f"[QVI::{key}]"),
                title=spec.get("title", key),
                color=parse_color(spec.get("color", "#149B9F")),
                division=spec.get("division", DEFAULT_DIVISION),
            )

        self._priorities: dict[str, Priority] = {}
        for key, spec in app_config.get("priorities", {}).items():
            label = spec if isinstance(spec, str) else spec.get("label", key)
            self._priorities[key] = Priority(key=key, label=label)

        self._default_priority = app_config.get("default_priority", "NORMAL")

    # -- types -------------------------------------------------------------
    def type(self, key: str) -> MessageType:
        try:
            return self._types[key]
        except KeyError as exc:
            raise KeyError(f"Unknown message type: {key!r}") from exc

    def types(self) -> list[MessageType]:
        return list(self._types.values())

    def type_keys(self) -> list[str]:
        return list(self._types.keys())

    def has_type(self, key: str) -> bool:
        return key in self._types

    # -- priorities --------------------------------------------------------
    def priority(self, key: str) -> Priority:
        try:
            return self._priorities[key]
        except KeyError as exc:
            raise KeyError(f"Unknown priority: {key!r}") from exc

    def priorities(self) -> list[Priority]:
        return list(self._priorities.values())

    def priority_keys(self) -> list[str]:
        return list(self._priorities.keys())

    def default_priority(self) -> Priority:
        if self._default_priority not in self._priorities:
            return next(iter(self._priorities.values()))
        return self._priorities[self._default_priority]
