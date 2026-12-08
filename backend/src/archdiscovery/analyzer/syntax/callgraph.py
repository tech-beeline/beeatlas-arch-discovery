"""P2: call graph handler → outbound HTTP/gRPC/GraphQL-кандидат."""

from __future__ import annotations

import re
from collections import defaultdict, deque
from typing import Any

from archdiscovery.analyzer.syntax.markers import (
    CACHE_RECEIVER_RE,
    EXTERNAL_PATTERNS,
    GENERIC_EXTERNAL_METHODS,
    HTTP_CLIENT_MARKERS,
    IMPORT_PATTERNS,
)

MAX_DEPTH = 6

# Вторичная эвристика: классы-обёртки "<Технология><Suffix>" (PostgresStore,
# RedisCache, KafkaProducer) считаются обращением к технологии. Голые имена
# технологий (PostgreSQL, MongoDB, Redis, KafkaCluster) — нет.
_TECH_WORDS = (
    (r"postgres(?:ql)?", "postgresql"),
    (r"mongo(?:db)?", "mongodb"),
    (r"redis", "redis"),
    (r"kafka", "kafka"),
    (r"rabbit(?:mq)?", "rabbitmq"),
    (r"mysql", "mysql"),
    (r"mariadb", "mysql"),
    (r"clickhouse", "clickhouse"),
    (r"neo4j", "neo4j"),
)
_TECH_SUFFIX_ALT = (
    "store|repository|repo|client|connection|conn|pool|cache|producer|consumer|"
    "template|session|dao|mapper|gateway|adapter|manager"
)
_TECH_WRAPPER_RES = tuple(
    (kind, re.compile(rf"(?:{word})(?:{_TECH_SUFFIX_ALT})", re.IGNORECASE))
    for word, kind in _TECH_WORDS
)

# Операции, характерные и для коллекций (list/set/dict), а не только для БД.
_COLLECTION_METHODS = {"add", "update", "put", "push", "append", "extend", "pop", "remove", "clear"}
_COLLECTION_TYPES = {
    "list",
    "set",
    "dict",
    "map",
    "vec",
    "vector",
    "hashmap",
    "hashset",
    "array",
    "deque",
    "collection",
    "sequence",
    "iterable",
    "tuple",
    "slice",
    "queue",
    "list<t>",
    "set<t>",
    "dict<k,v>",
}
# Имена receiver'ов, которые почти всегда являются объектами доступа к БД.
_DB_RECEIVER_WORDS = {
    "session",
    "db",
    "database",
    "context",
    "dbcontext",
    "entitymanager",
    "em",
    "repository",
    "repo",
    "dao",
    "connection",
    "conn",
    "cursor",
    "cur",
    "transaction",
    "tx",
    "jdbc",
    "template",
    "client",
    "store",
    "manager",
    "mapper",
    "statement",
    "command",
    "pool",
}
_COLLECTION_NAMES = {"children", "people", "data"}

# Receiver'ы, которые почти всегда являются MQ-клиентами (producer/consumer).
# Методы-аксессоры исключений: не внешние вызовы (e.what/displayText/...).
_EXCEPTION_ACCESSORS = {
    "what",
    "displaytext",
    "message",
    "reason",
    "tostring",
    "to_string",
    "errorcode",
    "errorstring",
}

_MQ_RECEIVER_WORDS = {
    "producer",
    "consumer",
    "publisher",
    "subscriber",
    "kafkaproducer",
    "kafkaconsumer",
    "rabbitproducer",
    "rabbitconsumer",
    "jmsproducer",
    "jmsconsumer",
}


def _receiver_name(receiver: str, chained: bool = False) -> str:
    value = (receiver or "").strip()
    if chained:
        # x.setdefault(...).add -> базовый объект x (receiver усечён до "x.setdefault")
        match = re.match(r"([A-Za-z_]\w*)", value)
        return match.group(1).lower() if match else ""
    return re.split(r"[.\[\]]", value)[-1].lower()


