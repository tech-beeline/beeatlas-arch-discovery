"""Детекция endpoint → handler для Java Spring, NestJS/Express, FastAPI/Flask."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from tree_sitter import Node

from archdiscovery.analyzer.syntax.markers import (
    CONSUMER_ANNOTATION_RE,
    CONSUMER_KIND_BY_ANNOTATION,
)
from archdiscovery.analyzer.syntax.parsers import get_parser

HTTP_DECORATOR_RE = re.compile(r"@(?:[A-Za-z_]\w*\.)?(get|post|put|delete|patch)\b", re.IGNORECASE)
JAVA_MAPPING_RE = re.compile(r"@(Get|Post|Put|Delete|Patch)Mapping\b", re.IGNORECASE)
JAXRS_MAPPING_RE = re.compile(r"@(GET|POST|PUT|DELETE|PATCH)\b")
JAXRS_PATH_RE = re.compile(r"@Path\s*\(\s*[\"']([^\"']+)[\"']")
ARG_RE = re.compile(r"\(\s*(?:value\s*=\s*)?[\"']([^\"']+)[\"']")


def _arg(raw: str) -> str:
    match = ARG_RE.search(raw)
    return match.group(1) if match else ""


def _normalize_path(prefix: str, path: str) -> str:
    combined = "/".join(part.strip("/") for part in (prefix, path) if part and part.strip("/"))
    combined = re.sub(r"\{[^}]+\}", "{}", combined)
    combined = re.sub(r":[A-Za-z_]\w*", "{}", combined)
    return "/" + combined if combined else "/"


def _handler(
    *,
    method: str,
    path: str,
    annotation: dict[str, Any],
    framework: str,
    confidence: float,
) -> dict[str, Any]:
    return {
        "method": method.upper(),
        "path": path,
        "handler": {
            "file": annotation["file"],
            "line": annotation["line"],
            "symbol": annotation["owner"],
            "class": annotation.get("owner_class"),
            "language": "",
            "framework": framework,
        },
        "source": {"file": annotation["file"], "line": annotation["line"]},
        "framework": framework,
        "confidence": confidence,
    }


def java_routes(file_entry: dict[str, Any]) -> list[dict[str, Any]]:
    annotations = file_entry["annotations"]
    controllers = {
        item["owner"]
        for item in annotations
        if item["owner_kind"] == "class"
        and item["raw"].lower() in {"@restcontroller", "@controller"}
    }
    feign_clients = {
        item["owner"]
        for item in annotations
        if item["owner_kind"] == "class" and item["raw"].lower().startswith("@feignclient")
    }
    prefixes: dict[str, str] = {}
    for item in annotations:
        if item["owner_kind"] == "class" and "requestmapping" in item["raw"].lower():
            prefixes[item["owner"]] = _arg(item["raw"])

    routes: list[dict[str, Any]] = []
    for item in annotations:
        owner_class = item.get("owner_class")
        if owner_class in feign_clients:
            continue
        if item["owner_kind"] != "function" or owner_class not in controllers:
            continue
        match = JAVA_MAPPING_RE.search(item["raw"])
        if match:
            route = _handler(
                method=match.group(1),
                path=_normalize_path(prefixes.get(owner_class, ""), _arg(item["raw"])),
                annotation=item,
                framework="Spring",
                confidence=0.95,
            )
            route["handler"]["language"] = "java"
            routes.append(route)

    # JAX-RS: @Path на классе + @GET/@POST на методе.
    jaxrs_prefixes = {}
    for item in annotations:
        if item["owner_kind"] != "class":
            continue
        match = JAXRS_PATH_RE.search(item["raw"])
        if match:
            jaxrs_prefixes[item["owner"]] = match.group(1)
    for item in annotations:
        if item["owner_kind"] != "function":
            continue
        match = JAXRS_MAPPING_RE.search(item["raw"])
        if not match:
            continue
        prefix = jaxrs_prefixes.get(item.get("owner_class") or "", "")
        route = _handler(
            method=match.group(1),
            path=_normalize_path(prefix, ""),
            annotation=item,
            framework="JAX-RS",
            confidence=0.85,
        )
        route["handler"]["language"] = "java"
        routes.append(route)
    return routes


def typescript_routes(file_entry: dict[str, Any]) -> list[dict[str, Any]]:
    annotations = file_entry["annotations"]
    controllers = {
        item["owner"]
        for item in annotations
        if item["owner_kind"] == "class" and item["raw"].lower().startswith("@controller")
    }
    prefixes = {
        item["owner"]: _arg(item["raw"])
        for item in annotations
        if item["owner_kind"] == "class" and item["raw"].lower().startswith("@controller")
    }
    routes: list[dict[str, Any]] = []
    for item in annotations:
        if item["owner_kind"] != "function":
            continue
        owner_class = item.get("owner_class")
        if owner_class not in controllers:
            continue
        match = HTTP_DECORATOR_RE.search(item["raw"])
        if not match:
            continue
        route = _handler(
            method=match.group(1),
            path=_normalize_path(prefixes.get(owner_class, ""), _arg(item["raw"])),
            annotation=item,
            framework="NestJS",
            confidence=0.9,
        )
        route["handler"]["language"] = "typescript"
        routes.append(route)

    # Express/Fastify: router.get("/path", handler), app.post(...).
    for call in file_entry["calls"]:
        match = re.match(r"(?:app|router|fastify)\.(get|post|put|delete|patch)$", call["callee"])
        if not match or not call["urls"]:
            continue
        routes.append(
            {
                "method": match.group(1).upper(),
                "path": _normalize_path("", call["urls"][0]),
                "handler": {
                    "file": file_entry["file"],
                    "line": call["line"],
                    "symbol": call["caller"] or "anonymous",
                    "class": call.get("owner_class"),
                    "language": "typescript",
                    "framework": "Express",
                },
                "source": {"file": file_entry["file"], "line": call["line"]},
                "framework": "Express",
                "confidence": 0.6,
            }
        )
    return routes


def python_routes(file_entry: dict[str, Any], repo_path: Path) -> list[dict[str, Any]]:
    annotations = file_entry["annotations"]
    source_path = repo_path / file_entry["file"]
    try:
        source = source_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        source = ""
    prefix_match = re.search(r"APIRouter\s*\(\s*prefix\s*=\s*[\"']([^\"']+)[\"']", source)
    prefix = prefix_match.group(1) if prefix_match else ""
    routes: list[dict[str, Any]] = []
    for item in annotations:
        if item["owner_kind"] != "function":
            continue
        raw = item["raw"]
        match = re.search(
            r"@(?:[A-Za-z_]\w*\.)?(get|post|put|delete|patch)\s*\(", raw, re.IGNORECASE
        )
        if match:
            routes.append(
                _handler(
                    method=match.group(1),
                    path=_normalize_path(prefix, _arg(raw)),
                    annotation=item,
                    framework="FastAPI",
                    confidence=0.9,
                )
            )
            routes[-1]["handler"]["language"] = "python"
            continue
        route_match = re.search(r"@(?:[A-Za-z_]\w*\.)?route\s*\(", raw)
        if route_match:
            methods = re.findall(r"[\"'](GET|POST|PUT|DELETE|PATCH)[\"']", raw)
            routes.append(
                _handler(
                    method=methods[0] if methods else "GET",
                    path=_normalize_path(prefix, _arg(raw)),
                    annotation=item,
                    framework="Flask",
                    confidence=0.8,
                )
            )
            routes[-1]["handler"]["language"] = "python"
    return routes


def build_handlers(files: list[dict[str, Any]], repo_path: Path) -> list[dict[str, Any]]:
    handlers: list[dict[str, Any]] = []
    for file_entry in files:
        language = file_entry["language"]
        if language == "java":
            handlers.extend(java_routes(file_entry))
        elif language in {"typescript", "tsx"}:
            handlers.extend(typescript_routes(file_entry))
        elif language == "python":
            handlers.extend(python_routes(file_entry, repo_path))
        elif language == "cpp":
            handlers.extend(cpp_routes(file_entry, repo_path))
            handlers.extend(boost_routes(file_entry, repo_path))
        elif language == "go":
            handlers.extend(go_routes(file_entry, repo_path))
        elif language == "csharp":
            handlers.extend(csharp_routes(file_entry))
    handlers.extend(userver_routes(files, repo_path))
    handlers.extend(poco_factory_routes(files, repo_path))
    handlers.extend(poco_swagger_routes(files, repo_path))
    unique: dict[tuple[Any, ...], dict[str, Any]] = {}
    for item in handlers:
        handler = item["handler"]
        key = (
            item["method"],
            item["path"],
            handler.get("file"),
            handler.get("symbol"),
            handler.get("class"),
        )
        unique.setdefault(key, item)
    handlers = list(unique.values())
    handlers.sort(key=lambda item: (item["handler"]["file"], item["handler"]["line"], item["path"]))
    return handlers


GO_METHOD_RE = re.compile(r"\.(get|post|put|delete|patch|head|options)$", re.IGNORECASE)


def _go_text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", "replace")


def go_routes(file_entry: dict[str, Any], repo_path: Path) -> list[dict[str, Any]]:
    """Go: gin/echo/chi-роуты вида r.GET("/path", handler)."""
    path = repo_path / file_entry["file"]
    try:
        source = path.read_bytes()
    except OSError:
        return []
    tree = get_parser("go").parse(source)
    routes: list[dict[str, Any]] = []

    def walk(node: Node) -> None:
        if node.type == "call_expression":
            function = node.child_by_field_name("function")
            arguments = node.child_by_field_name("arguments")
            if function is not None and arguments is not None:
                callee = _go_text(function, source)
                if callee.lower().startswith("http."):
                    return
                match = GO_METHOD_RE.search(callee)
                if match:
                    route_path = ""
                    handler = ""
                    for child in arguments.children:
                        if child.type in {
                            "interpreted_string_literal",
                            "raw_string_literal",
                            "string_literal",
                        }:
                            if not route_path:
                                route_path = _go_text(child, source).strip('"`').strip("'")
                        elif child.type in {"identifier", "selector_expression"} and not handler:
                            handler = _go_text(child, source)
                    if route_path or handler:
                        routes.append(
                            {
                                "method": match.group(1).upper(),
                                "path": _normalize_path("", route_path),
                                "handler": {
                                    "file": file_entry["file"],
                                    "line": node.start_point.row + 1,
                                    "symbol": handler or "anonymous",
                                    "class": None,
                                    "language": "go",
                                    "framework": "Gin",
                                },
                                "source": {
                                    "file": file_entry["file"],
                                    "line": node.start_point.row + 1,
                                },
                                "framework": "Gin",
                                "confidence": 0.6,
                            }
                        )
        for child in node.children:
            walk(child)

    walk(tree.root_node)
    return routes


CSHARP_METHOD_RE = re.compile(r"\b(HttpGet|HttpPost|HttpPut|HttpDelete|HttpPatch)\b", re.IGNORECASE)


def csharp_routes(file_entry: dict[str, Any]) -> list[dict[str, Any]]:
    """C#: ASP.NET Core атрибуты [HttpGet] и т.п."""
    routes: list[dict[str, Any]] = []
    for annotation in file_entry["annotations"]:
        if annotation["owner_kind"] != "function":
            continue
        match = CSHARP_METHOD_RE.search(annotation["raw"])
        if not match:
            continue
        method = match.group(1)[4:].upper()
        path = _arg(annotation["raw"])
        routes.append(
            _handler(
                method=method,
                path=_normalize_path("", path),
                annotation=annotation,
                framework="ASP.NET Core",
                confidence=0.85,
            )
        )
        routes[-1]["handler"]["language"] = "csharp"
    return routes


