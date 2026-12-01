"""S3: shape данных из inline-сериализации (низкий confidence, fallback)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tree_sitter import Node

from archdiscovery.analyzer.syntax.parsers import get_parser


def _text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", "replace")


def _line(node: Node) -> int:
    return node.start_point.row + 1


def _inner(node: Node) -> Node:
    if node.type == "literal_element" and node.named_children:
        return node.named_children[0]
    return node


_STRING_TYPES = {
    "string",
    "string_literal",
    "interpreted_string_literal",
    "verbatim_string_literal",
    "raw_string_literal",
    "character_literal",
}
_INT_TYPES = {"integer", "integer_literal", "decimal_integer_literal", "int_literal"}
_FLOAT_TYPES = {
    "float",
    "float_literal",
    "decimal_floating_point_literal",
    "number",
    "number_literal",
}
_BOOL_TYPES = {"true", "false", "boolean_literal"}
_NULL_TYPES = {"none", "nil", "null", "null_literal", "null_literal_expression"}
_ARRAY_TYPES = {
    "list",
    "array",
    "array_creation_expression",
    "array_literal",
    "slice_type",
    "tuple",
}
_OBJECT_TYPES = {"dictionary", "object", "object_creation_expression", "map"}


def _value_type(node: Node) -> str:
    t = node.type
    if t in _STRING_TYPES:
        return "string"
    if t in _INT_TYPES:
        return "integer"
    if t in _FLOAT_TYPES:
        return "number"
    if t in _BOOL_TYPES:
        return "boolean"
    if t in _NULL_TYPES:
        return "null"
    if t in _ARRAY_TYPES:
        return "array"
    if t in _OBJECT_TYPES:
        return "object"
    return "unknown"


def _shape(
    name: str, language: str, file: str, line: int, fields: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "name": name,
        "kind": "shape",
        "language": language,
        "file": file,
        "line": line,
        "source": "shape",
        "confidence": "low",
        "fields": fields,
    }


def _python_shapes(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "dictionary":
            fields: list[dict[str, Any]] = []
            for child in node.children:
                if child.type != "pair":
                    continue
                key = child.child_by_field_name("key")
                value = child.child_by_field_name("value")
                if key is None or value is None:
                    continue
                key_text = _text(key, source).strip("\"'")
                if not key_text:
                    continue
                fields.append({"name": key_text, "type": _value_type(value), "line": _line(child)})
            if fields:
                result.append(
                    _shape(
                        f"shape@{fe['file']}:{_line(node)}",
                        fe["language"],
                        fe["file"],
                        _line(node),
                        fields,
                    )
                )
        for child in node.children:
            walk(child)

    walk(root)
    return result


def _ts_shapes(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "object":
            fields: list[dict[str, Any]] = []
            for child in node.children:
                if child.type != "pair":
                    continue
                key = child.child_by_field_name("key")
                value = child.child_by_field_name("value")
                if key is None or value is None:
                    continue
                key_text = _text(key, source).strip("\"'")
                if not key_text:
                    continue
                fields.append({"name": key_text, "type": _value_type(value), "line": _line(child)})
            if fields:
                result.append(
                    _shape(
                        f"shape@{fe['file']}:{_line(node)}",
                        fe["language"],
                        fe["file"],
                        _line(node),
                        fields,
                    )
                )
        for child in node.children:
            walk(child)

    walk(root)
    return result


def _go_shapes(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "composite_literal":
            fields: list[dict[str, Any]] = []
            for child in node.children:
                if child.type == "literal_value":
                    for el in child.children:
                        if el.type == "keyed_element":
                            key = el.child_by_field_name("key")
                            value = el.child_by_field_name("value")
                            if key is not None and value is not None:
                                key_node = _inner(key)
                                value_node = _inner(value)
                                key_text = _text(key_node, source).strip("\"'")
                                if key_text:
                                    fields.append(
                                        {
                                            "name": key_text,
                                            "type": _value_type(value_node),
                                            "line": _line(el),
                                        }
                                    )
            if fields:
                result.append(
                    _shape(
                        f"shape@{fe['file']}:{_line(node)}",
                        fe["language"],
                        fe["file"],
                        _line(node),
                        fields,
                    )
                )
        for child in node.children:
            walk(child)

    walk(root)
    return result


def _cpp_shapes(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "call_expression":
            function = node.child_by_field_name("function")
            if function is not None and "MakeObject" in _text(function, source):
                args = node.child_by_field_name("arguments")
                if args is not None:
                    fields: list[dict[str, Any]] = []
                    key: str | None = None
                    for arg in args.named_children:
                        if arg.type == "string_literal" and key is None:
                            key = _text(arg, source).strip("\"'")
                        elif key is not None:
                            fields.append(
                                {"name": key, "type": _value_type(arg), "line": _line(arg)}
                            )
                            key = None
                    if fields:
                        result.append(
                            _shape(
                                f"shape@{fe['file']}:{_line(node)}",
                                fe["language"],
                                fe["file"],
                                _line(node),
                                fields,
                            )
                        )
        for child in node.children:
            walk(child)

    walk(root)
    return result


def _csharp_shapes(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "anonymous_object_creation_expression":
            fields: list[dict[str, Any]] = []
            children = node.children
            index = 0
            while index < len(children):
                if (
                    children[index].type == "identifier"
                    and index + 2 < len(children)
                    and children[index + 1].type == "="
                ):
                    name = _text(children[index], source)
                    value = children[index + 2]
                    fields.append(
                        {
                            "name": name,
                            "type": _value_type(value),
                            "line": _line(children[index]),
                        }
                    )
                    index += 3
                    continue
                index += 1
            if fields:
                result.append(
                    _shape(
                        f"shape@{fe['file']}:{_line(node)}",
                        fe["language"],
                        fe["file"],
                        _line(node),
                        fields,
                    )
                )
        for child in node.children:
            walk(child)

    walk(root)
    return result


_EXTRACTORS = {
    "python": _python_shapes,
    "typescript": _ts_shapes,
    "tsx": _ts_shapes,
    "go": _go_shapes,
    "cpp": _cpp_shapes,
    "csharp": _csharp_shapes,
}


def extract_shape_models(files: list[dict[str, Any]], repo_path: Path) -> list[dict[str, Any]]:
    models: list[dict[str, Any]] = []
    for fe in files:
        extractor = _EXTRACTORS.get(fe["language"])
        if extractor is None:
            continue
        path = repo_path / fe["file"]
        try:
            source = path.read_bytes()
        except OSError:
            continue
        try:
            tree = get_parser(fe["language"]).parse(source)
        except Exception:  # noqa: BLE001
            continue
        models.extend(extractor(tree.root_node, source, fe))
    return models
