# Как резолвятся API-flow

Документ описывает фактический алгоритм **API-flow**: как из исходного кода получается
массив `api_flows` — «входная операция → цепочка вызовов → внешний вызов» — и как этот
механизм устроен, что запускает анализ, какие модули и маркеры используются и как его
расширять под новые языки/фреймворки.

Связанные документы:

- [ADR-0023: Tree-sitter syntax-index](adr/0023-tree-sitter-syntax.md)
- [ADR-0024: call graph handler → outbound](adr/0024-outbound-callgraph.md)
- [ADR-0025: не-HTTP внешние вызовы](adr/0025-external-services-flow.md)
- [ADR-0026: C++/POCO в API-flow](adr/0026-poco-cpp.md)
- [ADR-0029: анализ модели данных](adr/0029-data-model-analysis.md)
- [ADR-0030: цепочки вызовов](adr/0030-call-chains.md)
- [План API-flow](plan/api-flow-analysis.md)

---

## 1. Что такое `api_flows`

`api_flows` — список «потоков». Каждый поток отвечает на вопрос: **когда вызывается
входная операция, куда в итоге уходит вызов** (HTTP-сервис, БД, кэш, очередь, object
storage, search-индекс и т.д.).

```json
{
  "input": {
    "operation": "POST /orders/{}/pay",
    "source": "http",
    "service": "products-service",
    "handler": { "file": "OrderController.java", "line": 42, "symbol": "pay" }
  },
  "path": [
    { "symbol": "pay", "class": "OrderController", "file": "OrderController.java", "line": 42 },
    { "symbol": "charge", "class": "BillingService", "file": "BillingService.java", "line": 17 }
  ],
  "output": {
    "callee": "restTemplate.exchange",
    "file": "BillingClient.java",
    "line": 57,
    "urls": ["/api/v1/invoices"],
    "targets": [],
    "kind": "http"
  },
  "confidence": 0.75,
  "status": "partial"
}
```

Поля:

| Поле | Значение |
|---|---|
| `input.operation` | нормализованная входная операция: `METHOD /path` для HTTP, `CONSUME <topic>` для MQ |
| `input.source` | тип входной точки: `http`, `rabbitmq`, `kafka`, `jms`, `nats`, `celery`, `mq` |
| `input.service` | сервис, выставляющий интерфейс (проставляется в отчёте, см. §7.3) |
| `input.handler` | файл/строка/symbol входного метода |
| `path` | цепочка методов от входной точки до внешнего вызова |
| `output` | внешний вызов: callee, файл/строка, URL-литералы, string-литералы, `kind` |
| `confidence` / `status` | оценка достоверности (`partial` до P3) |

---

## 2. Триггеры: когда запускается анализ

API-flow строится **внутри** общего пайплайна анализа репозитория
(`services/pipeline.py`), а не отдельным шагом.

1. Пользователь создаёт проект и запускает анализ (`POST /api/projects/{id}/runs`).
2. Очередь задач (PostgreSQL, один воркер) берёт запуск и выполняет
   `execute_run`: клон → `detect_technologies` → анализаторы.
3. `detect_technologies` определяет языки (`Python`, `Java`,
   `JavaScript/TypeScript`, `C++`, `C`, `C#`, `Go`, ...).
4. По списку языков пайплайн вызывает **syntax-анализатор**
   (`dispatch_syntax_analyzer`), если найден хотя бы один из поддерживаемых языков.
   Маппинг — `SYNTAX_LANGUAGES`:

```text
Java                → java
JavaScript/TS       → typescript
Python              → python
C++                 → cpp
C                   → c
C#                  → csharp
Go                  → go
```

5. syntax-анализатор пишет artifact `syntax.json`, из которого
   `outbound_calls` затем попадают в единый отчёт как `api_flows`.

Дополнительно, для «старых» запусков, где снапшот отчёта уже сохранён,
`services/report.py` **лениво** подставляет `api_flows` из artifact `syntax` при каждом
чтении `GET /api/runs/{id}/report`.

---

## 3. Анализаторы и что они используют

API-flow базируется на **Tree-sitter** (syntax-index + call graph). Другие анализаторы
не участвуют напрямую в построении `api_flows`, но дополняют картину:

| Анализатор | Роль | Отношение к api_flows |
|---|---|---|
| **Tree-sitter syntax-index** | routes/handlers/consumers, методы, вызовы, типы | **основной источник `api_flows`** |
| ArchGuard scanner | семантический анализ (Java/Kotlin/C#/TS/Python/Go), API/БД | дополняет покрытие, не строит `api_flows` |
| doxygen / C++ | include-граф, call-граф C++ | дополняет C++ покрытие |
| frontend analyzer | React API-index, routes/ui-flows | отдельный artifact, не `api_flows` |
| annotations/openapi/grpc/graphql | каталог API (`report.api`) | источник маппинга `operation → service` (§7.3) |

Модули Tree-sitter (пакет `archdiscovery.analyzer.syntax`):

| Файл | Назначение |
|---|---|
| [`markers.py`](../backend/src/archdiscovery/analyzer/syntax/markers.py) | все маркеры: HTTP-клиенты, внешние системы, generic-методы, консьюмеры, кэш-приёмники |
| [`index.py`](../backend/src/archdiscovery/analyzer/syntax/index.py) | syntax-index: imports/классы/методы/аннотации/вызовы/типы |
| [`routes.py`](../backend/src/archdiscovery/analyzer/syntax/routes.py) | HTTP-handler'ы и MQ-консьюмеры (стартовые точки) |
| [`callgraph.py`](../backend/src/archdiscovery/analyzer/syntax/callgraph.py) | BFS по call graph + классификация внешнего вызова |
| [`datamodel.py`](../backend/src/archdiscovery/analyzer/syntax/datamodel.py) | S2: модель данных из AST |
| [`shape.py`](../backend/src/archdiscovery/analyzer/syntax/shape.py) | S3: inline-shape из сериализации |
| [`link.py`](../backend/src/archdiscovery/analyzer/syntax/link.py) | S2-линки handler → request/response DTO |
| [`analyze.py`](../backend/src/archdiscovery/analyzer/syntax/analyze.py) | сборка artifact `syntax` |

Плюс:

- [`pipeline/report.py`](../backend/src/archdiscovery/pipeline/report.py) — `api_flows`
  в отчёте + `input.service`;
- [`pipeline/schema_datamodel.py`](../backend/src/archdiscovery/pipeline/schema_datamodel.py) —
  S1-модели и линки из OpenAPI/gRPC/GraphQL;
- [`pipeline/chains.py`](../backend/src/archdiscovery/pipeline/chains.py) — структурированные
  цепочки (entry + шаги);
- [`services/report.py`](../backend/src/archdiscovery/services/report.py) — ленивая
  подстановка для старых снапшотов;
- [`web/src/features/scan/components/ApiFlowsPanel.tsx`](../web/src/features/scan/components/ApiFlowsPanel.tsx) — UI.

---

## 4. Шаг 1: syntax-index

`analyzer/syntax/analyze.py` обходит файлы репозитория.

### 4.1. Языки и расширения

| Язык | Расширения |
|---|---|
| java | `.java` |
| typescript | `.ts`, `.tsx` |
| python | `.py` |
| cpp | `.cpp`, `.cc`, `.cxx`, `.hpp`, `.hh`, `.h` |
| c | `.c` |
| go | `.go` |
| csharp | `.cs` |

### 4.2. Исключения

- каталоги: `.git`, `node_modules`, `vendor`, `target`, `build`, `dist`, `generated`,
  `test`, `tests`, `fixtures`;
- файлы > 2 МБ;
- ошибка парсинга одного файла → в `errors`, остальные продолжают обрабатываться.

### 4.3. Что извлекается из каждого файла

| Данные | Пример |
|---|---|
| imports/includes | `org.springframework.data.redis...`, `import httpx`, `using System.Net.Http`, `#include <...>` |
| классы/интерфейсы/структуры | `ProjectService`, `BillingClient`, `struct Handler`, `type Handler struct` |
| методы/функции | имя, класс, файл, строки, диапазон байт |
| аннотации/декораторы/атрибуты | `@PostMapping("/{id}")`, `@router.post`, `[HttpGet]` |
| вызовы | callee, caller, строка, string-литералы, URL-литералы |
| type hints | `service: ProjectService`, `BillingService service`, `PostgresStore& store_`, `*Handler` (Go receiver) |

Для Go receiver-тип метода извлекается из сигнатуры:

```go
func (h *Handler) Get(w http.ResponseWriter, r *http.Request) { ... }
// class = "Handler", symbol = "Get"
```

### 4.4. Вывод типов receiver’ов

Для разрешения `service.create()` нужен тип `service`:

- class-level: типы полей/параметров класса;
- method-level: параметры и локальные объявления;
- Python/TS: `name: Type` (включая constructor params NestJS);
- Java: `Type name` для полей/параметров/локальных переменных;
- C++: `Type& name` / `Type* name` / `Type::method`;
- Go: receiver `func (h *Handler) ...`.

Карта `method["types"]` = class types + method types. Это отличает
`ProjectService.create` от `OtherService.create`.

---

## 5. Шаг 2: стартовые точки

Стартовая точка — это входная операция, от которой начинается BFS. Их два вида.

### 5.1. HTTP-handler'ы

Функция/метод, зарегистрированный фреймворком как HTTP endpoint. Клиентские
интерфейсы (`@FeignClient`, `@HttpClient`) **не** считаются входным API.

| Язык / фреймворк | Признак | Confidence |
|---|---|---|
| Java Spring | `@RestController`/`@Controller` + `@RequestMapping`/`@GetMapping`/... | 0.95 |
| Java JAX-RS | `@Path` + `@GET`/`@POST`/... | 0.85 |
| NestJS | `@Controller` + `@Get`/`@Post`/... | 0.90 |
| Express/Fastify | `app.get/post`, `router.get/post`, `fastify.get/post` | 0.60 |
| FastAPI | `@router.post`, `@app.get`, `APIRouter(prefix=...)` | 0.90 |
| Flask | `@app.route(..., methods=[...])` | 0.80 |
| C++ POCO (`dispatch`) | класс `HTTPRequestHandler`, `dispatch`, `method` + `segments` | 0.80 |
| C++ POCO (factory) | `HTTPRequestHandlerFactory::createRequestHandler` + `hasSubstr(request.getURI(), "/path")` → `handleRequest` | 0.60 |
| C++ POCO + Swagger (`addRoute`) | `router->addRoute("operationId", ...)`; путь/метод — из `*swagger*.json` по `operationId`; handler — `new ...Handler`, старт — `handleRequestImpl` | 0.90 |
| C++ userver | класс `HttpHandler(Base/JsonBase)` + `HandleRequestThrow`/`HandleRequest`; path из `kName` | 0.70 |
| C++ boost::asio / boost::beast | функция `handle_request(http::request/response)` | 0.60 |
| Go (gin/echo/chi) | `r.GET("/path", handler)` — AST re-parse, извлечение метода/пути/имени handler | 0.60 |
| C# (ASP.NET Core) | атрибуты `[HttpGet]`, `[HttpPost]`, `[HttpPut]`, `[HttpDelete]`, `[HttpPatch]` | 0.85 |

Нормализация пути:

- class/method path склеиваются;
- `{id}` и `:id` → `{}`;
- метод в верхний регистр.

### 5.2. MQ-консьюмеры (как начало цепочки)

Консьюмер — функция/метод, которая **читает** сообщения из очереди/топика. Это
вторая категория стартовых точек: цепочка строится от консьюмера к его внешним
вызовам.

| Аннотация/декоратор | `input.source` | Пример |
|---|---|---|
| `@RabbitListener`, `@StreamListener` | `rabbitmq` | Spring |
| `@KafkaListener` | `kafka` | Spring |
| `@JmsListener` | `jms` | Spring |
| `@EventPattern`, `@MessagePattern` | `mq` | NestJS |
| `@shared_task`, `@app.task`, `@celery.task` | `celery` | Celery |

Для консьюмера операция формируется как `CONSUME <topic/queue>` (topic извлекается из
`topics=`/`queues=`/`destination=`/`value=`/`pattern=` или первого string-литерала).

```java
@KafkaListener(topics = "orders")
public void listen(String message) { repo.save(message); }
```

→ `input.operation = "CONSUME orders"`, `input.source = "kafka"`.

Помимо аннотаций, консьюмеры детектируются **по вызовам MQ-библиотек**:

| Библиотека | Признак | `input.source` |
|---|---|---|
| `pika` / `aio_pika` / `amqp` | `channel.basic_consume(queue=…)` / `.consume(…)` | `rabbitmq` |
| `confluent_kafka` / `aiokafka` | `consumer.subscribe([…])` | `kafka` |

Очередь/топик берётся из первого string-литерала вызова. Скрипты без функций
(module-level, как `09_rabbit/server.py`) тоже поддерживаются: BFS стартует от
вызовов верхнего уровня файла, а `handler.symbol` = `""`.

> Go/C#-консьюмеры (sarama/amqp `Consume`, Confluent.Kafka `Consume()`-polling) пока
> не детектируются статически — это отдельная доработка.

---

## 6. Шаг 3: call graph (BFS)

### 6.1. Индексация

- `methods` группируются по имени;
- вызовы группируются по ключу `(file, owner_class, caller)`;
- Feign/HttpClient-классы помечаются как terminal.

### 6.2. Поиск стартового метода

Для каждой стартовой точки ищется метод с совпадением:

```text
file == handler.file
name == handler.symbol
class == handler.class (если задан)
```

Если метод не найден — точка пропускается.

### 6.3. Разрешение `receiver.method`

Для вызова `service.create()`:

1. `this.`/`self.` отбрасывается;
2. receiver ищется в `method["types"]` (вывод типов);
3. если тип найден — берутся методы этого класса с именем `create`;
4. иначе — точное имя класса-receiver;
5. `this`/`self` → методы текущего класса;
6. неизвестный receiver:
   - единственный кандидат → выбирается;
   - несколько кандидатов → **не размножается** по всем классам;
7. без receiver — сначала методы текущего класса, затем единственный кандидат.

Это защита от комбинаторного взрыва: без ограничения один запуск BeeAtlas давал
9562 «потока».

### 6.4. Параметры обхода

- BFS от стартовой точки;
- `visited` — глобальный на стартовую точку (не на путь);
- глубина ≤ **6**;
- ≤ **50** outbound-кандидатов на стартовую точку;
- terminal-вызов записывает путь и прекращает обход ветки;
- результат дедуплицируется по `(operation, path, output.file, output.line)`.

---

## 7. Шаг 4: классификация внешнего вызова

Логика в [`callgraph.py`](../backend/src/archdiscovery/analyzer/syntax/callgraph.py):
функция `_external_kind()`. Порядок проверок:

1. **HTTP** — если callee содержит HTTP-клиент-маркер или `http_client_like`.
2. **Не-HTTP** — callee + имена target-классов против `EXTERNAL_PATTERNS`.
3. **Generic-методы** — имя метода + imports исходного файла, с защитой приёмника
   для кэша.

### 7.1. HTTP-клиенты (`HTTP_CLIENT_MARKERS`)

| Язык | Маркеры |
|---|---|
| Python | `requests`, `httpx`, `aiohttp`, `urllib3`, `urllib.request`, `tornado.httpclient`, `treq`, `grequests` |
| Node/TS | `axios`, `fetch`, `got`, `node-fetch`, `undici`, `superagent`, `ky`, `http(s).request` |
| Java | `resttemplate`, `webclient`, `okhttp`, `httpclient`, `feign`, `retrofit`, `restclient`, `asynchttpclient`, `unirest`, `java.net.http` |
| C# | `restsharp`, `webrequest`, `httpwebrequest`, `flurl`, `refit`, `getasync`, `postasync`, `putasync`, `deleteasync`, `sendasync`, `getstringasync`, `postasjsonasync` |
| Go | `http.get`, `http.post`, `http.client`, `resty`, `gorequest`, `sling` |
| C/C++ | `curl`, `curl_easy_perform`, `cpprest`, `httplib`, `poco::net::httpclientsession`, `cpr::`, `cprget` |

Дополнительно: Feign-класс (`@FeignClient`/`@HttpClient`) и URL-литерал делают вызов
HTTP. `kind = "http"`.

**POCO HTTP — только по типу.** Для `sendRequest`/`receiveResponse`/`createClientSession`
недостаточно имени метода: HTTP ставится, если receiver имеет тип
`HTTPClientSession`/`HTTPSClientSession`, либо callee содержит `HTTPSessionFactory`.
Так `LocalThing::sendRequest` и доменные методы с похожими именами не дают ложный HTTP.

### 7.2. Внешние системы (`EXTERNAL_PATTERNS`)

Маркеры — это **эталонные шаблоны драйверов/библиотек**, а не голые названия
технологий. Голые слова (`postgres`/`mongo`/`redis`/`kafka`) намеренно исключены:
иначе доменные классы `PostgreSQL()`, `MongoDB()`, `Redis()`, `KafkaCluster()`
(например, Terraform-провайдеры) ложно классифицируются как внешние вызовы.

| kind | Шаблоны драйверов/библиотек |
|---|---|
| `redis` | redis-py, `redis::`, `redis.`, `redis_`, redistemplate, stringredistemplate, jedis, lettuce, redisson, ioredis, go-redis, stackexchange.redis, aioredis, valkey |
| `memcached` | memcache, memcached, pymemcache, aiomcache |
| `mongodb` | pymongo, motor, mongoengine, mongoose, mongotemplate, mongo_client, mongoclient, `mongo::`, `mongo_` |
| `neo4j` | neo4j, org.neo4j, cypher, janusgraph, arangodb |
| `elasticsearch` | elasticsearch, opensearch, meilisearch, solr |
| `clickhouse` | clickhouse-driver, clickhouse_driver, clickhouse-connect, clickhouse_connect, `clickhouse::`, `clickhouse.` |
| `mysql` | pymysql, mysqlclient, mysql-connector, mysql2, mariadb, go-sql-driver, `jdbc:mysql`, `mysql::`, `mysql_`, `mysql.` |
| `postgresql` | psycopg2?, asyncpg, jdbc, jdbctemplate, r2dbc, pgx, lib/pq, node-postgres, `postgres::`, `postgres_`, cockroachdb |
| `database` | sqlalchemy, datasource, repository, mybatis, hibernate, dbcontext, entityframework, gorm, sqlx, database/sql, peewee, drizzle, knex, sequelize, prisma, typeorm, sqlserver, sqlite, oracle, mssql, cassandra, dynamodb, cosmos |
| `rabbitmq` | rabbit, pika, amqp, rabbittemplate, amqplib, amqp091, amqp10 |
| `kafka` | kafka-python, `kafka::`, `kafka.`, `kafka_`, kafkaproducer, kafkaconsumer, kafkatemplate, confluent, kafkajs, sarama, franz-go, kafka-go, aiokafka |
| `jms` | jms, activemq, ibmmq, ibm.mq, artemis, jmslistener, jmstemplate |
| `nats` | nats, stan., nats.connect |
| `sqs` | amazonsqs, `\bsqs\b` |
| `pubsub` | pubsub, google.cloud.pubsub, azureservicebus, servicebus |
| `s3` | s3, boto3, aws-sdk/client-s3, minio, gcs, azure.blob, blobstorage |

Дополнительно работает эвристика **классов-обёрток** `<Технология><Suffix>`
(Suffix: Store/Repository/Client/Connection/Cache/Producer/Consumer/Template/Session/…):
`PostgresStore`, `RedisCache`, `KafkaProducer` — реальные адаптеры и классифицируются;
`PostgreSQL()`, `MongoDB()`, `Redis()`, `KafkaCluster()` — нет.

HTTP-маркеры коротких библиотек (`got`, `ky`, `fetch`, …) ищутся по **границе слова**,
поэтому `got` не совпадает с `mon*got*emplate`.

**POCO Data SQL.** `session << R"(SELECT ...)"` — это `binary_expression`, а не
`call_expression`. Такой оператор индексируется отдельно как
`Session.operator<<` и классифицируется как `postgresql`/`database` только если
receiver имеет тип `Session`/`Statement`/`SessionPool` (либо файл использует
`Poco/Data`, а receiver — `session`/`stmt`/`statement`). Строка SQL попадает в
`targets` и используется как идентификация шага цепочки.

### 7.3. Generic-методы (`GENERIC_EXTERNAL_METHODS`)

Имя метода слишком общее (`get`, `set`, `execute`, `publish`...), поэтому внешность
определяется по **imports исходного файла**:

| Метод | Возможные kinds |
|---|---|
| `execute`, `query`, `queryForObject`, `commit`, `add`, `refresh`, `flush`, `fetchone`, `fetchall` | postgresql, database |
| `get`, `set`, `hget`, `hset`, `xadd`, `xread` | redis, memcached |
| `put_object`, `get_object`, `upload` | s3 |
| `run` | neo4j |
| `send`, `send_message`, `publish`, `basic_publish`, `basic_consume` | kafka, rabbitmq, pubsub, nats |
| `consume`, `poll`, `receive` | kafka, rabbitmq, jms, sqs |
| `sendMessage` | sqs, jms |

**Защита от ложных срабатываний:**

- imports **target-файла** не учитываются: иначе `service.create()` в файле с
  SQLAlchemy считался бы БД-вызовом.
- Для cache-методов (`get`/`set`/`hget`/`hset`/`xadd`/`xread`) требуется
  redis/memcached-подобный **приёмник** (`CACHE_RECEIVER_RE`): `jsonNode.get("field")`
  (Jackson) и голый `get()` не классифицируются как Redis.
- `sendMessage*` больше не матчится паттерном `sqs` — метод `sendMessageToProcess`
  внутреннего сервиса резолвится дальше до реального RabbitMQ-вызова.
- **AMQP-CPP (C++)**: если файл содержит `AMQP::`/`amqpcpp` (даже через транзитивный
  заголовок), вызовы `channel->publish`/`channel->consume` классифицируются как
  `rabbitmq` (флаг `uses_amqp` в syntax-index).

**Происхождение объекта (provenance).** Перед классификацией generic-метода проверяется
receiver (объект, у которого вызван метод):

1. **Нет receiver** — голые `Query()`, `add()`, `commit()` не считаются внешними:
   это не метод на объекте-клиенте (например, `Query()` из FastAPI — не запрос в БД).
2. **Receiver — локальная коллекция** (`projects.add`, `seen.add`, `containers.update`):
   если тип receiver'а — `list/set/dict/map/…` (в т.ч. из аннотаций `seen: Set[str]`),
   имя — известный контейнер, или имя во множественном числе (`projects`, `resources`),
   операция относится к коллекции, а не к БД. Тип ищется и во **вложенных функциях**
   (они видят переменные объемлющей функции), и по **базе цепочки**
   (`x.setdefault(...).add` → тип `x`). Исключение — DB-имена (`session`, `db`,
   `repository`, `jdbcTemplate`, `connection`, `cursor`, …), даже во множественном числе.
3. **Receiver — объект доступа к БД/кэшу/очереди** (`session.add`, `self._session.commit`,
   `jdbcTemplate.update`) — классифицируется по imports.
4. **Receiver — MQ-клиент** (`producer`, `consumer`, `publisher`, …):
   `producer.flush()`, `consumer.poll()` классифицируются как `kafka`/`rabbitmq`
   по импорту файла (`confluent_kafka`, `pika`).

### 7.4. Результат классификации

```json
{
  "output": {
    "callee": "restTemplate.exchange",
    "file": "BillingClient.java",
    "line": 57,
    "urls": ["/api/v1/invoices"],
    "targets": [],
    "kind": "http"
  }
}
```

- `urls` — URL-литералы в аргументах;
- `targets` — до 5 string-литералов (для Redis — ключ, Kafka — topic, S3 — bucket/key).

---

## 8. Шаг 5: confidence, status и сервис

- `status = "partial"` (P2);
- `confidence = 0.75`, если у внешнего вызова есть URL-литерал, иначе `0.65`;
- `input.service` проставляется в [`pipeline/report.py`](../backend/src/archdiscovery/pipeline/report.py)
  (`attach_flow_services`): приоритет — каталог handler'а (`services/<name>/` или
  каталог верхнего уровня, кроме `src/lib/app/...`); fallback — маппинг `operation → service`
  из `report.api`.