CPP_ROUTE_CALL_IGNORES = {
    "jsonObject",
    "jsonArray",
    "sendJson",
    "sendError",
    "sendNoContent",
    "response.set",
}


def _cpp_text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", "replace")


def _cpp_calls(node: Node, source: bytes) -> list[str]:
    calls: list[str] = []
    for child in node.children:
        if child.type == "call_expression":
            function = child.child_by_field_name("function")
            if function is not None:
                calls.append(_cpp_text(function, source).strip())
        calls.extend(_cpp_calls(child, source))
    return calls


def _cpp_if_parts(node: Node) -> tuple[Node | None, Node | None]:
    condition = node.child_by_field_name("condition")
    if condition is None:
        condition = next(
            (child for child in node.children if child.type == "condition_clause"),
            None,
        )
    body = node.child_by_field_name("consequence") or node.child_by_field_name("body")
    if body is None:
        body = next(
            (
                child
                for child in node.children
                if child.type not in {"if", "condition_clause", "else"}
            ),
            None,
        )
    return condition, body


def _cpp_function_name(node: Node, source: bytes) -> str:
    text = _cpp_text(node, source)
    head = text.split("{", 1)[0]
    matches = re.findall(r"([A-Za-z_]\w*)\s*\(", head)
    return matches[-1] if matches else ""


