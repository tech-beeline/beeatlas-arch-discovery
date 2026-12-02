"""Парсеры tree-sitter из локальных грамматик — без загрузок из сети.

`tree-sitter-language-pack` подтягивает грамматики с GitHub в момент анализа
(manifest + per-language .so), поэтому в контуре без интернета любой язык падал
с `DownloadError`, а анализ молча отдавал пустой отчёт. Здесь грамматики берутся
из пакетов `tree-sitter-<lang>`, которые ставятся вместе с `.[syntax]` из Nexus,
то есть весь анализ работает offline и детерминированно.
"""

from __future__ import annotations

from functools import cache
from importlib import import_module

from tree_sitter import Language, Parser

# язык -> (python-модуль грамматики, фабрика Language в нём)
_GRAMMARS: dict[str, tuple[str, str]] = {
    "python": ("tree_sitter_python", "language"),
    "java": ("tree_sitter_java", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
    "go": ("tree_sitter_go", "language"),
    "csharp": ("tree_sitter_c_sharp", "language"),
    "cpp": ("tree_sitter_cpp", "language"),
    "c": ("tree_sitter_c", "language"),
}


@cache
def get_language(language: str) -> Language:
    """Language для языка (кешируется: загрузка грамматики дорогая)."""
    try:
        module_name, factory = _GRAMMARS[language]
    except KeyError:
        raise ValueError(
            f"Нет tree-sitter-грамматики для языка {language!r}; "
            f"доступны: {', '.join(sorted(_GRAMMARS))}"
        ) from None
    try:
        grammar = import_module(module_name)
    except ImportError as exc:
        raise RuntimeError(
            f"Не установлена грамматика {module_name} для языка {language!r}: "
            'поставьте зависимости анализатора (pip install -e "backend[syntax]")'
        ) from exc
    return Language(getattr(grammar, factory)())


def get_parser(language: str) -> Parser:
    """Новый парсер для языка; сеть не используется."""
    return Parser(get_language(language))
