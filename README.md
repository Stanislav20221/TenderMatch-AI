# TenderMatch AI

TenderMatch AI — MVP для поиска оборудования в каталоге по тексту технической заявки. Система сочетает семантический поиск по embeddings с SQL-фильтрами и проверкой технической совместимости. Каталог и эталонные запросы в репозитории синтетические.

## Возможности

- FastAPI API для поиска оборудования, каталога и статистики.
- Поиск по cosine similarity с pgvector: точный режим Exact и приближённый HNSW.
- Сначала применяются доступные фильтры категории и технических параметров, затем ранжируются допустимые кандидаты. Неизвестные обязательные характеристики возвращаются отдельно от подтверждённо совместимых; несовместимые позиции исключаются.
- Детерминированное извлечение категории, типа и технических требований из русского текста без LLM.
- Адаптивный интерфейс Next.js для поиска, просмотра каталога и анализа качества.
- Оценка поиска по Recall@K и MRR, сравнение выдач Exact/HNSW и детализация по запросу.

## Стек и структура

- **Backend:** Python 3.13, FastAPI, Pydantic, SQLAlchemy, Alembic.
- **Хранилище:** PostgreSQL 17, pgvector 0.8.7, cosine distance, HNSW с `vector_cosine_ops`.
- **Frontend:** Next.js App Router, React, TypeScript.
- **Embeddings:** OpenAI `text-embedding-3-small`, 1536 измерений. Секретный API-ключ используется только backend-процессом.

```text
app/api/                 FastAPI-маршруты
app/schemas/             Pydantic-контракты
app/services/            поиск, совместимость, извлечение требований,
                         embeddings и чтение отчёта качества
alembic/                 миграции PostgreSQL
scripts/                 загрузка каталога, индексация, аудит и оценка
data/catalog.json        синтетический каталог из 80 позиций
data/evaluation_queries.json  20 предварительных эталонных запросов
reports/                 сохранённые аудит и отчёт оценки
frontend/                приложение Next.js и unit-тесты
tests/                   Python unit- и интеграционные тесты
```

## Результаты текущей оценки

Сохранённый отчёт `reports/search_quality_latest.json` содержит следующие результаты на 20 запросах и 80 позициях синтетического каталога:

| Метрика | Exact | HNSW |
| --- | ---: | ---: |
| Recall@1 | 81,7% | 81,7% |
| Recall@3 | 100% | 100% |
| Recall@5 | 100% | 100% |
| MRR | 1,000 | 1,000 |

Все 20 запросов имеют положительные эталоны; корректность пустой выдачи не измерялась. В каждом запросе технические фильтры оставляли от 1 до 3 допустимых позиций. Разметка предварительная и требует экспертной проверки. Эти результаты **не подтверждают универсальную точность на реальных тендерах**. Similarity — мера близости векторов, а не вероятность технического соответствия.

Для насосов совпадение отдельных ограничений Q и H само по себе не доказывает рабочую точку. Для этого нужна Q–H характеристика насоса; сервис сохраняет соответствующее предупреждение.

## Требования

- Windows 11 и PowerShell 7 (команды можно адаптировать для других ОС).
- Python 3.13.
- Node.js 22.6 или новее (для Next.js 16 и встроенного запуска TypeScript-тестов).
- Docker Desktop с Linux Engine и Docker Compose v2 — для локального PostgreSQL.

## Локальный запуск

### Backend и PostgreSQL

В PowerShell из каталога проекта:

