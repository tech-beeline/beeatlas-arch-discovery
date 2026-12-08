"""P1: production syntax-index и endpoint→handler для Java/TS/Python."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import tree_sitter

from archdiscovery.analyzer.syntax.callgraph import build_outbound_calls
from archdiscovery.analyzer.syntax.datamodel import extract_data_models
from archdiscovery.analyzer.syntax.index import LANGUAGE_BY_SUFFIX, analyze_file
from archdiscovery.analyzer.syntax.link import extract_handler_links
from archdiscovery.analyzer.syntax.routes import build_consumers, build_handlers
from archdiscovery.analyzer.syntax.shape import extract_shape_models

EXCLUDED_DIRS = {
    ".git",
    "node_modules",
    "vendor",
    "target",
    "build",
    "dist",
    "generated",
    "test",
    "tests",
    "fixtures",
}
SUPPORTED_LANGUAGES = {"java", "typescript", "python", "cpp", "go", "csharp", "c"}

# В tree-sitter 0.25.x нет атрибута __version__ (он был в старых биндингах),
# поэтому версию берём из метаданных установленного пакета.
_TREE_SITTER_VERSION_UNKNOWN = "unknown"


def _tree_sitter_version() -> str:
    """Версия tree-sitter для отчёта; никогда не падает."""
    try:
        return version("tree-sitter")
    except PackageNotFoundError:
        return getattr(tree_sitter, "__version__", _TREE_SITTER_VERSION_UNKNOWN)


def _iter_files(repo_path: Path, languages: set[str]) -> Iterable[Path]:
    for path in repo_path.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in LANGUAGE_BY_SUFFIX:
            continue
        language = LANGUAGE_BY_SUFFIX[path.suffix.lower()]
        if language not in languages:
            continue
        parts = path.relative_to(repo_path).parts
        if any(part in EXCLUDED_DIRS for part in parts):
            continue
        if path.stat().st_size > 2_000_000:
            continue
        yield path


def _merge_class_types(files: list[dict[str, Any]]) -> None:
    """Переносит типы полей класса между файлами (заголовок .hpp и реализация .cpp)."""
    global_types: dict[str, dict[str, str]] = {}
    for file_entry in files:
        for class_name, fields in (file_entry.get("class_types") or {}).items():
            global_types.setdefault(class_name, {}).update(fields)
    for file_entry in files:
        for method in file_entry["methods"]:
            merged = dict(global_types.get(method.get("class") or "", {}))
            merged.update(method.get("types") or {})
            method["types"] = merged


def analyze_syntax(
    repo_path: Path,
    output_path: Path,
    languages: list[str] | None = None,
    progress: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    requested = set(languages or SUPPORTED_LANGUAGES) & SUPPORTED_LANGUAGES
    paths = list(_iter_files(repo_path, requested))
    total = len(paths)
    if progress is not None:
        progress(0, total, "Tree-sitter: индексация файлов")
    files: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for index, path in enumerate(paths, 1):
        try:
            files.append(analyze_file(path, repo_path))
        except Exception as exc:  # noqa: BLE001 - один файл не валит анализ
            errors.append(
                {
                    "file": str(path.relative_to(repo_path)),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
        if progress is not None and (index == total or index % 100 == 0):
            progress(index, total, "Tree-sitter: индексация файлов")

    _merge_class_types(files)
    handlers = build_handlers(files, repo_path)
    consumers = build_consumers(files)
    # Проект использует Poco::Data::PostgreSQL — SQL-шаги точнее помечать postgresql.
    project_sql_kind = (
        "postgresql"
        if any(
            "poco/data/postgres" in " ".join(file["imports"]).lower()
            or "poco::data::postgres" in " ".join(file["imports"]).lower()
            for file in files
        )
        else "database"
    )
    outbound_calls = build_outbound_calls(
        files, handlers, consumers, project_sql_kind=project_sql_kind
    )
    data_models = [
        *extract_data_models(files, repo_path),
        *extract_shape_models(files, repo_path),
    ]
    handler_links = extract_handler_links(handlers, repo_path)
    result = {
        "tool": "tree-sitter",
        "version": _tree_sitter_version(),
        "languages": sorted({item["language"] for item in files}),
        "handlers": handlers,
        "consumers": consumers,
        "outbound_calls": outbound_calls,
        "data_models": data_models,
        "handler_links": handler_links,
        "stats": {
            "files": len(files),
            "handlers": len(handlers),
            "consumers": len(consumers),
            "outbound_calls": len(outbound_calls),
            "data_models": len(data_models),
            "handler_links": len(handler_links),
            "languages": sorted({item["language"] for item in files}),
        },
        "errors": errors,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