def _resolve_receiver_type(types: dict[str, str], callee: str) -> str | None:
    """Тип receiver'а: полное имя, последний сегмент, без '_', либо база цепочки."""
    receiver = _receiver(callee)
    if not receiver:
        return None
    candidates = [receiver]
    last = re.split(r"[.\[\]]", receiver)[-1]
    candidates.extend([last, last.lstrip("_")])
    base = re.match(r"([A-Za-z_]\w*)", receiver.strip())
    if base:
        candidates.append(base.group(1))
    for candidate in candidates:
        if candidate and candidate in types:
            return types[candidate]
    return None


def _singular(name: str) -> str:
    if name.endswith("ies") and len(name) > 4:
        return name[:-3] + "y"
    if name.endswith("s") and len(name) > 3:
        return name[:-1]
    return name


def _is_collection_receiver(
    receiver: str, receiver_type: str | None, chained: bool = False
) -> bool:
    """Локальная коллекция (list/set/dict/…) — не объект доступа к внешней системе."""
    name = _receiver_name(receiver, chained)
    if receiver_type:
        base = re.split(
            r"[<\[\s]", receiver_type.lower().replace("*", "").replace("&", "").strip()
        )[0]
        if base in _COLLECTION_TYPES:
            return True
    if name in _COLLECTION_TYPES or name in _COLLECTION_NAMES:
        return True
    singular = _singular(name)
    if singular in _DB_RECEIVER_WORDS:
        return False
    return name.endswith("s") and len(name) > 3


def _last(callee: str) -> str:
    name = re.split(r"\.|->|::", callee.strip())[-1]
    return name.split("(")[0].strip()


def _receiver(callee: str) -> str:
    parts = re.split(r"\.|->", callee.strip())
    return ".".join(parts[:-1]).split("(")[0].strip()


_WORD_MARKER_RE: dict[str, re.Pattern[str]] = {}


POCO_HTTP_TYPES = {"httpclientsession", "httpsclientsession"}


def _http_like(
    call: dict[str, Any],
    receiver_type: str | None = None,
    source_file: dict[str, Any] | None = None,
) -> bool:
    callee = call["callee"].lower()
    if call.get("http_client_like"):
        return True
    # POCO: sendRequest/receiveResponse — HTTP только когда receiver реально
    # имеет тип HTTPClientSession/HTTPSClientSession (не по имени метода).
    type_name = (receiver_type or "").lower()
    if type_name in POCO_HTTP_TYPES:
        return True
    method = _last(call["callee"]).lower()
    if method in {"createsession", "createclientsession"} and "httpsessionfactory" in callee:
        imports = " ".join((source_file or {}).get("imports", [])).lower()
        if "poco/net/httpsessionfactory" in imports or "poco::net::httpsessionfactory" in imports:
            return True
    for marker in HTTP_CLIENT_MARKERS:
        value = marker.lower()
        if re.fullmatch(r"[a-z0-9_]+", value):
            # Короткие/словарные маркеры (got, ky, fetch) ищем по границе слова:
            # иначе "got" совпадает с "mongo*T*emplate" и даёт ложный HTTP.
            pattern = _WORD_MARKER_RE.get(value)
            if pattern is None:
                pattern = re.compile(rf"(?<![\w]){re.escape(value)}(?![\w])")
                _WORD_MARKER_RE[value] = pattern
            if pattern.search(callee):
                return True
        elif value in callee:
            # Маркеры с пунктуацией (http.get, cpr::, urllib.request) — точное вхождение.
            return True
    return False


def _client_classes(files: list[dict[str, Any]]) -> set[str]:
    classes: set[str] = set()
    for file_entry in files:
        for annotation in file_entry["annotations"]:
            raw = annotation["raw"].lower()
            if annotation["owner_kind"] != "class":
                continue
            if raw.startswith("@feignclient") or raw.startswith("@httpclient"):
                classes.add(annotation["owner"])
    return classes


def _method_key(method: dict[str, Any]) -> tuple[str, str | None, str]:
    return (method["file"], method.get("class"), method["name"])


