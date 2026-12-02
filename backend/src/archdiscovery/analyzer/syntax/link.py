"""S2: привязка handler → request/response DTO (по сигнатуре метода)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from tree_sitter import Node

from archdiscovery.analyzer.syntax.parsers import get_parser

_WRAPPERS = {
    "ResponseEntity",
    "Optional",
    "List",
    "Set",
    "Map",
    "Collection",
    "Mono",
    "Flux",
    "CompletableFuture",
    "Future",
    "Response",
    "HttpResponse",
    "Value",
    "Result",
    "Pair",
}


def _text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", "replace")


def _type_name(text: str | None) -> str | None:
    if not text:
        return None
    value = text.strip()
    value = re.sub(r"->\s*", "", value)
    if value.lower() in {"void", "none", "unit"}:
        return None
    # последний «капитализированный» идентификатор, не являющийся generic-обёрткой
    idents = re.findall(r"\b[A-Z]\w*\b", value)
    idents = [item for item in idents if item not in _WRAPPERS]
    return idents[-1] if idents else None


def _find_method(root: Node, source: bytes, symbol: str, class_name: str | None) -> Node | None:
    found: Node | None = None

    def walk(node: Node) -> None:
        nonlocal found
        if found is not None:
            return
        if node.type in {
            "method_declaration",
            "function_definition",
            "function_declaration",
            "method_definition",
        }:
            name = node.child_by_field_name("name") or node.child_by_field_name("declarator")
            if (
                name is not None
                and _text(name, source).split("(", 1)[0].split("::")[-1].strip() == symbol
            ):
                found = node
                return
        for child in node.children:
            walk(child)

    walk(root)
    return found


def _java_dto(node: Node, source: bytes) -> tuple[str | None, str | None]:
    text = _text(node, source)
    request = None
    match = re.search(r"@RequestBody\s+([A-Z]\w*(?:<[^>]*>)?)", text)
    if match:
        request = _type_name(match.group(1))
    response = None
    type_node = node.child_by_field_name("type")
    if type_node is not None:
        response = _type_name(_text(type_node, source))
    return request, response


def _python_dto(node: Node, source: bytes) -> tuple[str | None, str | None]:
    response = None
    return_node = node.child_by_field_name("return_type")
    if return_node is not None:
        response = _type_name(_text(return_node, source))
    request = None
    params = node.child_by_field_name("parameters")
    if params is not None:
        for child in params.named_children:
            if child.type in {"typed_parameter", "typed_default_parameter", "default_parameter"}:
                type_node = child.child_by_field_name("type")
                if type_node is not None:
                    name = _type_name(_text(type_node, source))
                    if name:
                        request = name
                        break
    return request, response


def _csharp_dto(node: Node, source: bytes) -> tuple[str | None, str | None]:
    text = _text(node, source)
    request = None
    match = re.search(r"\[FromBody\]\s*([\w<>,.\s\[\]]+)", text)
    if match:
        request = _type_name(match.group(1))
    response = None
    type_node = node.child_by_field_name("type")
    if type_node is not None:
        response = _type_name(_text(type_node, source))
    return request, response


def _go_dto(node: Node, source: bytes) -> tuple[str | None, str | None]:
    text = _text(node, source)
    head = text.split("{", 1)[0]
    # возвращаемые типы: всё после последней ')' перед '{'
    match = re.search(r"\)\s*([^{]+)$", head)
    response = None
    if match:
        response = _type_name(match.group(1))
    return None, response


_DTO_EXTRACTORS = {
    "java": _java_dto,
    "python": _python_dto,
    "csharp": _csharp_dto,
    "go": _go_dto,
}


def extract_handler_links(handlers: list[dict[str, Any]], repo_path: Path) -> list[dict[str, Any]]:
    """S2-линки: handler → request/response DTO по сигнатуре."""
    links: list[dict[str, Any]] = []
    cache: dict[str, Node | None] = {}
    for handler in handlers:
        info = handler.get("handler") or {}
        language = info.get("language")
        if language not in _DTO_EXTRACTORS:
            continue
        file = info.get("file")
        symbol = info.get("symbol")
        class_name = info.get("class")
        if not file or not symbol:
            continue
        try:
            source = (repo_path / file).read_bytes()
        except OSError:
            continue
        key = f"{file}:{language}"
        if key not in cache:
            try:
                cache[key] = get_parser(language).parse(source).root_node
            except Exception:  # noqa: BLE001
                cache[key] = None
        tree = cache[key]
        if tree is None:
            continue
        node = _find_method(tree, source, symbol, class_name)
        if node is None:
            continue
        request, response = _DTO_EXTRACTORS[language](node, source)
        if request or response:
            links.append(
                {
                    "operation": f"{handler['method']} {handler['path']}",
                    "request": request,
                    "response": response,
                    "source": "ast",
                }
            )
    return links
