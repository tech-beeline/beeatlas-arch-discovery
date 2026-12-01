# Сервис анализа архитектуры (ArchDiscovery)

Рабочее название: **ArchDiscovery**.

Сервис принимает на вход URL репозитория GitHub или GitLab (публичного или с токеном),
выгружает и анализирует его исходный код,
и восстанавливает архитектуру: связи между компонентами/сервисами, API, технологии и библиотеки,
а также модель развёртывания. Канонический результат — **единый JSON-отчёт**:
`technologies`, `api` (сервисы → методы) и `deployment` (способ → сервисы).

## 1. Цель и назначение

- Принять URL репозитория **GitHub** или **GitLab** (HTTP(S)); публичные — без токена,
  приватные — с access token. Ветка может быть указана или определена автоматически.
- Выполнить полный цикл статического анализа кода.
- Построить архитектурную модель: сервисы, зависимости, вызовы API, обращения к БД,
  модель данных и цепочки вызовов.
- Извлечь модель развёртывания из IaC/конфигурации в репозитории (Dockerfile, docker-compose,
  Kubernetes, Helm, ArgoCD, GitLab CI).
- Сгенерировать спецификации API (OpenAPI, gRPC, GraphQL, аннотации фреймворков).
- Сформировать реестр технологий и библиотек.
- Отдать единый JSON-отчёт и визуализировать API-потоки/технологии/deployment в вебе.

## 2. Ключевые архитектурные решения (кратко)

