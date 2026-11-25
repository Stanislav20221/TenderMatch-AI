# TenderMatch AI frontend

Frontend построен на Next.js App Router, React и TypeScript. Он получает реальные данные через прокси Next.js к существующему FastAPI и не подставляет демонстрационные результаты поиска.

## Локальный запуск

Требуется Node.js 22.6 или новее.

```powershell
Set-Location F:\PDVECTOR\TenderMatch-AI\frontend
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
npm ci
npm run dev
```

Откройте <http://localhost:3000>. В `frontend/.env.local` задаётся серверный `BACKEND_URL`; при отсутствии переменной используется `http://127.0.0.1:8000`. Не передавайте backend URL или секреты через переменные `NEXT_PUBLIC_*`.

## Экраны

- `/` — поиск через `POST /api/match`, выбор Exact/HNSW, категории, типа и технических условий. Результаты появляются только после отправки формы. `503` от backend отображается как отдельное состояние.
- `/catalog` — read-only каталог через `GET /api/equipment` и `GET /api/catalog/stats`.
- `/quality` — сохранённый отчёт через `GET /api/quality/latest`, сравнение Recall/MRR, Exact/HNSW и детализация запросов. Отчёт не запускает оценку и не вызывает OpenAI.

Распознавание требований выполняется запросом `POST /api/requirements/extract`; распознанные значения требуют явного подтверждения пользователем и сами по себе не запускают поиск.

## Проверки

```powershell
npm run test
npm run typecheck
npm run lint
npm run build
```

Unit-тесты запускаются встроенным Node.js test runner и не требуют FastAPI, PostgreSQL или OpenAI.