def _targets_for(
    call: dict[str, Any],
    method: dict[str, Any],
    by_name: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    name = _last(call["callee"])
    candidates = by_name.get(name, [])
    if not candidates:
        return []
    receiver = _receiver(call["callee"])
    if receiver.startswith(("this.", "self.")):
        receiver = receiver.split(".", 1)[1]
    type_name = (method.get("types") or {}).get(receiver)
    if type_name:
        exact = [item for item in candidates if item.get("class") == type_name]
        # Тип известен, но его реализации нет в индексе (внешняя библиотека):
        # не подменяем вызов случайным одноимённым методом.
        return exact
    if receiver:
        exact = [item for item in candidates if item.get("class") == receiver]
        if exact:
            return exact
        if receiver in {"this", "self"}:
            return [item for item in candidates if item.get("class") == method.get("class")]
        return candidates if len(candidates) == 1 else []
    same_class = [item for item in candidates if item.get("class") == method.get("class")]
    return same_class or (candidates if len(candidates) == 1 else [])


def _external_kind(
    call: dict[str, Any],
    source_file: dict[str, Any],
    targets: list[dict[str, Any]],
    files_by_path: dict[str, dict[str, Any]],
    receiver_type: str | None = None,
    project_sql_kind: str = "database",
) -> str | None:
    if call.get("sql"):
        return call.get("sql_kind") or project_sql_kind
    if _http_like(call, receiver_type, source_file):
        return "http"
    callee = call["callee"]
    if _last(callee).lower() in _EXCEPTION_ACCESSORS:
        return None
    # Импорты чужого файла не делают любой вызов внешним: учитываем
    # callee, имена target-классов и тип приёмника (например, *Repository/*Client,
    # storages::postgres::ClusterPtr).
    target_text = " ".join(str(item.get("class") or "") for item in targets)
    haystack = f"{callee} {target_text} {receiver_type or ''}"
    for kind, pattern in EXTERNAL_PATTERNS:
        if pattern.search(haystack):
            return kind
    for kind, pattern in _TECH_WRAPPER_RES:
        if pattern.search(haystack):
            return kind
    method = _last(callee).lower()
    receiver = _receiver(callee)
    imports = " ".join(source_file.get("imports", []))
    imports_lower = imports.lower()
    if source_file.get("uses_amqp"):
        imports += " amqp"
    # producer.flush()/consumer.poll() и подобные: receiver — MQ-клиент, kind по импорту.
    if receiver and _receiver_name(receiver, chained="(" in callee) in _MQ_RECEIVER_WORDS:
        for kind, pattern in IMPORT_PATTERNS:
            if kind in {"kafka", "rabbitmq"} and pattern.search(imports):
                return kind
    allowed = GENERIC_EXTERNAL_METHODS.get(method)
    if allowed:
        # Generic-метод должен вызываться на объекте: голый Query()/add() — не БД.
        if not receiver:
            return None
        # Коллекция (projects.add, containers.update, …) — не внешний вызов.
        if method in _COLLECTION_METHODS and _is_collection_receiver(
            receiver, receiver_type, chained="(" in callee
        ):
            return None
        # Для cache-методов (get/set/hget/...) требуем redis/memcached-приёмник:
        # jsonNode.get("field") — это Jackson, а не Redis.
        if {"redis", "memcached"} & allowed and not CACHE_RECEIVER_RE.search(receiver):
            allowed = allowed - {"redis", "memcached"}
        for kind, pattern in (*IMPORT_PATTERNS, *EXTERNAL_PATTERNS):
            if kind in allowed and pattern.search(imports):
                if (
                    kind == "database"
                    and project_sql_kind == "postgresql"
                    and ("poco/data" in imports_lower or "poco::data" in imports_lower)
                ):
                    return project_sql_kind
                return kind
    return None


def build_outbound_calls(
    files: list[dict[str, Any]],
    handlers: list[dict[str, Any]],
    consumers: list[dict[str, Any]] | None = None,
    project_sql_kind: str = "database",
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for handler in handlers:
        entry = {
            "operation": f"{handler['method']} {handler['path']}",
            "source": "http",
            "handler": handler["handler"],
        }
        if handler.get("start"):
            # Для generic POCO-хендлеров старт BFS может быть в лямбде/репозитории.
            entry["start"] = handler["start"]
        entries.append(entry)
    for consumer in consumers or []:
        entries.append(
            {
                "operation": consumer["operation"],
                "source": consumer["kind"],
                "handler": consumer["handler"],
            }
        )

    methods = [method for item in files for method in item["methods"]]
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for method in methods:
        by_name[method["name"]].append(method)

    calls_by_owner: dict[tuple[str, str | None, str], list[dict[str, Any]]] = defaultdict(list)
    for file_entry in files:
        for call in file_entry["calls"]:
            owner = (file_entry["file"], call.get("owner_class"), call["caller"])
            calls_by_owner[owner].append(call)

    client_classes = _client_classes(files)
    files_by_path = {item["file"]: item for item in files}
    outbound: list[dict[str, Any]] = []

    for entry in entries:
        start_spec = entry.get("start") or entry["handler"]
        handler_symbol = start_spec["symbol"]
        handler_class = start_spec.get("class")
        handler_file = start_spec["file"]
        start = next(
            (
                method
                for method in methods
                if method["file"] == handler_file
                and method["name"] == handler_symbol
                and (handler_class is None or method.get("class") == handler_class)
            ),
            None,
        )
        if start is None:
            if handler_symbol:
                continue
            # Модульный скрипт (нет функции): обходим вызовы верхнего уровня.
            start = {
                "file": handler_file,
                "name": "",
                "class": None,
                "line": 1,
                "types": {},
            }

        queue: deque[tuple[dict[str, Any], list[dict[str, Any]]]] = deque([(start, [start])])
        visited_methods = {_method_key(start)}
        seen_outbound: set[tuple[Any, ...]] = set()
        while queue and len(seen_outbound) < 50:
            method, path = queue.popleft()
            if len(path) > MAX_DEPTH:
                continue
            for call in calls_by_owner.get(_method_key(method), []):
                targets = _targets_for(call, method, by_name)
                terminal_class = any(target.get("class") in client_classes for target in targets)
                receiver_type = _resolve_receiver_type(method.get("types") or {}, call["callee"])
                external_kind = _external_kind(
                    call,
                    files_by_path.get(method["file"], {}),
                    targets,
                    files_by_path,
                    receiver_type,
                    project_sql_kind,
                )
                if external_kind is not None or terminal_class:
                    outbound_key: tuple[Any, ...] = (
                        call["file"],
                        call["line"],
                        call["callee"],
                        path[-1]["file"],
                        path[-1]["line"],
                    )
                    if outbound_key in seen_outbound:
                        continue
                    seen_outbound.add(outbound_key)
                    outbound.append(
                        {
                            "input": {
                                "operation": entry["operation"],
                                "source": entry["source"],
                                "handler": entry["handler"],
                            },
                            "path": [
                                {
                                    "symbol": item["name"],
                                    "class": item.get("class"),
                                    "file": item["file"],
                                    "line": item["line"],
                                }
                                for item in path
                            ],
                            "output": {
                                "callee": call["callee"],
                                "file": call["file"],
                                "line": call["line"],
                                "urls": call.get("urls", []),
                                "targets": call.get("literals", [])[:5],
                                "kind": external_kind or "http",
                            },
                            "confidence": 0.75 if call.get("urls") else 0.65,
                            "status": "partial",
                        }
                    )
                    continue
                for target in targets:
                    key = _method_key(target)
                    if key in visited_methods:
                        continue
                    visited_methods.add(key)
                    queue.append((target, [*path, target]))

    # Дедупликация одинаковых путей.
    unique: dict[tuple[Any, ...], dict[str, Any]] = {}
    for item in outbound:
        unique_key: tuple[Any, ...] = (
            item["input"]["operation"],
            tuple((step["file"], step["line"], step["symbol"]) for step in item["path"]),
            item["output"]["file"],
            item["output"]["line"],
        )
        unique.setdefault(unique_key, item)
    return list(unique.values())
