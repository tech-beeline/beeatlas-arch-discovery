# ArchDiscovery

Сервис анализа архитектуры: по URL репозитория GitHub или GitLab выгружает код, восстанавливает архитектуру
(связи, API, технологии, deployment) и отдаёт единый JSON-отчёт: технологии, API и deployment.

- Архитектура: [docs/architecture.md](docs/architecture.md)
- Как резолвятся API-flow: [docs/api-flow-resolution.md](docs/api-flow-resolution.md)
- Аудит анализа BeeAtlas по документации: [docs/audit-beeatlas-docs.md](docs/audit-beeatlas-docs.md)
- Решения (ADR): [docs/adr/README.md](docs/adr/README.md)
- План разработки: [docs/plan/development-plan.md](docs/plan/development-plan.md)
- План тестирования: [docs/plan/test-plan.md](docs/plan/test-plan.md)

## Статус

**v1.0** — все фазы P0–P7 реализованы: каркас и CI, проекты/запуски, клон с submodules и анализаторы (ArchGuard + C++),
извлечение API (OpenAPI/gRPC/GraphQL/аннотации) и deployment (compose/Dockerfile/k8s/Helm/ArgoCD/
GitLab CI) с версиями технологий, единый JSON-отчёт, API-каталог,
пагинация/прогресс запусков и веб-интерфейс.
Добавлены **анализ модели данных** (S1 схемы + S2 AST + S3 inline-shape, только связанные
с операциями сущности) и **структурированные цепочки вызовов** (entry + шаги, UML sequence diagram).
Добавлены хардненинг (cap_drop/no-new-privileges, unprivileged nginx, шифрование токенов,
очистка клонов) и runbook.

- [Runbook (эксплуатация)](docs/runbook.md)
- [Дизайн-система (Beeline brandbook)](docs/design-system.md)
- [Архитектура](docs/architecture.md), [ADR](docs/adr/README.md), [планы](docs/plan/README.md)

![Веб-интерфейс в дизайн-системе Beeline](docs/assets/ui-screenshot.png)

### Проверка после установки

```bash
curl -fsS http://localhost:8081/health
PROJECT_ID=<id> bash scripts/smoke.sh   # или GITLAB_URL=... GITLAB_TOKEN=... bash scripts/smoke.sh
make smoke
```

### Веб-интерфейс

Открыть `WEB_PORT` (по умолчанию `http://localhost:8080`). Два верхних таба:

- **Проекты** — таблица проектов с поиском (имя/URL), фильтром провайдера,
  сортировкой (имя/URL/создание/последнее сканирование) и пагинацией
  **10/20/50/100**. Колонки: имя, URL, дата последнего сканирования.
  Здесь же создание проекта («+ Новый проект»), запуск анализа и удаление.
- **Сканирование** — детали выбранного проекта: проект, статус, текущий этап,
  прогресс-бар, длительность, счётчики технологий/сервисов/API. Для активного
  запуска данные обновляются каждые 2.5 с; после завершения доступны вкладки:
  **Обзор**, **API**, **API-потоки**, **Технологии**, **Deployment**, **Модель данных**.
  Во время анализа показываются этап и детальный прогресс: обработано/всего файлов.

![Детальный прогресс анализа](docs/assets/ui-progress-detail.png)
  После завершения анализа верхняя плашка с прогрессом скрывается — остаются URL,
  статус и вкладки.
  **Обзор** — статистика запуска и раскрывающееся JSON-дерево отчёта с кнопкой
  «Скачать JSON».
  Вкладки API/Deployment скрываются, если для них нет данных.
  **API** — каталог всех операций: поиск, фильтры по сервису/методу/источнику,
  пагинация; клик по строке → параметры, тело запроса и схемы ответов; deep link
  `?op=...`.

Клик по проекту открывает его текущее сканирование; deep link —
`/#scan/<project_id>`.

Во вкладке **Технологии** — поиск по имени/версии/основанию, фильтр по типу,
сортировка по колонкам (имя/тип/версия) и CSV-экспорт текущей выборки.

![Проекты](docs/assets/ui-projects.png)