| # | Решение | Значение | Статус |
|---|---------|----------|--------|
| 1 | Бэкенд | Python + FastAPI | Принято |
| 2 | БД | PostgreSQL (метаданные/артефакты/JSON-отчёт) | Принято |
| 3 | Веб-визуализация | Свой вьюер (API-каталог, цепочки, отчёт) | Принято |
| 4 | Модель выполнения | Асинхронная очередь в PostgreSQL (один воркер) | Принято |
| 5 | Анализаторы | In-process в `api` (ArchGuard, doxygen, tree-sitter) | Принято |
| 6 | Источники развёртывания | Dockerfile/compose, k8s, Helm, ArgoCD, GitLab CI | Принято |
| 7 | Источники API | OpenAPI, gRPC/protobuf, GraphQL, аннотации фреймворков | Принято |
| 8 | Аутентификация | Одиночный пользователь / внутренний | Принято |
| 9 | Формат результата | единый JSON-отчёт (technologies/api/deployment) | Принято |
| 10 | Хранение отчёта | PostgreSQL JSONB | Принято |
| 11 | Выполнение анализа | Фоновый поток в `api` + локальный volume `/data` | Принято |
| 12 | Доступ к GitLab/GitHub | access token (опционально) | Принято |
| 13 | Провайдеры | GitHub (public) + GitLab, авто-ветка | Принято |
| 14 | Анализатор | Tree-sitter (Java/TS/Python/C++ POCO/Go/C#/C) + ArchGuard + C++ (doxygen), submodules | Принято |
| 15 | Модель данных | S1 схемы (OpenAPI/gRPC/GraphQL) + S2 AST (DTO/struct) + S3 inline-shape; в отчёт попадают только связанные с операциями модели | Принято |
| 16 | Цепочки вызовов | entry (протокол/идентификация/исходник) + шаги (номер/технология/идентификация/модель/код) | Принято |

Полный реестр — в [`docs/adr/README.md`](adr/README.md).

## 3. Системный контекст

```mermaid
flowchart LR
    U[Пользователь / архитектор] --> W[ArchDiscovery]
    W --> G[GitHub / GitLab (источник кода)]
    W --> R[Реестры Docker-образов]
    W --> D[PostgreSQL]
    W --> A[In-process анализаторы: Tree-sitter, ArchGuard, doxygen, ...]
```

- **Пользователь** — архитектор/разработчик, вводит URL проекта, просматривает результаты.
- **GitHub / GitLab** — источник исходного кода. Публичные репозитории клонируются
  анонимно, приватные — по access token; провайдер определяется по URL.
- **Реестры образов** — необязательно: определения образов из Dockerfile/k8s/Helm.
- **PostgreSQL** — метаданные/артефакты/отчёт.

## 4. Контейнеры (docker-compose)

```mermaid
flowchart TB
    subgraph compose[Архитектура внутри docker-compose]
        WEB[web — SPA (React/TS)] --> API[api — FastAPI + анализаторы]
        API --> PG[(postgres)]
        API --> VOL[(volume data: repos / artifacts)]
        API --> GIT[GitHub/GitLab clone]
    end
```

| Контейнер | Технология | Назначение |
|-----------|------------|------------|
| `web` | React + TS (Vite) + Emotion + axios + TanStack Query + zustand + react-router-dom, unprivileged nginx | SPA: ввод URL, список проектов/запусков, визуализация |
| `api` | Python + FastAPI + Java 21 + Tree-sitter + инструменты анализа | REST API, CRUD, очередь задач в PostgreSQL, пайплайн и анализаторы in-process |
| `postgres` | PostgreSQL 16 | Метаданные + JSON-отчёты |

> Примечание: `api` выполняет пайплайн и анализаторы **в своём процессе**; клон и артефакты
> хранятся в локальном volume `/data`; Docker-сокет не используется (см. ADR-0028).

## 5. Компоненты бэкенда (контур `api`)

```mermaid
flowchart LR
    subgraph api
        A1[ProjectController] --> A2[ProjectService]
        A2 --> A3[RunService]
        A3 --> A4[DatabaseQueueWorker]
        A4 --> P[Pipeline Orchestrator]
        P --> W2[TechDetector] --> W3[AnalyzerDispatcher] --> W4[ApiExtractor] --> W5[DeploymentExtractor] --> W8[ReportBuilder] --> W9[Persister]
        A5[ResultController] --> A6[ResultService]
    end
    A4 -->|одна задача| P
```

### 5.1 Пайплайн анализа (этапы)

1. **Ingest** — принимает URL GitHub/GitLab + параметры (токен, ветка, include/exclude), создаёт
   `Project` и `AnalysisRun(status=queued)`.
2. **Clone** — `api` клонирует репозиторий в локальный volume `/data/repos/<run_id>` (shallow,
   по ветке, с `--recurse-submodules --shallow-submodules`; если ветка не задана — определяется
   `git ls-remote --symref ... HEAD`, иначе `main`).
3. **Tech detection** — определяет языки и фреймворки по манифестам
   (`pom.xml`, `build.gradle`, `*.csproj`, `CMakeLists.txt`, `requirements.txt`/`pyproject.toml`,
   `package.json`). Формирует первичный реестр технологий.
4. **Language analysis** — по обнаруженным языкам `api` последовательно вызывает анализаторы
   in-process (функции, а не отдельные контейнеры):
   - Java / TypeScript / Python / C++ POCO / Go / C# / C → **Tree-sitter syntax-index** (endpoint → handler, call graph, outbound calls, source ranges);
   - React frontend → **Tree-sitter API index** (Api/axios/fetch, gateway prefixes,
     React Router, page → hook → API flows);
     подробно: [api-flow-resolution.md](api-flow-resolution.md);
   - Java / Kotlin / C# / TS/JS / Python / Go → **ArchGuard scanner** (Java-фичи apicalls/datamap:
     services map, API, database map; классы и модули). Анализаторы предзагружены в образ,
     каждый язык запускается независимо: ошибка языка фиксируется и не валит остальные;
     непокрытые JS/TS-модули добираются fallback-сканом файлов и импортов.
   - C++ → **doxygen** (call/include графы) + **cpp-dependencies** (`#include` в `.dot`).
   - Python → **pyan** (call graph) + **pyreverse** (UML классов/пакетов).
   - Node/TS → **dependency-cruiser** (граф модулей, правила) + **madge** (визуальный граф).

   Анализаторы вызываются по одному; артефакты пишутся в `/data/artifacts/<run_id>`.

   Тот же Tree-sitter-проход извлекает **модель данных** (S2: struct/class/record/Pydantic/
   interface/struct) и **inline-shape** (S3: литералы-словари, `MakeObject`, анонимные объекты),
   а также **S2-линки** handler → `@RequestBody`/return type (см. §5.2).
5. **API extraction** — извлекает и нормализует API-контракты (см. §6).
6. **Deployment extraction** — извлекает модель развёртывания (см. §7).
7. **Merge** — сводит результаты анализа в единый JSON-отчёт.
8. **Report generation** — собирает единый JSON (`technologies`, `api`, `deployment`,
   `api_flows`, `data_models`, `data_model_links`, `chains`) из артефактов анализа.
9. **Persist** — пишет метаданные и отчёт в PostgreSQL, артефакты и обновляет статус.
10. **Serve** — API отдаёт JSON-отчёт и данные вкладок; веб рендерит.