def cpp_routes(file_entry: dict[str, Any], repo_path: Path) -> list[dict[str, Any]]:
    """POCO HTTPRequestHandler + dispatch(method, segments)."""
    path = repo_path / file_entry["file"]
    try:
        source = path.read_bytes()
    except OSError:
        return []
    tree = get_parser("cpp").parse(source)
    routes: list[dict[str, Any]] = []

    def visit(node: Node) -> None:
        if node.type == "class_specifier":
            class_text = _cpp_text(node, source)
            head = class_text.split("{", 1)[0]
            if re.search(r"\bHTTPRequestHandler\b(?!Factory)", head):
                name_node = node.child_by_field_name("name")
                class_name = (
                    _cpp_text(name_node, source) if name_node is not None else "HTTPHandler"
                )

                def walk_functions(parent: Node) -> None:
                    for child in parent.children:
                        if child.type == "function_definition":
                            method = _cpp_function_name(child, source)
                            if method in {"dispatch", "handleRequest"}:
                                for statement in child.children:
                                    _collect_if(statement, class_name)
                        else:
                            walk_functions(child)

                walk_functions(node)
        for child in node.children:
            visit(child)

    def _collect_if(node: Node, class_name: str) -> None:
        if node.type == "if_statement":
            condition, body = _cpp_if_parts(node)
            if condition is not None and body is not None:
                cond = _cpp_text(condition, source)
                method_match = re.search(
                    r'(?i)\bmethod\s*==\s*"(GET|POST|PUT|DELETE|PATCH)"',
                    cond,
                )
                method = method_match.group(1).upper() if method_match else ""
                if method and ("segments." in cond or "segments[" in cond):
                    calls = [
                        name
                        for name in _cpp_calls(body, source)
                        if name not in CPP_ROUTE_CALL_IGNORES
                        and "." not in name
                        and "->" not in name
                    ]
                    if calls:
                        handler = calls[0]
                        if "segments.empty()" in cond:
                            path_value = "/"
                        else:
                            size_match = re.search(r"segments\.size\(\)\s*==\s*(\d+)", cond)
                            literals = {
                                int(index): value
                                for index, value in re.findall(
                                    r'segments\[(\d+)\]\s*==\s*"([^"]+)"', cond
                                )
                            }
                            size = (
                                int(size_match.group(1))
                                if size_match
                                else (max(literals) + 1 if literals else 0)
                            )
                            parts = [literals.get(index, "{}") for index in range(size)]
                            path_value = "/" + "/".join(parts) if parts else "/"
                        routes.append(
                            {
                                "method": method,
                                "path": path_value,
                                "handler": {
                                    "file": file_entry["file"],
                                    "line": node.start_point.row + 1,
                                    "symbol": handler,
                                    "class": class_name,
                                    "language": "cpp",
                                    "framework": "POCO",
                                },
                                "source": {
                                    "file": file_entry["file"],
                                    "line": node.start_point.row + 1,
                                },
                                "framework": "POCO",
                                "confidence": 0.8,
                            }
                        )
        for child in node.children:
            _collect_if(child, class_name)

    visit(tree.root_node)
    unique: dict[tuple, dict[str, Any]] = {}
    for route in routes:
        key = (route["method"], route["path"], route["handler"]["symbol"])
        unique.setdefault(key, route)
    return list(unique.values())