![Сканирование и JSON-отчёт](docs/assets/ui-report-overview.png)

![Технологии](docs/assets/ui-tech.png)

![API-каталог](docs/assets/ui-api-catalog.png)

**API-потоки** — структурированные цепочки вызовов: входная точка (протокол,
идентификация endpoint/очередь/топик, исходник с номером строки) и упорядоченные шаги
(№ / технология / идентификация / модель данных / код). Есть фильтры по сервису и
технологии, сортировка, пагинация; детальный экран поддерживает **Таблица / UML
sequence diagram**. Вкладка скрывается, если цепочек нет.

**Модель данных** — только сущности, связанные с операциями (S1/S2/S3); клик открывает
карточку сущности с полями и переходом из API-потоков.

![API-потоки](docs/assets/ui-api-flows.png)

![Детали API-потока](docs/assets/ui-api-flows-detail.png)

### API

| Метод | Путь | Назначение |
|-------|------|------------|
| GET | `/health` | health-check |
| POST | `/api/analyze` | единый сценарий: `repo_url` + токен → проект по URL (создаётся при отсутствии) + сразу запуск анализа (`202`) |
| POST | `/api/projects` | создать проект (`repo_url` GitHub/GitLab, ветка опционально, токен опционально) |
| GET | `/api/projects?search=&provider=&sort=&order=&page=&per_page=` | проекты: пагинация, фильтры, `last_scan_at` |
| GET | `/api/projects/{id}` | проект |
| DELETE | `/api/projects/{id}` | удалить проект (каскадно удаляет запуски) |
| POST | `/api/projects/{id}/runs` | запустить анализ (`202`, `status=queued`) |
| GET | `/api/runs/{id}` | статус запуска |
| POST | `/api/runs/by-url` | последний запуск + JSON-отчёт по `{"url": ...}` |
| GET | `/api/projects/{id}/runs` | запуски проекта |
| GET | `/api/runs/{id}/results` | технологии, API, deployment, артефакты анализа; syntax handlers добавляются в API |
| GET | `/api/runs/{id}/report` | единый JSON-отчёт (`technologies`, `api`, `deployment`, `api_flows`, `data_models`, `data_model_links`, `chains`) |
| GET | `/api/runs/{id}/handlers` | endpoint → handler (Tree-sitter syntax-index) |
| GET | `/api/runs/{id}/outbound-calls` | handler → outbound HTTP-кандидат (call graph P2) |
| GET | `/api/runs/{id}/frontend` | React frontend API index + routes/UI flows (Phase 2) |
| GET | `/api/runs/{id}/report?download=true` | скачать отчёт как файл |

Публичные репозитории GitHub/GitLab клонируются без токена; ветка необязательна —
если не указана, сервис определяет её по умолчанию (`main`, `master`, …) и запоминает в проекте.

**Единый запуск анализа** — один вызов для внешних систем (CI, роботы, интеграции):
достаточно URL репозитория и токена. API сам найдёт проект по URL (регистр, хвостовой
`/` и суффикс `.git` не важны), создаст его при отсутствии — с именем из URL — и сразу
поставит анализ в очередь. Если проект уже существует, переданный токен обновляет
хранившийся (ротация/отзыв), а анализ запускается с настройками по умолчанию:

```bash
curl -X POST http://localhost:8081/api/analyze \
  -H 'Content-Type: application/json' \
  -d '{"repo_url": "https://gitlab.example.com/group/demo", "token": "glpat-..."}'
# 202: {"project": {...}, "run": {"id": "...", "status": "queued", ...}, "created": true}
# статус: GET /api/runs/{run.id} → done → отчёт: GET /api/runs/{run.id}/report
```

Формат отчёта:

```json
{
  "technologies": [{"name": "Spring Boot", "type": "framework", "version": "3.3.0", "description": "pom.xml"}],
  "api": [{"service": "products-service", "methods": [{"operation": "GET /products", "description": "...", "technology": "OpenAPI"}]}],
  "deployment": [{"method": "Docker Compose", "services": [{"name": "api", "image": "nginx", "image_version": "1.25", "ports": ["8080:80"], "dependencies": ["db"]}]}],
  "api_flows": [{"input": {"operation": "POST /orders", "handler": {"file": "Orders.java", "line": 42, "symbol": "create"}}, "path": [{"symbol": "create", "file": "Orders.java", "line": 42}], "output": {"callee": "restTemplate.exchange", "file": "Orders.java", "line": 57, "urls": ["/api/v1/invoices"], "kind": "http"}, "confidence": 0.75, "status": "partial"}],
  "data_models": [{"name": "Order", "kind": "class", "source": "ast", "confidence": "high", "fields": [{"name": "id", "type": "String"}]}],
  "data_model_links": [{"operation": "POST /orders", "request": "Order", "response": "Order", "source": "ast"}],
  "chains": [{"entry": {"protocol": "rest", "identification": "POST /orders", "file": "Orders.java", "line": 42, "service": "orders-service"}, "steps": [{"number": 1, "technology": "postgresql", "identification": "insert into orders ...", "data_model": {"name": "Order", "source": "ast"}, "file": "OrderRepository.java", "line": 57}]}]
}
```

### Что делает пайплайн

1. `api` клонирует репозиторий в `/data/repos/<run_id>` (shallow, по ветке,
   с submodules через `--recurse-submodules --shallow-submodules`).
2. Определяет технологии **и версии**: теги образов, `FROM` в Dockerfile, `package.json`,
   `requirements.txt`/`pyproject.toml`, `pom.xml` (включая parent), `*.csproj`, Gradle/Maven
   (включая wrapper), `go.mod`, CMake (`find_package`, минимальная версия, C++ standard),
   `.nvmrc`/`.python-version`/`.java-version`.
3. Вызывает анализаторы **in-process** в `api`: ArchGuard по языкам
   (Java/Kotlin/C#/TS/Python/Golang) и C++ (doxygen + include-граф).
4. Строит Tree-sitter syntax-index (Java/TS/Python/C++ POCO/Go/C#/C) для endpoint → handler,
   извлекает API (OpenAPI, gRPC, GraphQL, аннотации фреймворков), **модель данных**
   (S1 схемы, S2 AST, S3 inline-shape) и линки handler → request/response DTO.
5. Строит **структурированные цепочки вызовов** (entry + шаги) и собирает единый JSON-отчёт:
   технологии, сервисы API с методами, deployment, api_flows, data_models, chains.
6. Сохраняет отчёт в PostgreSQL.

## Быстрый старт

```bash
cp .env.example .env      # при конфликте портов поменяйте API_PORT/WEB_PORT
make up                   # docker compose up -d --build
```

- API: http://localhost:8081/health (или `API_PORT` из `.env`)
- UI: http://localhost:8080 (или `WEB_PORT`)

Остановка:

```bash
make down
```

## Локальная разработка

```bash
make venv        # .venv + backend[dev]
make test        # pytest
make lint        # ruff + black --check
make typecheck   # mypy
```

## Контейнеры (docker-compose)

| Сервис | Назначение |
|--------|------------|
| `api` | FastAPI, REST API, очередь задач в PostgreSQL, пайплайн и анализаторы in-process |
| `web` | React/TS SPA (Emotion + axios + TanStack Query + zustand + react-router-dom) |
| `postgres` | PostgreSQL 16 — метаданные и артефакты |

`api` хранит клон и артефакты в локальном volume `data` (`/data`).

### Токен для приватных GitLab-репозиториев

Порядок выбора токена при клонировании:

1. токен проекта (поле «Токен» в форме создания проекта) — если задан;
2. `GITLAB_TOKEN` — только для репозиториев на сервере из `GITLAB_URL`;
3. без авторизации.

То есть один раз указав в `.env` свой GitLab и токен, можно создавать проекты
без токена:

```bash
GITLAB_URL=https://gitlab.example.com
GITLAB_TOKEN=<personal|project access token с read_repository>
```

`docker-compose.yml` прокидывает эти переменные в контейнер `api`; после правки
`.env` нужен `docker compose up -d --force-recreate api`.

## Лицензия

Apache License 2.0 — см. [LICENSE](LICENSE).