`resolved` появится в P3 (конкретная внешняя операция/endpoint).

---

## 8.1. Модель данных и цепочки (chains)

Поверх `outbound_calls` и модели данных строятся два артефакта:

- **`data_models`** — сущности данных трёх слоёв (S1 схемы, S2 AST, S3 inline-shape),
  см. [ADR-0029](adr/0029-data-model-analysis.md). В отчёт попадают **только** сущности,
  связанные с операциями (S1/S2-линки), несвязанные отбрасываются.
- **`chains`** — структурированная цепочка ([ADR-0030](adr/0030-call-chains.md)):

```json
{
  "entry": {
    "protocol": "rest",
    "identification": "POST /api/v1/graph/{}",
    "file": "...", "line": 42, "service": "graph-service"
  },
  "steps": [
    {"number": 1, "technology": "postgresql", "identification": "SELECT id FROM graph",
     "data_model": {"name": "Graph", "source": "ast"}, "file": "...", "line": 57}
  ]
}
```

- `entry.protocol` — `rest`/`grpc`/`soap`/`rabbit`/`kafka` (из `input.source`);
- `entry.identification` — endpoint / имя очереди / имя топика;
- `steps[].technology` — `rest`/`grpc`/`soap`/`rabbit`/`kafka`/`postgresql`/`mysql`/`mongodb`/
  `redis`/`clickhouse`/`neo4j`/`s3`/`database`;
