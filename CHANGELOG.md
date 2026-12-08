# Changelog

## [Unreleased]

### Added

- **POCO: маршруты по Swagger `operationId`** — `addRoute("operationId", ...)`
  + `paths` из `*swagger*.json`, старт BFS в `handleRequestImpl` класса-хендлера
  (включая generic `GetJsonString*Handler` через лямбду). Дополнительно:
  типы `std::shared_ptr<Service>` / `Array::Ptr`, SQL через Poco::Data
  `session << ...` (только для `Session`/`Statement`) и POCO HTTP по типу
  `HTTPClientSession` (не по имени `sendRequest`). Старые детекторы
  `dispatch`/factory сохранены. На `dashboard-service` — 41 handler, 85 flow,
  39 chains вместо 0.
- **Единый API запуска анализа** — `POST /api/analyze`: на входе только
  `repo_url` и токен. API проверяет, есть ли проект для URL (регистр,
  хвостовой `/` и суффикс `.git` не важны), создаёт его при отсутствии
  (имя — последний сегмент URL) и сразу ставит анализ в очередь; ответ
  содержит проект, запуск (`202`, `status=queued`) и флаг `created`.
  Для существующего проекта переданный токен обновляет хранившийся
  (ротация/отзыв). Прежний двухшаговый сценарий
  (`POST /api/projects` → `POST /api/projects/{id}/runs`) сохранён.
  Сопоставление проекта по URL вынесено в `services/projects.py`
  и переиспользуется `POST /api/runs/by-url`. ADR-0032.

- **AMQP-CPP (C++)**: `channel->publish`/`channel->consume` классифицируются как
  `rabbitmq`, если файл использует `AMQP::`/`amqpcpp` (в т.ч. через транзитивный
  `#include`); цепочка `hl_mai_lab_06 /order` теперь показывает RabbitMQ.
- **CMake-проекты как сервисы**: `CMakeLists.txt` с `add_executable` (в т.ч. через
  `SET(VAR ...)`) дают отдельный контейнер-сервис в C4 и секцию `CMake` в deployment,
  даже без Docker — для монорепо из shell-собранных C++-модулей.
- **POCO-роуты через `HTTPRequestHandlerFactory`**: `createRequestHandler` +
  `hasSubstr(request.getURI(), "/path")` → handler'ы `handleRequest` (например,
  `hl_mai_lab_01..06`); сервис определяется по каталогу handler'а.
- **RabbitMQ/Kafka из standalone-скриптов**: консьюмеры детектируются по вызовам
  `pika.BlockingConnection`/`channel.basic_consume` (rabbitmq) и
  `confluent_kafka`/`consumer.subscribe` (kafka); BFS стартует от вызовов верхнего
  уровня, если у скрипта нет функций. `producer.flush()`/`consumer.poll()`
  классифицируются по receiver'у (`producer`/`consumer`) и импорту MQ-библиотеки.
- **Структурированные цепочки вызовов** (`report.chains`): начальная точка
  (протокол `rest/grpc/soap/rabbit/kafka`, идентификация endpoint/очередь/топик,
  исходник с номером строки) и упорядоченные шаги (номер, технология, идентификация
  endpoint/SQL/ключ, ссылка на модель данных, код+строка). UI «API-потоки» показывает
  список цепочек и детальный экран с шагами; добавлен UML **sequence diagram**
  (переключатель Таблица/Sequence). ADR-0030.