def _best_class_file(candidates: list[str], source_file: str) -> str:
    """Файл класса, ближайший по каталогам к файлу, где он используется."""
    source_parts = source_file.split("/")[:-1]
    best = candidates[0]
    best_score = -1
    for candidate in candidates:
        candidate_parts = candidate.split("/")[:-1]
        score = 0
        for left, right in zip(source_parts, candidate_parts, strict=False):
            if left != right:
                break
            score += 1
        if score > best_score:
            best_score = score
            best = candidate
    return best


def poco_factory_routes(files: list[dict[str, Any]], repo_path: Path) -> list[dict[str, Any]]:
    """POCO HTTPRequestHandlerFactory: createRequestHandler → handlers по URI."""
    class_files: dict[str, list[str]] = {}
    for file_entry in files:
        if file_entry["language"] != "cpp":
            continue
        for class_name in file_entry["classes"]:
            class_files.setdefault(class_name, []).append(file_entry["file"])

    routes: list[dict[str, Any]] = []
    for file_entry in files:
        if file_entry["language"] != "cpp":
            continue
        path = repo_path / file_entry["file"]
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "HTTPRequestHandlerFactory" not in text or "createRequestHandler" not in text:
            continue
        match = re.search(
            r"createRequestHandler\s*\([^)]*\)\s*\{(.*?)\n\s*\}",
            text,
            re.DOTALL,
        )
        if match is None:
            continue
        parts = re.split(r"return\s+new\s+([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)", match.group(1))
        for index in range(1, len(parts), 2):
            condition_text = parts[index - 1]
            handler_class = parts[index].rsplit("::", 1)[-1]
            handler_file = (
                _best_class_file(class_files[handler_class], file_entry["file"])
                if handler_class in class_files
                else file_entry["file"]
            )
            paths: set[str] = set()
            paths.update(re.findall(r'hasSubstr\([^,]+,\s*"([^"]+)"\)', condition_text))
            paths.update(re.findall(r'\.find\(\s*"([^"]+)"\s*\)', condition_text))
            paths.update(re.findall(r'getURI\(\)\s*==\s*"([^"]+)"', condition_text))
            for route_path in paths:
                if not route_path.startswith("/"):
                    route_path = "/" + route_path
                routes.append(
                    {
                        "method": "ANY",
                        "path": route_path,
                        "handler": {
                            "file": handler_file,
                            "line": 1,
                            "symbol": "handleRequest",
                            "class": handler_class,
                            "language": "cpp",
                            "framework": "POCO",
                        },
                        "source": {"file": file_entry["file"], "line": 1},
                        "framework": "POCO",
                        "confidence": 0.6,
                    }
                )

    unique: dict[tuple, dict[str, Any]] = {}
    for route in routes:
        key = (route["method"], route["path"], route["handler"]["symbol"], route["handler"]["file"])
        unique.setdefault(key, route)
    return list(unique.values())


HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options"}
_SWAGGER_SKIP_DIRS = {".git", "node_modules", "vendor", "build", "dist"}


def _matching_paren(text: str, open_index: int) -> int | None:
    """Индекс закрывающей скобки для '(' с учётом строковых литералов."""
    if open_index >= len(text) or text[open_index] != "(":
        return None
    depth = 0
    quote = ""
    index = open_index
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
        elif char in {'"', "'"}:
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _swagger_operations(repo_path: Path) -> dict[str, tuple[str, str]]:
    """operationId → (HTTP-метод, путь) из swagger-файлов репозитория."""
    candidates: list[tuple[int, str, Path]] = []
    for path in repo_path.rglob("*swagger*.json"):
        try:
            if not path.is_file() or path.stat().st_size > 5_000_000:
                continue
        except OSError:
            continue
        if any(part in _SWAGGER_SKIP_DIRS for part in path.relative_to(repo_path).parts):
            continue
        priority = 0 if "resources/swagger" in str(path).replace("\\", "/") else 1
        candidates.append((priority, str(path), path))

    operations: dict[str, tuple[str, str]] = {}
    for _, _, path in sorted(candidates):
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        paths = data.get("paths")
        if not isinstance(paths, dict):
            continue
        for route_path, path_item in paths.items():
            if not isinstance(path_item, dict):
                continue
            for method, operation in path_item.items():
                if method.lower() not in HTTP_METHODS or not isinstance(operation, dict):
                    continue
                operation_id = operation.get("operationId")
                if isinstance(operation_id, str) and operation_id:
                    operations.setdefault(operation_id, (method.upper(), str(route_path)))
    return operations