- `steps[].identification` — `url` → SQL (для БД) / ключ (Redis) / топик (MQ) → `callee`;
  произвольные string-аргументы (`id`, `name`, имена коллекций) идентификацией не считаются;
- `steps[].data_model` — ссылка `{name, source}` или `null` (эвристика по имени/таблице).

Цепочки строятся в `pipeline/chains.py::build_call_chains(api_flows, data_models)`:
группировка по `input.operation`, сортировка шагов по `(file, line)`, нумерация.

## 9. Куда попадает результат

1. `analyzer.syntax` пишет `syntax.json`:

```json
{
  "handlers": [...],
  "consumers": [...],
  "outbound_calls": [...],
  "stats": { "files": 0, "handlers": 0, "consumers": 0, "outbound_calls": 0, "languages": [] },
  "errors": []
}
```

2. Пайплайн сохраняет artifact `syntax` в `run_artifacts`
   (`outbound_calls`, `data_models`, `handler_links`, `stats`, `errors`).
3. `build_report` кладёт `outbound_calls` в `api_flows`, проставляет `input.service`,
   сливает S1/S2-линки, фильтрует `data_models` и строит `chains`.
4. Для старых запусков `get_run_report` лениво добавляет `api_flows` и обновляет снапшот.
5. Endpoints:

```text
GET /api/runs/{id}/report          → api_flows, data_models, data_model_links, chains
GET /api/runs/{id}/handlers        → handlers
GET /api/runs/{id}/outbound-calls  → outbound_calls
```

6. UI (`ApiFlowsPanel`) показывает список цепочек по входной точке (протокол,
   идентификация, число шагов, технологии, сервис, исходник), фильтры по тексту/сервису/
   технологии, сортировку и пагинацию; детальный экран показывает шаги
   (№ / технология / идентификация / модель данных / код) и переключатель
   **Таблица / UML sequence diagram**.

---

## 10. Примеры

### 10.1. HTTP-обработчик с DI (Python/FastAPI)

```python
@router.post("/api/projects")
def create_project(service: ProjectService = Depends(get_project_service)):
    return service.create(payload)
```

Разбор: route `POST /api/projects` → тип `service = ProjectService` →
`ProjectService.create` → `self._session.add/commit/refresh` → `database`.

```text
POST /api/projects
  create_project → create → self._session.add      database
  create_project → create → self._session.commit   database
  create_project → create → self._session.refresh  database
```

### 10.2. MQ-консьюмер (Java/Spring Kafka)

```java
@KafkaListener(topics = "orders")
public void listen(String message) { store.save(message); }
```

```text
CONSUME orders (source=kafka)
  listen → save → jdbcTemplate.update   postgresql
```