- **Анализ модели данных (S1–S3)**: S1 — OpenAPI `components.schemas`/`allOf`/`$ref`,
  gRPC `message`, GraphQL-типы; S2 — AST (Go struct, C# record/class, Java field,
  Python Pydantic/dataclass, TS interface, C++ struct); S3 — inline-shape
  (Python dict, TS object, Go map, C++ userver `MakeObject`, C# anonymous object).
  S2-линковка handler → `@RequestBody`/return type, Python return type, C# `[FromBody]`,
  Go return type; в отчёт попадают **только связанные** модели. Вкладка «Модель данных».
  ADR-0029.
- **profiles.yaml**: маркеры HTTP-клиентов/внешних систем/консьюмеров/кэш-приёмников
  и языки вынесены в YAML, загружаемый `markers.py`.

### Changed

- **Секреты не попадают в логи и аргументы процессов**: строка подключения к БД
  хранится как `SecretStr`; Alembic получает URL напрямую из настроек, без
  `set_main_option`/ConfigParser-интерполяции `%` (раньше пароль с `%` печатался
  в лог целиком). Токен GitLab передаётся `git` через `GIT_CONFIG_*`/
  `http.extraheader` в окружении, а не в URL/argv (`ps`).
- **Токен GitLab по умолчанию**: `GITLAB_TOKEN` применяется к клонированию
  репозиториев на сервере из `GITLAB_URL`, если у проекта не задан собственный токен
  (токен проекта приоритетнее). `docker-compose` пробрасывает `GITLAB_URL`/`GITLAB_TOKEN`
  в `api`; ошибка клона `could not read Username ... terminal prompts disabled` теперь
  содержит подсказку про эти переменные. `vcs/provider.py::resolve_token`.
- **Корпоративный CA в образе `api`** (корневой `Dockerfile`): сертификаты из `certs/`
  (их кладёт CI) устанавливаются в системный store до первого сетевого вызова — apt,
  curl за ArchGuard, pip — и пробрасываются в `REQUESTS_CA_BUNDLE`, `SSL_CERT_FILE`,
  `CURL_CA_BUNDLE`, `PIP_CERT`. Сборка без сертификатов (в `certs/` только `.gitkeep`)
  по-прежнему проходит.
- **Tree-sitter: локальные грамматики вместо загрузок из сети** (Tree-sitter — основной
  компонент анализа). `tree-sitter-language-pack` подтягивал manifest и `.so` с GitHub
  в момент анализа и в контуре без интернета ронял каждый файл с `DownloadError`
  (отчёт получался пустым). Заменён на пакеты `tree-sitter-<lang>` из Nexus; маппинг
  языков и кеш `Language` — `analyzer/syntax/parsers.py`. Покрытие то же: Python, Java,
  TypeScript/TSX, Go, C#, C++, C. Анализ работает offline и детерминированно.
  В `Dockerfile` сборка зависимостей получила `--timeout 120 --retries 10` и смоук
  загрузки всех грамматик: Nexus докачивает «холодный» артефакт дольше дефолтных 15 c,
  из-за чего CI падал на `tree-sitter-c-sharp`.

### Removed

- **C4-диаграмма и Graphviz удалены**: вкладка C4, `C4View`, Mermaid, эндпоинты
  `/c4.model` и `/c4.svg`, `pipeline/model.py`, Structurizr-генератор,
  `services/c4_graphviz.py`; пакет `graphviz` убран из образа `api`;
  `architecture_snapshots.dsl/workspace` удалены (миграция 0002). ADR-0031.

### Fixed

- **`module 'tree_sitter' has no attribute '__version__'`**: в tree-sitter 0.25.2 нет
  атрибута `__version__` (код писался под более новую версию), из-за чего
  Tree-sitter-анализ падал целиком. Версия библиотеки теперь берётся из метаданных
  пакета (`importlib.metadata`) с фолбэком, `syntax.version` в отчёте заполняется.
- Внешние вызовы больше не определяются по **голому названию технологии**:
  `external_systems` в `profiles.yaml` переведены на эталонные шаблоны драйверов/библиотек
  (psycopg/jdbc/pymongo/mongoTemplate/redis./kafkaTemplate/…); доменные и Terraform-классы
  `PostgreSQL()`, `MongoDB()`, `Redis()`, `KafkaCluster()` больше не дают ложных
  mongo/kafka/redis/postgresql-вызовов. Добавлена эвристика классов-обёрток
  (`PostgresStore`, `RedisCache`, `KafkaProducer`).
- Короткие HTTP-маркеры (`got`, `ky`, `fetch`) ищутся по границе слова: `mongoTemplate.find`
  больше не классифицируется как HTTP из-за подстроки `got`.
- Generic-методы учитывают **происхождение receiver'а**: голые `Query()`/`add()` не считаются
  внешними вызовами, а операции над локальными коллекциями (`projects.add`, `seen.add`,
  `containers.add`) не классифицируются как БД. Тип receiver'а ищется во вложенных функциях
  и по базе цепочки (`x.setdefault(...).add`). Реальные `session.add`/`jdbcTemplate.update`/
  `conn.commit`/`cur.execute` сохраняются.
- Анализ больше не падает на OpenAPI, где ключи `responses` в YAML распарсились как
  `int` (`'int' object has no attribute 'startswith'`).
- Syntax-handler'ы получают сервис из пути файла (`services/<name>/…`), а не имя
  проекта: REST-цепочки снова распределены по своим сервисам.
- `index.html` отдаётся с `Cache-Control: no-store`, хешированные ассеты — с `immutable`:
  новые бандлы web подхватываются без hard-refresh.

- **C4: дедупликация контейнеров** по нормализованному build context/Dockerfile;
  корневой и сервисный compose больше не создают два одинаковых контейнера.
- **React frontend Phase 2**: React Router, page component map,
  `ui_flows` page → hook → API; Bee: 80 routes, 67 с вызовами.
- **React frontend API index (Phase 1)**: artifact `frontend`,
  `GET /api/runs/{id}/frontend`; Tree-sitter извлекает `Api.*`/`axios`/`fetch`,
  gateway-константы, method/path/service/source line.
- **Детальный прогресс анализа**: `analysis_runs.progress_detail` (этап,
  обработано/всего файлов) обновляется Tree-sitter-анализатором и показывается
  в карточке сканирования; миграция 0008.
- **API-потоки: группировка и навигация** — группировка по входной операции,
  фильтры/сортировка/пагинация, количество цепочек и внешних систем,
  детальный экран с хлебными крошками.
- **C++/POCO в API flow**: Tree-sitter routes из `dispatch()`
  (`HTTPRequestHandler`), PostgreSQL/Redis/RabbitMQ через типы POCO-компонентов.
- **UI/JSON: API-потоки** — массив `api_flows` в `/report` и отдельная вкладка
  «API-потоки»; вкладка скрывается без данных.
- **API flow: не-HTTP внешние вызовы** — PostgreSQL, Redis, S3, RabbitMQ, Kafka,
  MongoDB, Elasticsearch, SQL-репозитории; `output.kind`/`targets` в UI и JSON.
- **P2: call graph handler → outbound HTTP-кандидат** для Java/TS/Python:
  Spring/Feign/RestTemplate, Nest/axios/fetch, FastAPI/httpx/requests;
  artifact `syntax.outbound_calls`, `GET /api/runs/{id}/outbound-calls`.
- **P1: Tree-sitter syntax-index** для Java/TypeScript/Python: endpoint → handler,
  artifact `syntax`, `GET /api/runs/{id}/handlers`; Spring/NestJS/Express/FastAPI/Flask.
  Зависимости ставятся только в образ `analyzer` (extra `syntax`).
- **C4 container diagram через Graphviz**: DOT из внутренней C4-модели, engine `fdp`,
  endpoint `/api/runs/{id}/c4.svg`, переключатель Graphviz/Mermaid и масштаб в UI.
  Внешние системы фильтруются по связям с контейнерами и дедуплицируются по имени.
- **Единый JSON-отчёт** (`/api/runs/{id}/report`): `technologies`, `api`
  (сервисы → методы), `deployment` (способ → сервисы: образ/версия/порты/зависимости).
  Хранится в `architecture_snapshots.report` (миграция 0007), для старых запусков
  собирается лениво.
- **Обзор**: после завершения анализа верхняя плашка скрывается, остаются URL и
  статус; в «Обзоре» — статистика запуска, JSON-дерево и скачивание отчёта.
- **API-каталог**: все операции из OpenAPI/annotations/gRPC/GraphQL в одной таблице
  с поиском, фильтрами по сервису/методу/источнику, пагинацией и панелью деталей
  (параметры, body, ответы, схемы). Deep link через `?api=&op=`, Redoc удалён.
- **UI: два таба** — «Проекты» (таблица с поиском, фильтром провайдера,
  сортировкой и пагинацией 10/20/50/100, дата последнего сканирования) и
  «Сканирование» (статус, этап, прогресс, длительность, счётчики технологий/
  сервисов/API, deep link `#scan/<id>`).
- **Прогресс пайплайна в БД/API**: `stage`, `progress`, `technologies_count`,
  `services_count`, `api_count` (миграция 0006 с backfill исторических запусков).
- Поддержка публичных репозиториев **GitHub** (наряду с GitLab): провайдер определяется по URL,
  токен не обязателен; ветка определяется автоматически (`main`, `master`, …) и запоминается.
  API принимает `repo_url` (старое `gitlab_url` поддерживается как alias), миграция 0005.
- Сборка образов поддерживает альтернативный PyPI-индекс через build-arg `PIP_INDEX_URL`.
- **ArchGuard scanner 2.3.0** в контейнере `analyzer` для Java/Kotlin/C#/TypeScript/Python/Golang
  (Java — `apicalls`/`datamap`); анализаторы предзагружены, ошибка языка не валит пайплайн.
- Клонирование **git submodules** (`--recurse-submodules --shallow-submodules`);
  отчёт ArchGuard показывает покрытие `services/<name>`.
- Fallback-скан JS/TS (файлы и локальные импорты) для модулей, не покрытых ArchGuard;
  покрытие submodules считается по ArchGuard + fallback.

### Added

- C4: на связях показываются прикладной протокол и транспорт (`HTTP · TCP:8080`).
- Вкладки C4/API/Deployment скрываются, если для них нет данных.

### Changed

- Публичный вывод Structurizr (`workspace.dsl`/`workspace.json`) и API `/structurizr*`
  удалены; Structurizr-модель остаётся только внутренней для C4.

### Removed

- **Neo4j удалён полностью** (ADR-0022): сервис/том/драйвер/`NEO4J_*` настройки и
  `graph_writer`; единственный источник данных — PostgreSQL.
- Интерактивный граф (вкладка «Граф», ForceAtlas2, Cytoscape/graphology) убран
  из карточек систем; публичные `/graph/*` API удалены, Neo4j остаётся внутренним.
- Удалены лишние API: `/structurizr`, `/structurizr.dsl`, `/structurizr.json`,
  `/graph/elements`, `/graph/dependencies`.

### Removed

- **C4-диаграмма и Graphviz удалены**: вкладка C4, `C4View`, Mermaid, эндпоинты
  `/c4.model` и `/c4.svg`, `pipeline/model.py`, Structurizr-генератор,
  `services/c4_graphviz.py`; пакет `graphviz` убран из образа `api`;
  `architecture_snapshots.dsl/workspace` удалены (миграция 0002). ADR-0031.

### Fixed

- C4: технология контейнера определяется по Dockerfile/base image, а не
  глобальным C++/Python; polyglot-репозитории больше не окрашивают всё в C++.
- API-вкладка для C++/POCO: syntax handlers теперь попадают в `api_specs`
  и `/report.api`; старый запуск получает их лениво, без повторного анализа.
- Spring `@*Mapping(path=...)`/`produces`: потерянные NFR/import/export endpoints
  и ложные `/application/json` пути; C++/Neo4j теперь классифицируется.
- Конфликт hash-роутинга приложения и Redoc-ссылок (`#tag/...`) устранён:
  навигация API идёт через query-параметры приложения.
- UI не показывает Java-стек TypeScript-парсера ArchGuard: осталось только
  понятное жёлтое предупреждение и fallback-покрытие JS/TS.
- Таблица технологий: поиск по имени/версии/основанию, фильтр по типу,
  сортировка по колонкам (имя/тип/версия, версии — natural sort) и CSV
  по отфильтрованной выборке.
- Таблица проектов: фиксированные колонки и заголовок «Действия», URL с
  ellipsis, дата в одну строку; на экранах ≤860px — карточная раскладка
  без горизонтального скролла и обрезанных кнопок. Кнопки действий вынесены
  во вложенный блок, поэтому hover/выделение не обрываются перед правой колонкой.

### Changed

- `GET /api/projects` теперь возвращает конверт `{items,total,page,per_page}`
  с серверной пагинацией/фильтрацией/сортировкой и `last_scan_at`.
- Сайдбар заменён на два верхних таба; удалённые проекты и запуски больше не
  выгружаются целиком.
- Веб-интерфейс переведён на дизайн-систему Beeline (брендбук 2024):
  жёлтый `#FFC800` / чёрный `#141414` / белый, Beeline Sans + Golos Text,
  карточки с чёрной обводкой, кнопки-«пилюли», светлая тема графа и C4.
- Граф: иерархическая раскладка (breadthfirst), ограничение зума, брендовые цвета узлов.
- C4: SVG-метки Mermaid (без обрезки подписей), брендовая тема.
- Hash-навигация по вкладкам (`#graph`, `#c4`, …).
- Граф показывает протоколы транспортного и прикладного уровня (PostgreSQL/TCP:5432,
  MongoDB/TCP:27017, RESP/TCP:6379, HTTP/TCP:8080) с легендой и цветами по протоколу;
  протоколы пишутся в Structurizr (`technology`/`properties`) и Neo4j-рёбра.

## [1.0.0] — 2026-11-24

Первый релиз: восстановление архитектуры по исходному коду GitLab-репозитория.

### Added

- **Проекты и запуски**: создание по URL GitLab, асинхронный анализ через Celery, статусы,
  история запусков.
- **Клон репозитория** по access token, с редактированием токена в ошибках.
- **Детект технологий и версий**: образы compose, `FROM` Dockerfile, `package.json`,
  `requirements.txt`/`pyproject.toml`, `pom.xml` (+parent), `*.csproj`, Gradle/Maven
  (+wrapper), `go.mod`, CMake (`find_package`, minimum version, C++ standard),
  `.nvmrc`/`.python-version`/`.java-version`.
- **C++ анализатор** в выделенном контейнере: doxygen XML + include-граф, классы, фреймворки.
- **API-контракты**: OpenAPI/Swagger, gRPC (services/rpcs/streaming), GraphQL,
  аннотации Spring/JAX-RS, ASP.NET, FastAPI/Flask, Express.
- **Модель развёртывания**: compose, Dockerfile, Kubernetes, Helm (`Chart.yaml`/values/templates),
  ArgoCD, GitLab CI, со сводкой.
- **Structurizr**: `workspace.dsl` + `workspace.json` с валидацией JSON Schema и Structurizr CLI.
- **Граф в Neo4j**: идемпотентная запись, транзитивные зависимости через Cypher.
- **Веб-интерфейс**: проекты/запуски, граф (Cytoscape.js), C4 (Mermaid), API (Redoc/таблицы),
  технологии (CSV), deployment, экспорт.
- **Эксплуатация**: `docker-compose`, health-checks, Alembic-миграции, smoke-скрипт,
  runbook, ADR-реестр.

### Security

- GitLab-токены шифруются (Fernet), не возвращаются API, редактируются в логах.
- Контейнеры `api`/`worker`/`analyzer`/`web`: `no-new-privileges`, `cap_drop: ALL`;
  nginx unprivileged; Docker-сокет не используется.
- Клон репозитория удаляется после анализа (`KEEP_REPOS=true` — оставить).
