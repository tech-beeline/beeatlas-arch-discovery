# Runbook: эксплуатация ArchDiscovery

## 1. Сервисы и порты

| Сервис | Порт на хосте | Назначение |
|--------|---------------|------------|
| `web` | `${WEB_PORT:-8080}` → 8080 | SPA (unprivileged nginx) |
| `api` | `${API_PORT:-8081}` → 8080 | FastAPI |
| `postgres` | не публикуется | внутренняя сеть compose |

`api` хранит клоны и артефакты в volume `data` и сам выполняет анализаторы.

## 2. Переменные окружения

| Переменная | По умолчанию | Назначение |
|------------|--------------|------------|
| `API_PORT` / `WEB_PORT` | 8081 / 8080 | порты на хосте |
| `POSTGRES_USER/PASSWORD/DB` | archdiscovery | PostgreSQL |
| `DATABASE_URL` | `postgresql+psycopg://...@postgres:5432/...` | подключение к БД |
| — | — | очередь однопоточная, задачи выполняются по одной |
| `DATA_DIR` | `/data` | клоны и артефакты |
| `TOKEN_ENCRYPTION_KEY` | dev-значение | ключ шифрования токенов GitHub/GitLab |
| `GITLAB_URL` | — | GitLab-сервер, к репозиториям которого применяется `GITLAB_TOKEN` |
| `GITLAB_TOKEN` | — | токен по умолчанию для приватных репозиториев на `GITLAB_URL` (токен проекта приоритетнее) |
| `CLONE_TIMEOUT` | 1200 | таймаут `git clone` (с submodules), сек |
| `ANALYZER_TIMEOUT` | 3600 | таймаут задачи анализатора (ArchGuard по языкам), сек |
| `KEEP_REPOS` | `false` | оставлять клон после анализа (для отладки) |

## 3. Запуск, обновление, миграции

```bash
cp .env.example .env        # при необходимости поправьте порты/пароли/ключ
make up                     # docker compose up -d --build
```

Миграции применяются **автоматически** при старте `api`
(`docker-entrypoint.sh` → `alembic upgrade head`). Ручная проверка:

```bash
docker compose exec api alembic current
docker compose exec api alembic upgrade head   # принудительно
```

Обновление версии:

```bash
git pull
docker compose build
docker compose up -d
```

Остановка: `make down` (с удалением volume — `docker compose down -v`, осторожно: удаляет БД).

После перехода на три сервиса удалите осиротевшие контейнеры Redis/Celery:

```bash
docker compose up -d --remove-orphans
docker volume rm archdiscovery_redis  # если остался старый том Redis
```

Если PyPI недоступен в вашей сети, сборка поддерживает альтернативный индекс:

```bash
docker compose build --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
```

## 4. Проверки

```bash
curl -fsS http://localhost:8081/health
make smoke                                  # по PROJECT_ID из окружения
API_URL=http://localhost:8081 GITLAB_URL=https://gitlab.com/group/repo \
  GITLAB_BRANCH=main GITLAB_TOKEN=glpat-... bash scripts/smoke.sh
```

Смоук: создаёт проект (или использует `PROJECT_ID`), запускает анализ, ждёт `done`,
проверяет `report` и `results`.

## 5. Логи и очередь

```bash
docker compose logs -f api
```

Очередь — **в PostgreSQL** (таблица `analysis_runs` со статусами). Один фоновый
воркер `api` выполняет задачи строго по одной.

## 6. Данные и ретеншн

Volumes: `pgdata` (PostgreSQL), `data` (клоны + артефакты).

- По умолчанию **клон удаляется после завершения анализа** (`KEEP_REPOS=false`).
- Артефакты (`/data/artifacts/<run_id>/`) сохраняются; удаление проекта каскадно удаляет записи
  БД, но файлы на volume не чистятся автоматически.

Очистка старых артефактов (пример, старше 7 дней):

```bash
docker run --rm -v archdiscovery_data:/data alpine \
  sh -c 'find /data/artifacts -mindepth 1 -maxdepth 1 -type d -mtime +7 -exec rm -rf {} +'
```

## 7. Бэкап и восстановление

```bash
# PostgreSQL
docker compose exec -T postgres pg_dump -U archdiscovery archdiscovery > backup.sql
cat backup.sql | docker compose exec -T postgres psql -U archdiscovery archdiscovery

# Артефакты (volume)
docker run --rm -v archdiscovery_data:/data -v "$PWD":/backup alpine \
  tar czf /backup/artifacts.tar.gz -C /data artifacts
```