### 10.3. Go (gin)

```go
func init() { r.GET("/orders", getOrders) }
func getOrders(w http.ResponseWriter, req *http.Request) {
    http.Get("http://billing/api/v1/invoices")
}
```

```text
GET /orders
  getOrders → http.Get   http
```

### 10.4. C# (ASP.NET Core)

```csharp
[HttpGet("/orders/{id}")]
public void Get(int id) {
    client.GetAsync("http://billing/api/v1/invoices");
}
```

```text
GET /orders/{}
  Get → client.GetAsync   http
```

---

## 11. Как расширять API-flow

### 11.1. Добавить язык в syntax-index

1. `index.py::LANGUAGE_BY_SUFFIX` — расширение → ключ парсера (`get_parser`).
2. При необходимости — node-типы в `IMPORT_TYPES`/`CLASS_TYPES`/`FUNCTION_TYPES`/
   `CALL_TYPES`/`ANNOTATION_TYPES`/`STRING_TYPES`.
3. При необходимости — извлечение имени/класса/receiver (как `_go_receiver_class`).
4. `analyze.py::SUPPORTED_LANGUAGES` + `pipeline.py::SYNTAX_LANGUAGES`.
5. Тест в `tests/test_syntax_go_csharp.py`.

### 11.2. Добавить route-паттерн фреймворка