def poco_swagger_routes(files: list[dict[str, Any]], repo_path: Path) -> list[dict[str, Any]]:
    """POCO-роутер, регистрирующий маршруты по operationId из Swagger.

    Поддерживает паттерн:

        router->addRoute("get_items", [](auto &req, auto &matches) {
            return new dashboards::handlers::GetItemsHandler(service);
        });

    Путь/метод берутся из swagger по operationId; старт BFS — handleRequestImpl
    класса-хендлера. Старая логика (dispatch/segments, factory/hasSubstr)
    остаётся в cpp_routes/poco_factory_routes.
    """
    operations = _swagger_operations(repo_path)
    if not operations:
        return []

    class_files: dict[str, list[str]] = {}
    methods_by_class: dict[tuple[str | None, str], list[tuple[str, dict[str, Any]]]] = {}
    for file_entry in files:
        if file_entry["language"] != "cpp":
            continue
        for class_name in file_entry["classes"]:
            class_files.setdefault(class_name, []).append(file_entry["file"])
        for method in file_entry["methods"]:
            methods_by_class.setdefault((method.get("class"), method["name"]), []).append(
                (file_entry["file"], method)
            )

    routes: list[dict[str, Any]] = []
    for file_entry in files:
        if file_entry["language"] != "cpp":
            continue
        path = repo_path / file_entry["file"]
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "addRoute" not in text:
            continue
        for match in re.finditer(r"\baddRoute\s*\(", text):
            open_index = text.find("(", match.start())
            if open_index < 0:
                continue
            end_index = _matching_paren(text, open_index)
            if end_index is None:
                continue
            arguments = text[open_index + 1 : end_index]
            operation_match = re.match(r'\s*"([^"]+)"\s*,', arguments)
            if operation_match is None:
                continue
            operation_id = operation_match.group(1)
            operation = operations.get(operation_id)
            if operation is None:
                continue
            handler_match = re.search(
                r"return\s+new\s+([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)\s*\(", arguments
            )
            if handler_match is None:
                continue
            handler_class = handler_match.group(1).rsplit("::", 1)[-1]
            candidates = class_files.get(handler_class)
            if not candidates:
                continue
            handler_file = _best_class_file(candidates, file_entry["file"])
            handler_method = None
            for method_name in ("handleRequestImpl", "handleRequest"):
                variants = methods_by_class.get((handler_class, method_name), [])
                handler_method = next(
                    (method for file_name, method in variants if file_name == handler_file),
                    None,
                )
                if handler_method is not None:
                    break
            if handler_method is None:
                for method_name in ("handleRequestImpl", "handleRequest"):
                    variants = methods_by_class.get((handler_class, method_name), [])
                    if variants:
                        handler_file, handler_method = variants[0]
                        break
            if handler_method is None:
                continue

            http_method, route_path = operation
            line = text[: match.start()].count("\n") + 1
            route: dict[str, Any] = {
                "method": http_method,
                "path": route_path,
                "handler": {
                    "file": handler_file,
                    "line": handler_method["line"],
                    "symbol": handler_method["name"],
                    "class": handler_class,
                    "language": "cpp",
                    "framework": "POCO+Swagger",
                },
                "source": {"file": file_entry["file"], "line": line},
                "framework": "POCO+Swagger",
                "confidence": 0.9,
            }
            # Generic POCO-хендлеры получают лямбду; если она напрямую зовёт
            # репозиторий/сервис, начинаем BFS с этой функции.
            if "JsonString" in handler_class:
                for dependency in re.findall(
                    r"\b(?:dashboards::)?(?:repositories|services)::\s*([A-Za-z_]\w*)\s*\(",
                    arguments,
                ):
                    variants = methods_by_class.get((None, dependency), [])
                    if variants:
                        route["start"] = {
                            "file": variants[0][0],
                            "symbol": dependency,
                            "class": None,
                        }
                        break
            routes.append(route)

    unique: dict[tuple[Any, ...], dict[str, Any]] = {}
    for route in routes:
        key = (
            route["method"],
            route["path"],
            route["handler"]["file"],
            route["handler"]["symbol"],
            route["handler"]["class"],
        )
        unique.setdefault(key, route)
    return list(unique.values())


