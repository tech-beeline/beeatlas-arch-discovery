"""Извлечение модели данных (S2: DTO/entity + поля) из Tree-sitter AST."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tree_sitter import Node

from archdiscovery.analyzer.syntax.parsers import get_parser


def _text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", "replace")


def _line(node: Node) -> int:
    return node.start_point.row + 1


def _name(node: Node, source: bytes) -> str | None:
    child = node.child_by_field_name("name")
    if child is not None:
        return _text(child, source)
    return None


_CONFIDENCE_BY_LANGUAGE = {
    "go": "high",
    "csharp": "high",
    "java": "high",
    "python": "medium",
    "typescript": "medium",
    "tsx": "medium",
    "cpp": "medium",
}


def _entity(name: str, kind: str, language: str, file: str, line: int) -> dict[str, Any]:
    return {
        "name": name,
        "kind": kind,
        "language": language,
        "file": file,
        "line": line,
        "source": "ast",
        "confidence": _CONFIDENCE_BY_LANGUAGE.get(language, "medium"),
        "fields": [],
    }


def _field(name: str, type_: str, line: int, json_name: str | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"name": name, "type": type_, "line": line}
    if json_name is not None and json_name != name:
        item["json_name"] = json_name
    return item


def _go_structs(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "type_declaration":
            for child in node.children:
                if child.type == "type_spec":
                    spec_name = child.child_by_field_name("name")
                    struct = next((c for c in child.children if c.type == "struct_type"), None)
                    if spec_name is not None and struct is not None:
                        name = _text(spec_name, source)
                        entity = _entity(name, "struct", fe["language"], fe["file"], _line(child))
                        for field_list in struct.children:
                            if field_list.type != "field_declaration_list":
                                continue
                            for fd in field_list.children:
                                if fd.type != "field_declaration":
                                    continue
                                json_name = None
                                for tag in fd.children:
                                    if tag.type in {
                                        "interpreted_string_literal",
                                        "raw_string_literal",
                                    }:
                                        raw = _text(tag, source)
                                        if 'json:"' in raw:
                                            json_name = (
                                                raw.split('json:"', 1)[1]
                                                .split('"', 1)[0]
                                                .split(",")[0]
                                            )
                                type_node = None
                                names: list[str] = []
                                for c in fd.children:
                                    if c.type == "field_identifier":
                                        names.append(_text(c, source))
                                    elif c.type in {
                                        "type_identifier",
                                        "pointer_type",
                                        "slice_type",
                                        "array_type",
                                        "map_type",
                                        "generic_type",
                                        "qualified_type",
                                    }:
                                        type_node = c
                                type_name = (
                                    _text(type_node, source) if type_node is not None else ""
                                )
                                if not names and type_node is not None:
                                    continue
                                for field_name in names:
                                    entity["fields"].append(
                                        _field(field_name, type_name, _line(fd), json_name)
                                    )
                        result.append(entity)
        for child in node.children:
            walk(child)

    walk(root)
    return result


def _python_models(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "class_definition":
            name = _name(node, source)
            if not name:
                return
            # Pydantic BaseModel или dataclass.
            is_dataclass = any(
                d.type == "decorator" and "dataclass" in _text(d, source)
                for c in node.children
                if c.type == "decorated_definition"
                for d in c.children
            )
            is_pydantic = any(
                c.type == "argument_list" and "BaseModel" in _text(c, source) for c in node.children
            )
            if not (is_pydantic or is_dataclass):
                return
            kind = "pydantic" if is_pydantic else "dataclass"
            entity = _entity(name, kind, fe["language"], fe["file"], _line(node))
            for child in node.children:
                if child.type != "block":
                    continue
                for stmt in child.children:
                    if stmt.type == "expression_statement":
                        stmt = stmt.children[0] if stmt.children else stmt
                    if stmt.type == "assignment":
                        type_node = stmt.child_by_field_name("type")
                        left = stmt.child_by_field_name("left")
                        if type_node is not None and left is not None:
                            entity["fields"].append(
                                _field(_text(left, source), _text(type_node, source), _line(stmt))
                            )
            if entity["fields"]:
                result.append(entity)
        for child in node.children:
            walk(child)

    walk(root)
    return result


def _csharp_models(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    CLASS = {"class_declaration", "record_declaration", "struct_declaration"}

    def walk(node: Node) -> None:
        if node.type in CLASS:
            name = _name(node, source)
            if not name:
                return
            entity = _entity(
                name,
                "record" if node.type == "record_declaration" else "class",
                fe["language"],
                fe["file"],
                _line(node),
            )
            for child in node.children:
                if child.type == "parameter_list":
                    for param in child.children:
                        if param.type == "parameter":
                            pname = param.child_by_field_name("name")
                            ptype = param.child_by_field_name("type")
                            if pname is not None and ptype is not None:
                                entity["fields"].append(
                                    _field(_text(pname, source), _text(ptype, source), _line(param))
                                )
                elif child.type == "declaration_list":
                    for member in child.children:
                        if member.type == "property_declaration":
                            prop_type = member.child_by_field_name("type")
                            prop_name = _name(member, source)
                            if prop_type is not None and prop_name is not None:
                                entity["fields"].append(
                                    _field(prop_name, _text(prop_type, source), _line(member))
                                )
            if entity["fields"]:
                result.append(entity)
        for child in node.children:
            walk(child)

    walk(root)
    return result


def _java_models(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "class_declaration":
            name = _name(node, source)
            if not name:
                return
            entity = _entity(name, "class", fe["language"], fe["file"], _line(node))
            for child in node.children:
                if child.type != "class_body":
                    continue
                for member in child.children:
                    if member.type == "field_declaration":
                        type_node = member.child_by_field_name("type")
                        declarator = member.child_by_field_name("declarator")
                        if type_node is not None and declarator is not None:
                            entity["fields"].append(
                                _field(
                                    _text(declarator, source).split("=", 1)[0].strip(),
                                    _text(type_node, source),
                                    _line(member),
                                )
                            )
            if entity["fields"]:
                result.append(entity)
        for child in node.children:
            walk(child)

    walk(root)
    return result


def _ts_models(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "interface_declaration":
            name = _name(node, source)
            if not name:
                return
            entity = _entity(name, "interface", fe["language"], fe["file"], _line(node))
            for child in node.children:
                if child.type != "interface_body":
                    continue
                for member in child.children:
                    if member.type == "property_signature":
                        prop_name = _name(member, source)
                        type_node = member.child_by_field_name("type")
                        if prop_name and type_node is not None:
                            type_name = _text(type_node, source)
                            if type_name.startswith(":"):
                                type_name = type_name[1:].strip()
                            entity["fields"].append(_field(prop_name, type_name, _line(member)))
            if entity["fields"]:
                result.append(entity)
        for child in node.children:
            walk(child)

    walk(root)
    return result


def _cpp_structs(root: Node, source: bytes, fe: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "struct_specifier":
            name = _name(node, source)
            if not name:
                return
            entity = _entity(name, "struct", fe["language"], fe["file"], _line(node))
            for child in node.children:
                if child.type == "field_declaration_list":
                    for fd in child.children:
                        if fd.type == "field_declaration":
                            type_node = fd.child_by_field_name("type")
                            decl = fd.child_by_field_name("declarator")
                            if type_node is not None and decl is not None:
                                entity["fields"].append(
                                    _field(
                                        _text(decl, source).split("=", 1)[0].strip(),
                                        _text(type_node, source),
                                        _line(fd),
                                    )
                                )
            if entity["fields"]:
                result.append(entity)
        for child in node.children:
            walk(child)

    walk(root)
    return result


_EXTRACTORS = {
    "go": _go_structs,
    "python": _python_models,
    "csharp": _csharp_models,
    "java": _java_models,
    "typescript": _ts_models,
    "tsx": _ts_models,
    "cpp": _cpp_structs,
}


def extract_data_models(files: list[dict[str, Any]], repo_path: Path) -> list[dict[str, Any]]:
    """S2: список моделей данных (сущность + поля) из исходников."""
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
