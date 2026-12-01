from archdiscovery.analyzer.syntax.callgraph import _external_kind


def kind(callee: str, receiver_type: str | None = None, imports: list[str] | None = None):
    return _external_kind(
        {"callee": callee, "urls": [], "literals": [], "line": 1, "file": "x.py"},
        {"imports": imports or []},
        [],
        {},
        receiver_type,
    )


def test_terraform_provider_classes_are_not_external() -> None:
    # Terraform-модели: только название технологии, обращений к драйверу нет.
    assert kind("PostgreSQL().check_errors") is None
    assert kind("PostgreSQL().parse") is None
    assert kind("MongoDB().check_errors") is None
    assert kind("MongoDB().parse") is None
    assert kind("Redis().check_errors") is None
    assert kind("Redis().parse") is None
    assert kind("KafkaCluster().check_errors") is None
    assert kind("KafkaCluster().parse") is None
    assert kind("ClickHouse().parse") is None


def test_driver_library_calls_are_external() -> None:
    assert kind("psycopg2.connect") == "postgresql"
    assert kind("asyncpg.connect") == "postgresql"
    assert kind("jdbcTemplate.query") == "postgresql"
    assert kind("storage_->Execute", "storages::postgres::ClusterPtr") == "postgresql"
    assert kind("redis.Redis().get") == "redis"
    assert kind("redisTemplate.opsForValue") == "redis"
    assert kind("cache_->Get(key, redis_cc_).Get") == "redis"
    assert kind("pymongo.MongoClient") == "mongodb"
    assert kind("mongoTemplate.find") == "mongodb"
    assert kind("kafkaTemplate.send") == "kafka"
    assert kind("KafkaProducer") == "kafka"
    assert kind("pymysql.connect") == "mysql"


def test_tech_wrapper_classes_are_external() -> None:
    # Классы-обёртки "<Технология><Suffix>" — это реальные адаптеры.
    assert kind("store.createUser", "PostgresStore") == "postgresql"
    assert kind("cache.set", "RedisCache") == "redis"
    assert kind("producer.publish", "KafkaProducer") == "kafka"


def test_collection_receiver_is_not_external() -> None:
    imports = ["import postgres"]
    # projects/resources — локальные коллекции, add/append не обращаются к БД.
    assert kind("projects.add", imports=imports) is None
    assert kind("resources.append", imports=imports) is None
    assert kind("containers.add", imports=imports) is None
    assert kind("children.add", imports=imports) is None


def test_bare_helper_is_not_external() -> None:
    # Query() из FastAPI — не запрос к БД (нет receiver).
    assert kind("Query", imports=["import postgres"]) is None


def test_db_receiver_still_external() -> None:
    imports = ["import postgres"]
    assert kind("session.add", "Session", imports) == "postgresql"
    assert kind("self._session.add", "Session", imports) == "postgresql"
    assert kind("session.query", "Session", imports) == "postgresql"
    assert kind("jdbcTemplate.update", imports=imports) == "postgresql"


def test_collection_type_receiver_is_not_external() -> None:
    imports = ["import postgres"]
    assert kind("seen.add", "Set", imports) is None
    assert kind("callers.setdefault(ds, set()).add", "Dict", imports) is None
    # без типа, но по базовому имени цепочки (множественное число)
    assert kind("callers_from_external_ss.setdefault(ds, set()).add", None, imports) is None


def test_resolve_receiver_type_through_chain() -> None:
    from archdiscovery.analyzer.syntax.callgraph import _resolve_receiver_type

    types = {"callers": "Dict", "session": "Session", "_session": "Session"}
    assert _resolve_receiver_type(types, "callers.setdefault(x, set()).add") == "Dict"
    assert _resolve_receiver_type(types, "self._session.add") == "Session"


def test_nested_function_inherits_enclosing_types(tmp_path) -> None:
    from archdiscovery.analyzer.syntax.index import analyze_file

    path = tmp_path / "a.py"
    path.write_text(
        "def outer() -> None:\n"
        "    seen: Set[str] = set()\n"
        "    def inner(rid: str) -> None:\n"
        "        seen.add(rid)\n",
        encoding="utf-8",
    )
    result = analyze_file(path, tmp_path)
    inner = next(item for item in result["methods"] if item["name"] == "inner")
    assert inner["types"].get("seen") == "Set"


def test_amqp_cpp_publish_is_rabbitmq() -> None:
    # AMQP-CPP: файл использует AMQP::, вызов channel->publish → rabbitmq.
    from archdiscovery.analyzer.syntax.callgraph import _external_kind

    kind = _external_kind(
        {"callee": "channel->publish", "urls": [], "literals": []},
        {"imports": [], "uses_amqp": True},
        [],
        {},
        None,
    )
    assert kind == "rabbitmq"