### 5.2. Анализ модели данных (S1–S3)

Модель данных собирается в три слоя с честной оценкой достоверности
([ADR-0029](adr/0029-data-model-analysis.md)):

| Слой | Источник | Достоверность |
|------|----------|---------------|
| **S1** | OpenAPI `components.schemas` (+ `allOf`/`$ref`), gRPC `message`, GraphQL-типы | high |
| **S2** | AST: Go struct, C# record/class, Java field, Python Pydantic/dataclass, TS interface, C++ struct | high/medium |
| **S3** | inline-сериализация: Python dict, TS object, Go map, C++ userver `MakeObject`, C# anonymous object | low |

Дополнительно строятся **S2-линки** handler → request/response DTO по сигнатуре метода
(Java `@RequestBody`/return type, Python return type/typed param, C# `[FromBody]`, Go return type)
и **S1-линки** операции → schema (`requestBody`/`responses`, gRPC `rpc`).

В `report.data_models` попадают **только модели, на которые ссылается хотя бы один линк**
(несвязанные отбрасываются); `report.data_model_links` содержит сами линки.

### 5.3. Цепочки вызовов (chains)

Поверх `outbound_calls` строится структурированная последовательность
([ADR-0030](adr/0030-call-chains.md)):

```json
{
  "entry": {
    "protocol": "rest",                 // rest | grpc | soap | rabbit | kafka
    "identification": "POST /api/v1/graph/{}",  // endpoint / очередь / топик
    "file": "GraphController.java", "line": 42, "service": "architect-graph-service"
  },
  "steps": [
    {"number": 1, "technology": "postgresql",
     "identification": "SELECT id FROM graph",
     "data_model": {"name": "Graph", "source": "ast"},
     "file": "GraphStorage.java", "line": 57, "callee": "storage->Execute"}
  ]
}
```

- **entry** — параметры начальной точки: протокол, идентификация (endpoint/очередь/топик), исходник с номером строки.
- **steps** — упорядоченные по строке внешние вызовы: номер шага, технология
  (rest/grpc/soap/rabbit/kafka/postgresql/mysql/mongodb/redis/clickhouse/neo4j/s3),
  идентификация (endpoint/очередь/топик/SQL/ключ; при отсутствии — метод `callee`),
  ссылка на модель данных, код и строка.

Цепочки строятся в `pipeline/chains.py` из `api_flows` (после простановки `input.service`)
и отфильтрованных `data_models`.

## 6. Извлечение API

Источники (по [ADR-0007](adr/0007-api-sources.md)):

| Источник | Как извлекается | Нормализация |
|----------|-----------------|--------------|
| OpenAPI / Swagger | Парсинг `openapi.yaml/json`, Swagger-аннотации | OpenAPI 3.x как канон |
| gRPC / protobuf | Парсинг `*.proto` | RPC-сервисы → OpenAPI-подобная модель / protobuf-схема |
| GraphQL | Парсинг `*.graphql`/`*.gql` | Introspection-подобная схема |
| Аннотации фреймворков | Spring/JAX-RS (Java), ASP.NET (C#), FastAPI (Python), express-роуты (Node) | Endpoints (метод, путь, params, модель) |

Канонический формат хранения — OpenAPI 3.x (JSON) + метаданные (владелец-контейнер/сервис,
файл-источник, фреймворк). Для gRPC/GraphQL дополнительно сохраняется нативная схема.

## 7. Извлечение развёртывания (deployment)

Источники (по [ADR-0006](adr/0006-deployment-sources.md)):

| Источник | Что извлекается |
|----------|-----------------|
| `Dockerfile` / `docker-compose.yml` | образы, контейнеры, порты, volumes, env, сети |
| Kubernetes (Deployment/Service/Ingress/StatefulSet) | поды, сервисы, экспозиция, реплики, labels/selectors |
| Helm-чарты (`Chart.yaml`, `values.yaml`, `templates/`) | параметризованные k8s-ресурсы |
| ArgoCD (`Application`/`AppProject`) | связка git-репозитория ↔ кластер/namespace, sync policy |
| GitLab CI (`.gitlab-ci.yml`) | стадии, job'ы, окружения, образы раннеров |
| CMake (`CMakeLists.txt` с `add_executable`) | исполняемые модули → отдельные сервисы/контейнеры **даже без Docker** |

Дополнительно: CMake-проекты с исполняемым модулем (`add_executable`, в т.ч. через
`SET(VAR ...)`) дают отдельные контейнеры-сервисы — для монорепо из shell-собранных
C++-модулей без Docker. Имя сервиса — `project()`/каталог проекта.

Результат — `deployment`-модель (способ развёртывания → сервисы) и связи «контейнер → сервис».

## 8. Модель данных (PostgreSQL)

Схема БД — **`archdiscovery`** (`search_path`), см. [ADR-0028](adr/0028-three-services-db-queue.md).

```text
projects(id, name, repo_url, provider, default_branch, token_encrypted, created_at)
analysis_runs(id, project_id, status, stage, progress,
              progress_detail jsonb,  -- message/current/total/unit
              technologies_count, services_count, api_count,
              commit_sha, config jsonb, error text,
              started_at, finished_at)
architecture_snapshots(id, project_id, run_id, report jsonb, generated_at)
api_specs(id, project_id, run_id, kind, name, spec jsonb)      -- openapi|grpc|graphql|annotations
tech_registry(id, project_id, run_id, technologies jsonb)      -- языки, фреймворки, библиотеки, версии
deployment_models(id, project_id, run_id, model jsonb)         -- nodes + relationships
artifacts(id, run_id, kind, path, content bytea/text)          -- syntax.json, cpp, archguard, raw outputs
```

Artifact `syntax` хранит `handlers`, `consumers`, `outbound_calls`, `data_models`,
`handler_links` (S2), `stats` и `errors`.

- `architecture_snapshots.report` — единый публичный JSON-отчёт
  (`technologies`, `api`, `deployment`, `api_flows`, `data_models`, `data_model_links`, `chains`);
  отдельного графового хранилища нет ([ADR-0022](adr/0022-postgres-only.md)).

## 9. Единый JSON-отчёт

Публичный результат запуска — один JSON:
`technologies`, `api`, `deployment`, `api_flows`, `data_models`, `data_model_links`, `chains`.

```json
{
  "technologies": [
    {"name": "Spring Boot", "type": "framework", "version": "3.3.0", "description": "pom.xml"}
  ],
  "api": [
    {
      "service": "products-service",
      "methods": [
        {"operation": "GET /products", "description": "Список продуктов", "technology": "OpenAPI"}
      ]
    }
  ],
  "deployment": [
    {
      "method": "Docker Compose",
      "services": [
        {"name": "api", "image": "nginx", "image_version": "1.25",
         "ports": ["8080:80"], "dependencies": ["db"]}
      ]
    }
  ],
  "api_flows": [
    {"input": {"operation": "POST /orders", "source": "http", "service": "orders-service",
               "handler": {"file": "Orders.java", "line": 42, "symbol": "create"}},
     "path": [...], "output": {"callee": "restTemplate.exchange", "kind": "http",
                               "file": "Orders.java", "line": 57, "urls": ["/api/v1/invoices"]},
     "confidence": 0.75, "status": "partial"}
  ],
  "data_models": [
    {"name": "Order", "kind": "class", "language": "java", "source": "ast",
     "confidence": "high", "file": "Order.java", "line": 10,
     "fields": [{"name": "id", "type": "String", "line": 11}]}
  ],
  "data_model_links": [
    {"operation": "POST /orders", "request": "Order", "response": "Order", "source": "ast"}
  ],
  "chains": [
    {"entry": {"protocol": "rest", "identification": "POST /orders",
               "file": "Orders.java", "line": 42, "service": "orders-service"},
     "steps": [{"number": 1, "technology": "postgresql",
                "identification": "insert into orders ...",
                "data_model": {"name": "Order", "source": "ast"},
                "file": "OrderRepository.java", "line": 57, "callee": "jdbcTemplate.update"}]}
  ]
}
```

- **Технологии** берутся из реестра (`name`, `kind` → `type`, `version`, `evidence` → `description`).
- **API** группируется по сервисам; методы собираются из OpenAPI, annotations, gRPC и GraphQL.
- **Deployment** группируется по способу (Docker Compose, Dockerfile, Kubernetes, Helm, ArgoCD,
  GitLab CI); образ и версия разделяются, порты и зависимости сохраняются.
- **`data_models`** — только модели, связанные с операциями (S1/S2/S3);
  **`data_model_links`** — операция → request/response модель (S1 + S2);
  **`chains`** — структурированные цепочки (entry + шаги), см. §5.3.
- Отчёт хранится в `architecture_snapshots.report`; для старых запусков собирается лениво
  и кешируется. API: `GET /api/runs/{id}/report` (и `?download=true`).
  Решение — [ADR-0021](adr/0021-json-report.md).

## 10. Визуализация (веб)

Свой вьюер ([ADR-0003](adr/0003-frontend-viewer.md)):

- **API-каталог** — единый поиск/фильтры по всем операциям
  (включая syntax handlers для C++/POCO) (OpenAPI/annotations/gRPC/GraphQL),
  панель деталей и deep links без конфликта с hash-роутингом; вкладка скрывается,
  если API не найдены.
- **API-потоки (цепочки)** — список по входной точке: протокол, идентификация
  (endpoint/очередь/топик), число шагов, технологии, сервис, исходник с номером строки.
  Детальный экран показывает шаги (№ / технология / идентификация / модель данных / код)
  и переключатель **Таблица / UML sequence diagram**.
- **Модель данных** — список связанных сущностей (тип, язык, источник/confidence, поля);
  клик открывает карточку сущности с полями и переходом из `api-flow`/шагов цепочки.
- Вкладка **Deployment** скрывается, если нет данных о развёртывании.
- **Обзор** — компактная плашка (URL + статус), статистика запуска и раскрывающееся
  JSON-дерево отчёта с кнопкой скачивания.
- Экспорт: JSON-отчёт (`/report?download=true`), API-каталог CSV, реестр технологий.

## 11. Развёртывание (docker-compose)

Сервисы (см. §4): `web`, `api`, `postgres`.

```yaml
# фрагмент docker-compose.yml (полная версия — в корне репозитория)
services:
  postgres:  { image: postgres:16, volumes: [pgdata:/var/lib/postgresql/data] }
  api:       { build: { context: ./backend,  dockerfile: Dockerfile.api },
               ports: ["${API_PORT:-8000}:8000"], volumes: [data:/data] }
  web:       { build: ./web, ports: ["${WEB_PORT:-8080}:8080"] }
volumes: { data: {}, pgdata: {} }
```

Запуск: `docker compose up -d` → `web` на `:8080`, `api` на `:8000`.

## 12. Нефункциональные требования и границы

- **Изоляция**: анализаторы работают in-process в `api`; сбой одного инструмента не
  валит пайплайн (ошибки уровня инструмента ловятся и помечаются, остальные этапы продолжаются).
- **Масштаб**: очередь задач хранится в PostgreSQL; воркер один, задачи выполняются по одной;
  горизонтальное масштабирование — внешняя очередь/блокировки (v2).
- **UI**: два таба — «Проекты» (серверная пагинация/фильтры/сортировка) и
  «Сканирование» (стадия, прогресс, счётчики, живые обновления).
- **Безопасность**: access token (GitLab/GitHub) хранится зашифрованно (Fernet/KMS), ошибки клонирования
  редактируются; Docker-сокет не используется; контейнеры `api`/`web` —
  `no-new-privileges` + `cap_drop: ALL`, nginx unprivileged; наружу публикуются только
  `api`/`web` (см. [ADR-0014](adr/0014-container-hardening.md)).
- **Ретеншн**: клон удаляется после запуска по умолчанию (`KEEP_REPOS=true` — оставить);
  артефакты хранятся в `/data/artifacts/<run_id>` (см. [ADR-0013](adr/0013-clone-retention.md)).
- **Границы v1**: монорепо поддерживается (несколько манифестов/языков в одном репо), но
  кросс-репозиторные зависимости и runtime-трафик (APM) не покрываются.

## 13. Открытые вопросы и roadmap

Пошаговый план реализации и стратегия тестирования — в
[`docs/plan/development-plan.md`](plan/development-plan.md) и
[`docs/plan/test-plan.md`](plan/test-plan.md).

- Покрытие C++ вне POCO слабое (doxygen/cpp-dependencies дают include/call-графы);
  для POCO routes/внешние вызовы теперь даёт Tree-sitter (ADR-0026).
- Точность привязки «модель данных» к шагам цепочки — эвристика (совпадение имени/таблицы);
  дальнейшее развитие — вывод типов аргументов внешних вызовов.
- Модель данных S3 (inline-shape) и цепочки покрывают not-null случаи; межсервисный анализ
  (runtime/APM) вне границ v1.
- Поддержка монорепо с несколькими deployables и маппинг «код ↔ сервис» требует уточнения.
- Мультиарендность и GitLab/GitHub OAuth — отложены до v2 ([ADR-0008](adr/0008-auth.md)).