## 8. Безопасность

- Токены GitHub/GitLab хранятся **зашифрованными** (Fernet). Ключ — `TOKEN_ENCRYPTION_KEY`;
  при дефолтном ключе сервис пишет предупреждение в лог. Смена ключа делает старые токены
  нечитаемыми — пересоздайте проекты.
- Ошибки `git clone` **редактируются**: токен заменяется на `***`.
- Токен не возвращается API (`ProjectRead` не содержит поля token).
- Контейнеры `api` и `web`: `no-new-privileges`, `cap_drop: ALL`;
  nginx — unprivileged-образ (порт 8080, без root).
- Docker-сокет не монтируется; анализаторы выполняются in-process в `api`.
- Наружу публикуются только `api`, `web`. Для внешнего доступа ставьте reverse proxy с TLS
  и ограничением по сети/VPN.

## 9. Траблшутинг

| Симптом | Что проверить |
|---------|----------------|
| `clone` 401/403 | токен жив и имеет доступ (`read_repository`/`Contents: read`); для публичных GitHub/GitLab токен не нужен |
| Клон: `could not read Username ... terminal prompts disabled` | у проекта нет токена: задайте `GITLAB_URL` + `GITLAB_TOKEN` в `.env` (токен применится к репозиториям на этом сервере), либо укажите токен в проекте; после правки `.env` — `docker compose up -d --force-recreate api` |
| `Remote branch ... not found` | ветка не указана/неверна — оставьте пустой (авто) или укажите реальную |
| `status=failed` + ошибка | `GET /api/runs/{id}` → `error`; логи `api` |
| C++-анализатор упал | артефакт `pipeline_warnings` в `/results`; логи `api`; doxygen в образе |
| ArchGuard по языку упал | блок `errors` в артефакте `archguard`; Java/Python продолжают работать (TS-парсер 2.3.0 падает на части синтаксиса) |
| Submodules не склонированы | `git clone --recurse-submodules` требует доступ к URL подмодулей; проверьте `.gitmodules` и токен |
| JSON-отчёт пустой/404 | проверьте `GET /api/runs/{id}/report`; для старых запусков отчёт собирается лениво, для новых — на этапе analysis; логи `api` |
| `/handlers` пустой | artifact `syntax` в `/results`; проверьте языки (Java/TS/Python/C++/Go/C#/C), блок `errors` (там будет `DownloadError`, если грамматика тянулась из сети — в образе грамматики локальные), логи `api`, `pip show tree-sitter tree-sitter-java` |
| `/outbound-calls` пустой | P2 ищет HTTP и внешние БД/кэш/очереди по callee/imports; проверьте `outbound_calls` в artifact и лимиты глубины |
| `chains` пустой в отчёте | проверьте `outbound_calls` в artifact `syntax`; `chains` строится в `build_report`; для старых запусков перезапустите анализ |
| REST-цепочки слиплись под именем проекта | сервис syntax-handler'ов должен выводиться из `services/<name>/`; проверьте `services/syntax_api.py::_service_from_path` |
| Модель данных не находится | в `report.data_models` попадают только связанные модели; проверьте `data_model_links` (OpenAPI `requestBody`/`responses`, handler DTO) |
| Запуск падает с `'int' object has no attribute 'startswith'` | OpenAPI `responses` с int-ключами (YAML); актуальная версия обрабатывает `str(status)` |
| Новая вкладка/колонка web не видна | `index.html` отдаётся `no-store`; сделайте F5; проверьте, что `web` пересобран |
| 502 от `web` на `/api/*` | nginx не должен кешировать IP `api`; проверьте `resolver 127.0.0.11` и переменную `$api_upstream` в `web/nginx.conf`, пересоберите `web` |
| Порт занят | измените `API_PORT`/`WEB_PORT` в `.env` |
| Очередь растёт | воркер один; проверьте висящие `queued`/`running` и логи `api` |
| Мало места | очистка артефактов (см. §6), `docker system prune` |

## 10. Удаление проекта

```bash
curl -X DELETE http://localhost:8081/api/projects/<id>
```

Каскадно удаляются запуски, результаты, API-спеки, deployment-модели и снапшоты.
Файлы артефактов на volume удаляются вручную (см. §6).
