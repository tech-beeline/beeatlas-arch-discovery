"""Профили syntax-анализатора, загружаемые из profiles.yaml.

Модуль оставляет публичные константы прежними, меняется только источник данных —
теперь это YAML-конфигурация, а не hardcode.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

_PROFILES_PATH = Path(__file__).with_name("profiles.yaml")


def _load_profiles() -> dict[str, Any]:
    data = yaml.safe_load(_PROFILES_PATH.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


_PROFILES = _load_profiles()

LANGUAGES: dict[str, list[str]] = {
    str(name): [str(suffix) for suffix in suffixes]
    for name, suffixes in (_PROFILES.get("languages") or {}).items()
}

HTTP_CLIENT_MARKERS: tuple[str, ...] = tuple(
    str(marker) for marker in _PROFILES.get("http_clients") or []
)

EXTERNAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (str(item["kind"]), re.compile(str(item["pattern"]), re.IGNORECASE))
    for item in _PROFILES.get("external_systems") or []
    if isinstance(item, dict) and item.get("kind") and item.get("pattern")
)

# Для матчинга ИМПОРТОВ (generic-метод + import технологии) допустимы и «голые»
# имена модулей: импорт модуля `postgres` — сильный сигнал, в отличие от callee.
_IMPORT_WORDS: tuple[tuple[str, str], ...] = (
    ("postgresql", r"postgres(?:ql)?"),
    ("mongodb", r"mongo(?:db)?"),
    ("redis", r"redis"),
    ("kafka", r"kafka"),
    ("rabbitmq", r"rabbit|amqp"),
    ("mysql", r"mysql|mariadb"),
    ("clickhouse", r"clickhouse"),
    ("neo4j", r"neo4j"),
    ("s3", r"\bs3\b"),
)
IMPORT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (kind, re.compile(pattern, re.IGNORECASE)) for kind, pattern in _IMPORT_WORDS
)

GENERIC_EXTERNAL_METHODS: dict[str, set[str]] = {
    str(method): {str(kind) for kind in kinds}
    for method, kinds in (_PROFILES.get("generic_methods") or {}).items()
}

_consumer_annotations = [
    (str(item["annotation"]), str(item["kind"]))
    for item in _PROFILES.get("consumer_annotations") or []
    if isinstance(item, dict) and item.get("annotation") and item.get("kind")
]
CONSUMER_KIND_BY_ANNOTATION: dict[str, str] = {
    annotation.lower(): kind for annotation, kind in _consumer_annotations
}
CONSUMER_ANNOTATION_RE = re.compile(
    r"@(?:[A-Za-z_]\w*\.)?("
    + "|".join(re.escape(annotation) for annotation, _ in _consumer_annotations)
    + r")\b",
    re.IGNORECASE,
)

CACHE_RECEIVER_RE = re.compile(
    "(?i)("
    + "|".join(re.escape(str(item)) for item in _PROFILES.get("cache_receivers") or [])
    + ")"
)


__all__ = [
    "LANGUAGES",
    "HTTP_CLIENT_MARKERS",
    "EXTERNAL_PATTERNS",
    "GENERIC_EXTERNAL_METHODS",
    "CONSUMER_ANNOTATION_RE",
    "CONSUMER_KIND_BY_ANNOTATION",
    "CACHE_RECEIVER_RE",
]