1. Новая функция `X_routes(file_entry[, repo_path])` в `routes.py`.
2. Подключить ветку в `build_handlers`.
3. Тест: fixture с route + внешний вызов.

### 11.3. Добавить MQ-консьюмера

1. Расширить `CONSUMER_ANNOTATION_RE` + `CONSUMER_KIND_BY_ANNOTATION` (или добавить
   другую эвристику в `build_consumers`).
2. Убедиться, что `input.source`/`operation` формируются корректно.

### 11.3a. Модель данных и линковка

1. Новый язык → добавить экстрактор в `datamodel.py` (S2) и/или `shape.py` (S3) и
   зарегистрировать в `_EXTRACTORS`.
2. Новый источник схем → `pipeline/schema_datamodel.py` (S1: `_openapi_models`,
   `_grpc_models`, `_graphql_models`).
3. Линковку handler → DTO добавлять в `link.py::_DTO_EXTRACTORS`.
4. Цепочки — `pipeline/chains.py` (маппинг `TECHNOLOGY_BY_KIND`, протоколы).

### 11.4. Добавить HTTP-клиент или внешнюю систему

Все маркеры вынесены в [profiles.yaml](../backend/src/archdiscovery/analyzer/syntax/profiles.yaml),
загружаемый модулем `markers.py`:

1. `http_clients` — список HTTP-клиент-маркеров;
2. `external_systems` — эталонные шаблоны **драйверов/библиотек** `(kind, pattern)`;
   порядок важен: специфичные раньше общих (`database` — последним); голые названия
   технологий не добавляйте — для них есть эвристика классов-обёрток;
3. `generic_methods` — метод → список kinds; для generic-методов работает проверка
   provenance (receiver обязателен; локальные коллекции исключаются);
4. `consumer_annotations` — `(annotation, kind)` для MQ-консьюмеров;
5. `cache_receivers` — приёмники для generic get/set (receiver-guard);
6. `languages` — расширения файлов по языкам.

Если нужен новый `kind` — добавить label в UI (`ApiFlowsPanel.technologyLabel`).

---

## 12. Ограничения (P2)

- неизвестный receiver с несколькими одноимёнными методами не разрешается;
- нет межпроцессного/межсервисного анализа;
- URL/DSN/host/topic/bucket из конфигов, env, service discovery, Feign `name` не резолвятся;
- `api_flows` — кандидаты, а не подтверждённые операции;
- `database` может означать любой SQL-репозиторий;
- возможны ложные срабатывания на похожих именах (эвристики);
- C++ — POCO `dispatch`, `HTTPRequestHandlerFactory` и Swagger-`addRoute`;
  Go/C#-консьюмеры и Kotlin не покрыты;
- нет runtime-трафика, DI-прокси и reflection;
- привязка модели данных к шагам цепочки — эвристика (имя/таблица), не вывод типов;
- **связанные** модели (в отчёте) зависят от полноты S1/S2-линков: модель без линка
  в отчёт не попадает.

---

## 13. Диагностика

```bash
# artifact syntax
curl -s "$API/api/runs/$RUN_ID/results" \
  | jq '.artifacts[] | select(.kind=="syntax") | .content.stats'

# handler'ы и консьюмеры
curl -s "$API/api/runs/$RUN_ID/results" \
  | jq '.artifacts[] | select(.kind=="syntax") | .content | {handlers, consumers}'

# внешние вызовы
curl -s "$API/api/runs/$RUN_ID/outbound-calls" | jq '.stats, .calls[0]'

# отчёт
curl -s "$API/api/runs/$RUN_ID/report" | jq '.api_flows | length'

# модель данных (только связанные) и линки
curl -s "$API/api/runs/$RUN_ID/report" | jq '{models: (.data_models|length), links: (.data_model_links|length)}'

# структурированные цепочки
curl -s "$API/api/runs/$RUN_ID/report" | jq '.chains[0]'
```

Если внешний вызов не найден:

1. route/консьюмер есть в `/handlers` / `consumers`;
2. `outbound_calls` содержит нужную стартовую точку;
3. тип receiver выводится (аннотация/поле/сигнатура);
4. файл не исключён (`tests`, `generated`, >2 МБ);
5. маркер присутствует в `markers.py`.
