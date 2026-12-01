# ADR-0031: Удаление C4-диаграммы и Graphviz

- **Статус:** Принято
- **Дата:** 2026-12-01

## Контекст

C4 container-диаграмма (ADR-0003, ADR-0020) строилась из внутренней архитектурной
модели: `build_model` → Structurizr workspace/DSL → `architecture_snapshots.workspace` →
Graphviz `fdp` (SVG) + Mermaid в UI.

На практике:

- диаграмма дублировала данные из `deployment`/`api` и требовала отдельного слоя
  (`pipeline/model.py`, `pipeline/structurizr/`, `services/c4_graphviz.py`);
- Graphviz и шрифты занимали место в образе `api`;
- UI-вкладка C4 и зависимости (`mermaid`) усложняли фронтенд.

Пользователи работают с JSON-отчётом, API-каталогом, цепочками вызовов и моделью данных;
C4-диаграмма не используется.

## Решение

Удалить C4-диаграмму целиком:

- **backend**: `pipeline/model.py`, `pipeline/structurizr/`, `services/c4_graphviz.py`,
  `services/structurizr.py`, `api/routes/c4.py`; endpoints `/c4.model` и `/c4.svg`;
  колонки `architecture_snapshots.dsl`/`workspace` (миграция 0002); пакет `graphviz`
  из образа `api`;
- **frontend**: вкладка C4, `C4View`, `getC4Model`/`useGetC4ModelQuery`, типы `C4*`,
  зависимость `mermaid`, C4-стили.

`services_count` считается по deployment-модели (compose + Dockerfile + CMake).

## Альтернативы

- Оставить диаграмму, но убрать Graphviz (только Mermaid) — всё равно требует
  внутренней C4-модели и workspace.
- Оставить только API/JSON, без UI — отклонено: код C4-модели остаётся мёртвым.

## Последствия

- Отчёт содержит `technologies`, `api`, `deployment`, `api_flows`, `data_models`,
  `data_model_links`, `chains`; C4-данных больше нет.
- `architecture_snapshots` хранит только `report` (+ метаданные).
- Образ `api` меньше, фронтенд без `mermaid`.
- ADR-0003/0020/0027 считаются заменёнными этим решением.