```powershell
Set-Location F:\PDVECTOR\TenderMatch-AI
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Задайте локальный пароль PostgreSQL в `.env`. Команда выше не перезаписывает уже существующий `.env`. Создайте и активируйте окружение, установите backend:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Запустите PostgreSQL проекта и примените миграции:

```powershell
docker compose up -d --wait db
alembic upgrade head
```

Compose публикует PostgreSQL на `127.0.0.1:55433` (внутренний порт контейнера `5432`) и использует отдельные именованные volumes с префиксом `tendermatch_ai_infra`. Изолированный сервис тестовой PostgreSQL доступен только через профиль `integration` на `127.0.0.1:55434`.

При необходимости загрузите синтетический каталог (80 SKU; команда не вызывает OpenAI):

```powershell
python -m scripts.generate_catalog
python -m scripts.load_catalog
```

Запустите API:

```powershell
uvicorn app.main:app --reload
```

Основные маршруты:

- `GET /health` — состояние API и PostgreSQL.
- `GET /api/equipment`, `GET /api/equipment/{id}`, `GET /api/catalog/stats` — read-only каталог.
- `POST /api/requirements/extract` — детерминированный разбор заявки без LLM API.
- `POST /api/match` — поиск Exact или HNSW с проверкой совместимости.
- `GET /api/quality/latest` — чтение сохранённого JSON-отчёта; не запускает оценку и не вызывает OpenAI.
- `GET /docs` — Swagger UI.

### Frontend

В отдельном PowerShell:

```powershell
Set-Location F:\PDVECTOR\TenderMatch-AI\frontend
Copy-Item .env.example .env.local
npm ci
npm run dev
```

Откройте <http://localhost:3000>. По умолчанию Next.js проксирует `/api/backend/*` на `http://127.0.0.1:8000`. Адрес меняется через серверную переменную `BACKEND_URL`; не используйте для неё префикс `NEXT_PUBLIC_`.

## Few-shot классификация

Для локальных правил и few-shot LLM доступны режимы `rules`, `llm` и `hybrid` API `POST /api/classification/analyze`. Платный режим отключён конфигурацией по умолчанию и требует явного подтверждения в интерфейсе и теле backend-запроса. Подробные параметры, независимый набор из 40 заявок и команды оценки описаны в [CLASSIFICATION.md](CLASSIFICATION.md).

## Индексация и стоимость API

`python -m scripts.embed_catalog --dry-run` показывает план индексации без OpenAI-запросов. Реальная индексация требует `OPENAI_API_KEY` в локальном `.env` и явного подтверждения платных вызовов:

```powershell
python -m scripts.embed_catalog --batch-size 32 --confirm-paid-api-calls
```

Команда выше приведена только для документации и автоматически не запускается. API поиска также создаёт query embedding только при отправленном пользователем запросе на поиск. Извлечение требований, unit-тесты и чтение сохранённого отчёта не требуют OpenAI.

Для проверки эталонной разметки без поиска и embeddings:

```powershell
python -m scripts.evaluate_recall data/evaluation_queries.json --audit-only
```

Полная оценка использует embeddings текстов запросов и требует отдельного явного подтверждения платных API-вызовов:

```powershell
python -m scripts.evaluate_recall data/evaluation_queries.json --confirm-paid-api-calls
```

## Тесты и проверки

Python unit-тесты не требуют внешнего API. Интеграционные тесты пропускаются, если `TEST_DATABASE_URL` не задана; при запуске они проверяют, что URL указывает только на `tendermatch_test` на `127.0.0.1:55434`.

```powershell
python -m pytest tests -q
```

Frontend-проверки выполняются без backend, PostgreSQL и OpenAI:

```powershell
Set-Location F:\PDVECTOR\TenderMatch-AI\frontend
npm run test
npm run typecheck
npm run lint
npm run build
```

## Данные и ограничения

`data/catalog.json`, `data/evaluation_queries.json` и сохранённые файлы в `reports/` включены для воспроизводимости. Они содержат синтетические позиции и предварительные эталонные метки, а не реальные предложения поставщиков или проверенную экспертную разметку. До применения к реальным закупкам нужны реальные данные с разрешённым использованием, экспертная разметка с отрицательными и пустыми случаями и отдельная оценка качества на репрезентативном наборе тендеров.