def _cpp_class_name(node: Node, source: bytes) -> str | None:
    name = node.child_by_field_name("name")
    return _cpp_text(name, source) if name is not None else None


def _cpp_method_lines(node: Node, source: bytes, names: set[str]) -> list[tuple[str, int]]:
    """Имена и строки методов класса с заданными именами."""
    found: list[tuple[str, int]] = []
    for child in node.children:
        if child.type == "function_definition":
            name = _cpp_function_name(child, source)
            if name in names:
                found.append((name, child.start_point.row + 1))
        else:
            found.extend(_cpp_method_lines(child, source, names))
    return found


USERVER_HANDLER_METHODS = {
    "HandleRequest",
    "HandleRequestThrow",
    "HandleRequestJsonThrow",
    "HandleRequestFormThrow",
}


def userver_routes(files: list[dict[str, Any]], repo_path: Path) -> list[dict[str, Any]]:
    """userver: класс HttpHandler(Base/JsonBase) в заголовке + метод-обработчик в .cpp."""
    handler_classes: dict[str, tuple[str, str]] = {}
    for file_entry in files:
        if file_entry["language"] != "cpp":
            continue
        path = repo_path / file_entry["file"]
        try:
            source = path.read_bytes()
        except OSError:
            continue
        tree = get_parser("cpp").parse(source)

        def visit(
            node: Node,
            source: bytes = source,
            file_entry: dict[str, Any] = file_entry,
        ) -> None:
            if node.type == "class_specifier":
                text = _cpp_text(node, source)
                head = text.split("{", 1)[0]
                if re.search(r"\bHttpHandler(?:Json|Form)?Base\b", head):
                    name = _cpp_class_name(node, source)
                    if name:
                        kname = re.search(r'kName\s*=\s*["\']([^"\']+)["\']', text)
                        handler_classes[name] = (
                            kname.group(1) if kname else name,
                            file_entry["file"],
                        )
            for child in node.children:
                visit(child)

        visit(tree.root_node)

    routes: list[dict[str, Any]] = []
    for file_entry in files:
        if file_entry["language"] != "cpp":
            continue
        for method in file_entry["methods"]:
            class_name = method.get("class")
            if class_name in handler_classes and method["name"] in USERVER_HANDLER_METHODS:
                kname, _ = handler_classes[class_name]
                routes.append(
                    {
                        "method": "ANY",
                        "path": _normalize_path("", "/" + kname),
                        "handler": {
                            "file": method["file"],
                            "line": method["line"],
                            "symbol": method["name"],
                            "class": class_name,
                            "language": "cpp",
                            "framework": "userver",
                        },
                        "source": {"file": method["file"], "line": method["line"]},
                        "framework": "userver",
                        "confidence": 0.7,
                    }
                )
    return routes


