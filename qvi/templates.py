"""Prepared message templates loaded from ``config.json``."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class Template:
    name: str
    label: str
    msg_type: str
    priority: str
    title: str
    content: str


class TemplateStore:
    def __init__(self, app_config: Mapping[str, Any]) -> None:
        self._templates: dict[str, Template] = {}
        for spec in app_config.get("templates", []):
            name = spec.get("name")
            if not name:
                continue
            self._templates[name] = Template(
                name=name,
                label=spec.get("label", name),
                msg_type=spec.get("type", "INFO"),
                priority=spec.get("priority", "NORMAL"),
                title=spec.get("title", ""),
                content=spec.get("content", ""),
            )

    def get(self, name: str) -> Template | None:
        return self._templates.get(name)

    def all(self) -> list[Template]:
        return list(self._templates.values())
