"""Структурированные цепочки вызовов: entry + упорядоченные шаги."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

PROTOCOL_BY_SOURCE = {
    "http": "rest",
    "grpc": "grpc",
    "soap": "soap",
    "rabbitmq": "rabbit",
    "kafka": "kafka",
}

TECHNOLOGY_BY_KIND = {
    "http": "rest",
    "grpc": "grpc",
    "soap": "soap",
    "rabbitmq": "rabbit",
    "kafka": "kafka",
    "postgresql": "postgresql",
    "mysql": "mysql",
    "mongodb": "mongodb",
    "redis": "redis",
    "clickhouse": "clickhouse",
    "neo4j": "neo4j",
    "database": "database",
    "s3": "s3",
}

_IGNORE_TOKENS = {
    "get",
    "set",
    "list",
    "save",
    "delete",
    "create",
    "update",
    "find",
    "by",
    "all",
    "from",
    "select",
    "where",
    "order",
    "into",
    "values",
    "template",
    "exchange",
    "execute",
    "run",
    "commit",
    "service",
    "repository",
    "controller",
    "client",
    "key",
    "value",
    "ops",
    "for",
    "object",
    "message",
    "send",
    "sendmessage",
    "query",
    "insert",
    "return",
    "id",
    "name",
    "properties",
    "count",
    "minio",
    "redis",
    "mongo",
    "kafka",
    "rabbit",
    "postgresql",
    "http",
    "https",
    "schema",
    "table",
    "join",
    "and",
    "or",
    "not",
    "null",
    "true",
    "false",
    "row",
    "rows",
    "conn",
    "cur",
}


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _candidates(token: str) -> list[str]:
    base = _normalize(token)
    values = [base]
    if base.endswith("s") and len(base) > 3:
        values.append(base[:-1])
    return values


_DB_KINDS = {
    "postgresql",
    "mysql",
    "mariadb",
    "clickhouse",
    "database",
    "oracle",
    "mssql",
    "sqlite",
}
_MQ_KINDS = {"rabbitmq", "rabbit", "kafka", "jms", "nats", "sqs", "pubsub"}
_SQL_RE = re.compile(
    r"\b(select|insert|update|delete|merge|from|where|join|values|into|create|alter|truncate)\b",
    re.IGNORECASE,
)


_QUOTES = ('"""', "'''", '"', "'", "`")
_QUOTE_ALT = "|".join(re.escape(item) for item in _QUOTES)
_STRING_WRAP_RE = re.compile(f"^(?:{_QUOTE_ALT})|(?:{_QUOTE_ALT})$")
_PREFIX_RE = re.compile(r"^[rRbBfFuU]{1,2}(?=[\"\'`])")


def _clean_literal(text: str) -> str:
    value = text.strip()
    value = _PREFIX_RE.sub("", value)
    value = _STRING_WRAP_RE.sub("", value)
    value = _STRING_WRAP_RE.sub("", value)
    return " ".join(value.split())


def _literal_identification(kind: str, targets: list[str]) -> str | None:
    """Литерал — идентификация только если подходит технологии, а не произвольный аргумент."""
    for literal in targets:
        text = _clean_literal(literal)
        if not text:
            continue
        if kind in _DB_KINDS:
            if _SQL_RE.search(text):
                return text[:200]
        elif kind in _MQ_KINDS:
            if " " not in text and len(text) >= 4:
                return text
        elif kind in {"redis", "memcached"}:
            if ":" in text or len(text) >= 8:
                return text[:200]
        elif kind in {"mongodb", "elasticsearch", "neo4j"}:
            if len(text) >= 8:
                return text[:200]
        elif kind == "s3":
            if len(text) >= 4:
                return text[:200]
    return None


def _identification(output: dict[str, Any]) -> str:
    urls = output.get("urls") or []
    if urls:
        return str(urls[0])
    kind = str(output.get("kind") or "")
    targets = [
        item for item in output.get("targets") or [] if isinstance(item, str) and item.strip()
    ]
    literal = _literal_identification(kind, targets)
    if literal is not None:
        return literal
    # Для вызовов-репозиториев/библиотек без SQL/URL/ключа идентификация — сам метод.
    return output.get("callee") or ""


def _model_ref(
    callee: str | None, identification: str, models: list[dict[str, Any]]
) -> dict[str, str] | None:
    tokens: set[str] = set()
    for part in re.split(r"[.\->:()]", callee or ""):
        tokens.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", part))
    tokens.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", identification or ""))
    norm_models = {_normalize(str(item["name"])): item for item in models if item.get("name")}
    for token in tokens:
        for candidate in _candidates(token):
            if candidate in _IGNORE_TOKENS:
                continue
            matched = norm_models.get(candidate)
            if matched is not None:
                return {"name": str(matched["name"]), "source": str(matched.get("source") or "ast")}
    return None


def build_call_chains(
    api_flows: list[dict[str, Any]],
    data_models: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Группирует потоки по входной точке и строит упорядоченные шаги."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for flow in api_flows:
        service = str(flow["input"].get("service") or "")
        groups[(service, str(flow["input"]["operation"]))].append(flow)

    chains: list[dict[str, Any]] = []
    for (service, operation), flows in groups.items():
        ordered = sorted(
            flows,
            key=lambda item: (str(item["output"]["file"]), int(item["output"]["line"])),
        )
        entry_input = ordered[0]["input"]
        handler = entry_input.get("handler") or {}
        entry = {
            "protocol": PROTOCOL_BY_SOURCE.get(entry_input.get("source"), "rest"),
            "identification": operation,
            "file": handler.get("file"),
            "line": handler.get("line"),
            "service": service or None,
        }
        steps: list[dict[str, Any]] = []
        for index, flow in enumerate(ordered, 1):
            output = flow["output"]
            identification = _identification(output)
            steps.append(
                {
                    "number": index,
                    "technology": TECHNOLOGY_BY_KIND.get(
                        output.get("kind"), output.get("kind") or "unknown"
                    ),
                    "identification": identification,
                    "data_model": _model_ref(
                        output.get("callee"), identification, data_models or []
                    ),
                    "file": output.get("file"),
                    "line": output.get("line"),
                    "callee": output.get("callee"),
                }
            )
        chains.append({"entry": entry, "steps": steps})

    chains.sort(
        key=lambda item: (
            item["entry"].get("service") or "",
            item["entry"].get("identification") or "",
        )
    )
    return chains