def boost_routes(file_entry: dict[str, Any], repo_path: Path) -> list[dict[str, Any]]:
    """boost::asio / boost::beast: функция handle_request(http::request)."""
    path = repo_path / file_entry["file"]
    try:
        source = path.read_bytes()
    except OSError:
        return []
    tree = get_parser("cpp").parse(source)
    routes: list[dict[str, Any]] = []

    def visit(node: Node) -> None:
        if node.type == "function_definition":
            head = _cpp_text(node, source).split("{", 1)[0]
            if re.search(r"\bhandle_request\s*\(", head) and re.search(
                r"http::(?:request|response|verb)", head
            ):
                routes.append(
                    {
                        "method": "ANY",
                        "path": "/",
                        "handler": {
                            "file": file_entry["file"],
                            "line": node.start_point.row + 1,
                            "symbol": "handle_request",
                            "class": None,
                            "language": "cpp",
                            "framework": "boost::asio",
                        },
                        "source": {
                            "file": file_entry["file"],
                            "line": node.start_point.row + 1,
                        },
                        "framework": "boost::asio",
                        "confidence": 0.6,
                    }
                )
        for child in node.children:
            visit(child)

    visit(tree.root_node)
    return routes


CONSUMER_TOPIC_RE = re.compile(
    "(?:topics|queues|destination|value|pattern)\\s*=\\s*['\"]([^'\"]+)['\"]"
)


def _consumer_topic(raw: str) -> str:
    match = CONSUMER_TOPIC_RE.search(raw)
    if match:
        return match.group(1)
    match = re.search("['\"]([^'\"]+)['\"]", raw)
    return match.group(1) if match else ""


_MQ_IMPORT_MARKERS = {
    "rabbitmq": ("pika", "aio_pika", "aio-pika", "amqp"),
    "kafka": ("confluent_kafka", "aiokafka", "kafkapython", "kafka"),
}


def _mq_kind_from_imports(imports: str) -> str | None:
    text = imports.lower()
    for kind, markers in _MQ_IMPORT_MARKERS.items():
        if any(marker in text for marker in markers):
            return kind
    return None


def _mq_calls_consumers(file_entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Консьюмеры MQ-библиотек (pika basic_consume, confluent_kafka subscribe)."""
    kind = _mq_kind_from_imports(" ".join(file_entry.get("imports", [])))
    if kind is None:
        return []
    consumers: list[dict[str, Any]] = []
    for call in file_entry.get("calls", []):
        callee = str(call.get("callee") or "").lower()
        if kind == "rabbitmq":
            if not callee.endswith(("basic_consume", "consume")):
                continue
        elif not callee.endswith("subscribe"):
            continue
        literals = [
            str(value).strip("'\"") for value in call.get("literals") or [] if str(value).strip()
        ]
        topic = literals[0] if literals else ""
        consumers.append(
            {
                "kind": kind,
                "operation": f"CONSUME {topic}" if topic else f"CONSUME {kind}",
                "topic": topic,
                "handler": {
                    "file": call["file"],
                    "line": call["line"],
                    "symbol": call.get("caller") or "",
                    "class": call.get("owner_class"),
                    "language": file_entry["language"],
                    "framework": kind,
                },
                "source": {"file": call["file"], "line": call["line"]},
            }
        )
    return consumers


def build_consumers(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """MQ-консьюмеры (RabbitMQ/JMS/Kafka/NATS/Celery) как старт цепочки."""
    consumers: list[dict[str, Any]] = []
    for file_entry in files:
        language = file_entry["language"]
        for annotation in file_entry["annotations"]:
            if annotation["owner_kind"] != "function":
                continue
            match = CONSUMER_ANNOTATION_RE.search(annotation["raw"])
            if not match:
                continue
            marker = match.group(1).lower()
            kind = CONSUMER_KIND_BY_ANNOTATION.get(marker, "mq")
            topic = _consumer_topic(annotation["raw"])
            consumers.append(
                {
                    "kind": kind,
                    "operation": f"CONSUME {topic}" if topic else f"CONSUME {kind}",
                    "topic": topic,
                    "handler": {
                        "file": annotation["file"],
                        "line": annotation["line"],
                        "symbol": annotation["owner"],
                        "class": annotation.get("owner_class"),
                        "language": language,
                        "framework": marker,
                    },
                    "source": {"file": annotation["file"], "line": annotation["line"]},
                }
            )
        consumers.extend(_mq_calls_consumers(file_entry))
    return consumers
