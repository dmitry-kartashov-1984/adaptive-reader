# Адаптивное чтение

[![CI/CD pipeline](../../actions/workflows/pipeline.yml/badge.svg?branch=main)](../../actions/workflows/pipeline.yml)

Учебное веб-приложение на Python: пользователь читает главу из двух параграфов, проходит поэтапные тесты по абзацам с повторами при непрохождении порога, затем выходной тест из 12 вопросов с таймером 15 минут на первом проходе. В конце строится цветовая карта итераций, таблицы и графики, включая коэффициент корреляции успеваемости и числа попыток.

> Бейдж использует относительную ссылку GitHub Actions и начинает отображаться после первого push в `main`. Если репозиторий переименован или нужен абсолютный адрес, замените ссылку на `https://github.com/<owner>/<repo>/actions/workflows/pipeline.yml/badge.svg`.

## Возможности

- **Авторизация:** регистрация по номеру группы, номеру в списке и паролю; логин генерируется как `ИС-21-05`. Пароли хранятся только как PBKDF2-HMAC-SHA256-хеши с индивидуальной солью. Сессия — подписанная HttpOnly-cookie; для REST-клиентов возвращается Bearer-токен.
- **Контент-модуль (администратор):** главы, ровно два параграфа, абзацы с возрастающей сложностью, вопросы, смысловые группы и ключи. Ключи принимаются открытым текстом только при создании/замене и сразу хешируются; API никогда не возвращает ключи и хеши.
- **Поэтапный тест:** после параграфа показываются вопросы по его абзацам (от простого абзаца к сложному). Для каждого абзаца считается доля верных ответов. При доле ниже порога (`PASS_THRESHOLD`, по умолчанию 0.7) абзац возвращается с той же попыткой `iteration + 1`; правильные ответы и разбор не показываются. Можно нажать «Сдаться и перейти дальше» — абзац засчитывается как пропущенный. Второй параграф открывается после завершения первого.
- **Выходной тест:** ровно 12 вопросов из числа встречавшихся в тестах параграфов. Если базовый вопрос (12 вопросов с `is_final_base = true`) хотя бы раз был отвечен верно, он сохраняется; иначе заменяется наиболее близким небазовым вопросом: та же `semantic_group` → тот же абзац → лексическое сходство (Jaccard по значимым словам) → близость позиции. Подсказки, текст абзаца, сложность и ключи не показываются. Первый проход по главе имеет серверный дедлайн `started_at + 15 минут`; повторный запуск продолжает активный проход без сброса таймера. После истечения срока ответы не учитываются, проход закрывается с `timed_out = true`. Повторные проходы — без таймера.
- **Аналитика:** фон каждого абзаца раскрашивается для каждой итерации от красного (`hsl(0 …)`, 0 %) до фиолетового (`hsl(270 …)`, 100 %); в интерфейсе можно переключать итерации. Пирсон `r` считается между числом попыток абзаца и его итоговой долей верных ответов; дополнительно строится накопленный `r` по числу попыток и диаграмма рассеяния с линейным трендом.
- **Файл лога:** `logs/answers.jsonl` (путь задаётся `ANSWER_LOG_PATH`). Каждая строка — JSON с `user`, `mode` (`paragraph`/`final`), `question_id`, `question`, `answer`, `is_correct`, временем и идентификаторами попытки.
- **Админ-панель** `/admin`: добавление/удаление глав, параграфов, абзацев, вопросов и ключей, переключение базового вопроса и публикации.
- **Кеш чтения (занятие 12):** cache-aside с TTL 300 с для `GET /api/chapters` и `GET /api/chapters/{id}`. Redis при наличии `REDIS_URL`, иначе локальный потокобезопасный TTL-кеш в памяти. Версия контента хранится в БД (`content_state`) и повышается в той же транзакции, что и правка контента администратором, поэтому инвалидация не ждёт TTL; ответы содержат `X-Cache: HIT|MISS` и `X-Content-Version`. При недоступности Redis приложение не падает, а переходит на локальный кеш.
- **Очередь уведомлений (занятие 12):** transactional outbox. Завершение выходного теста в одной транзакции с ответами создаёт событие `final_test_completed`; воркер доставляет его в канал `console` (JSONL-файл уведомлений), повторяет при ошибке с экспоненциальным backoff и после исчерпания попыток помещает в DLQ. Есть аренда (lease) событий, восстановление просроченной аренды, идемпотентность доставки и ручной повтор DLQ из админки.
- **Наблюдаемость (занятие 12):** `/metrics` в формате Prometheus (HTTP-метрики, бизнес-счётчики, gauges очереди и кеша), `GET /api/admin/observability` — SLI/SLO, бюджет ошибок, бизнес-метрики и воронка, страница `/observability` для администратора с управлением очередью.

## Стек

FastAPI 0.115, SQLAlchemy 2.0, Alembic, PostgreSQL 16 (продакшен и CI), SQLite (локальная разработка и тесты), Redis 7 (опционально, кеш), Jinja2 + vanilla JS/CSS без внешних CDN, собственный Prometheus-совместимый реестр метрик, pytest, ruff, GitHub Actions. Версии зафиксированы в `requirements.txt`.

## Быстрый старт

```bash
python -m venv venv
# Windows: venv\Scripts\activate
# Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
# замените SECRET_KEY: python -c "import secrets; print(secrets.token_urlsafe(32))"
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload
```

Откройте <http://127.0.0.1:8000>. `python -m app.seed` идемпотентно создаёт главу «Алгоритмы поиска: от линейного к двоичному» (2 параграфа × 3 абзаца × 6 вопросов = 36 вопросов, 12 базовых) и администратора `ADMIN_LOGIN`. Если `ADMIN_PASSWORD` не задан, пароль генерируется и печатается один раз. Документация API — `/docs`.

Опционально для занятия 12:

```bash
# Redis для кеша (без него используется локальный TTL-кеш в памяти)
# REDIS_URL=redis://localhost:6379/0
# фоновая обработка очереди уведомлений:
python -m app.worker --once      # один проход: захват, доставка, повторы, DLQ, очистка SLI
python -m app.worker --loop      # постоянный воркер с паузой --interval 5
```

### PostgreSQL локально

```bash
docker compose up -d db
# в .env: DATABASE_URL=postgresql+psycopg://adaptive:adaptive@localhost:5432/adaptive_reader
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload
```

Полный запуск в Docker: `docker compose up --build` (контейнер приложения сам применяет `alembic upgrade head`).

## Хранилище и модель данных

Выбрана реляционная PostgreSQL: предметная область сильно связана (глава → параграфы → абзацы → вопросы → ключи; пользователи → попытки → ответы; проходы выходного теста → вопросы прохода → ответы), а внешние ключи, UNIQUE/CHECK и транзакции дают целостность на уровне БД; SQLite используется только локально и в тестах, один и тот же DDL переносится через SQLAlchemy/Alembic. Основные сущности: `users` (уникальные `login` и пара `group_no, list_no`), `chapters`, `paragraphs` (CHECK `position IN (1,2)`, UNIQUE `chapter_id, position`), `blocks` (CHECK положительных позиции и сложности, UNIQUE `paragraph_id, position`), `questions` (UNIQUE `block_id, position`, `semantic_group`, `is_final_base`), `answer_keys` (1:1 к вопросу, только хеш), `block_attempts` (итерации абзаца, UNIQUE `user_id, block_id, iteration`, CHECK доли 0..1 и `correct_count <= total_count`), `block_answers` (UNIQUE `block_attempt_id, question_id`), `final_runs` (UNIQUE `user_id, chapter_id, run_no`; частичный уникальный индекс не более одного первого прохода), `final_questions` (UNIQUE `final_run_id, position` и `final_run_id, question_id`, CHECK позиции 1..12), `final_answers`. Обязательные поля, ссылки и допустимые значения обеспечиваются ограничениями БД; возрастание сложности абзацев, число базовых вопросов = 12 и доступность параграфов проверяются в коде приложения.

Таблицы занятия 12: `content_state` (одна строка id=1, версия контента для ключей кеша; повышается в транзакции правки контента), `outbox_events` (события очереди: `event_type`, уникальный `idempotency_key`, JSON `payload`, состояние `pending|processing|delivered|dlq` с CHECK, `attempts`, `max_attempts`, `next_attempt_at`, аренда `lease_expires_at`, `last_error`, время создания/доставки), `notification_deliveries` (попытки доставки: `attempt >= 1`, статус `sent|failed`; частичный уникальный индекс `uq_notification_deliveries_sent_event` на `outbox_event_id WHERE status = 'sent'` не позволяет записать две успешные доставки одного события), `sli_minute_buckets` (минутные бакеты HTTP-запросов: `requests_total`, `errors_5xx`, `client_errors_4xx` и накопительные счётчики задержки `le_100/300/1000 ms`, `gt_1000_ms` для долговременного расчёта SLI и бюджета ошибок).

## Миграции

Упорядоченные версии лежат в `alembic/versions/` и не сжаты:

1. `0001_initial_content` — пользователи, главы, параграфы, абзацы, вопросы, ключи.
2. `0002_study_attempts` — попытки абзацев и ответы поэтапного теста.
3. `0003_final_testing` — проходы выходного теста, вопросы прохода и ответы.
4. `0004_final_base_indexes` — признак базового вопроса и индексы выборок.
5. `0005_cache_outbox_observability` — версия контента для кеша, transactional outbox, доставки уведомлений и минутные SLI-бакеты.

Развернуть схему на пустой БД: `alembic upgrade head`. Проверить отсутствие расхождений с моделями: `alembic check`.

## Индексы (кроме первичных ключей)

| Индекс | Таблица / колонки | Под какой запрос создан |
|---|---|---|
| `uq_users_login` | `users(login)` | вход по логину `POST /api/auth/login` и проверка уникальности |
| `uq_users_group_list` | `users(group_no, list_no)` | запрет повторной регистрации и генерация логина |
| `ix_chapters_published_id` | `chapters(is_published, id)` | пагинированный список опубликованных глав `GET /api/chapters?page=&size=` |
| `ix_questions_semantic_group` | `questions(semantic_group)` | подбор близких вопросов одной смысловой группы для замены |
| `ix_questions_block_base` | `questions(block_id, is_final_base)` | выборка базовых вопросов главы и вопросов абзаца |
| `ix_block_attempts_user_completed` | `block_attempts(user_id, completed_at)` | хронологическая динамика попыток пользователя для аналитики |
| `ix_block_attempts_block_id` | `block_attempts(block_id)` | проверка истории абзаца и каскадное удаление |
| `ix_block_answers_question_correct` | `block_answers(question_id, is_correct)` | определение «был ли вопрос отвечен верно» при сборке выходного теста |
| `ix_final_runs_user_chapter_started` | `final_runs(user_id, chapter_id, started_at)` | история проходов выходного теста пользователя по главе |
| `uq_final_runs_one_first` (частичный) | `final_runs(user_id, chapter_id) WHERE is_first` | гарантия ровно одного первого ( timed ) прохода на пользователя и главу |
| `ix_final_questions_question_id` | `final_questions(question_id)` | проверка использования вопроса и запрет его удаления |
| `ix_final_questions_base_question_id` | `final_questions(base_question_id)` | связь замены с базовым вопросом |
| `ix_final_answers_question_id` | `final_answers(question_id)` | проверка истории ответов и запрет удаления вопроса |
| `uq_outbox_events_idempotency_key` | `outbox_events(idempotency_key)` | идемпотентность создания события (одно событие на проход выходного теста) |
| `ix_outbox_events_state_next_attempt` | `outbox_events(state, next_attempt_at)` | выборка готовых к обработке событий воркером (`state='pending' AND next_attempt_at <= now`) |
| `ix_outbox_events_state_lease` | `outbox_events(state, lease_expires_at)` | поиск событий с истёкшей арендой воркера при восстановлении |
| `ix_outbox_events_aggregate` | `outbox_events(aggregate_type, aggregate_id)` | поиск событий по доменному объекту (например, проходу выходного теста) |
| `uq_sli_minute_buckets_bucket_start` | `sli_minute_buckets(bucket_start)` | upsert минутного бакета и выборка окна SLO |
| `uq_notification_deliveries_sent_event` (частичный) | `notification_deliveries(outbox_event_id) WHERE status = 'sent'` | идемпотентность доставки: не более одной успешной доставки на событие |
| `ix_notification_deliveries_event_id` | `notification_deliveries(outbox_event_id)` | история попыток доставки события |
| `ix_notification_deliveries_delivered_at` | `notification_deliveries(delivered_at)` | расчёт SLI доставки за окно SLO |

Также UNIQUE-ограничения создают индексы для пар `(chapter_id, position)`, `(paragraph_id, position)`, `(block_id, position)`, `(user_id, block_id, iteration)`, `(final_run_id, position)`, `(outbox_event_id)` в доставках и `(bucket_start)`.

## API (основное)

Все ответы — JSON; ошибки — `{"detail": "..."}`. Аутентификация: cookie сессии или `Authorization: Bearer <access_token>`.

| Метод | Путь | Назначение |
|---|---|---|
| POST | `/api/auth/register` | регистрация по `group_no`, `list_no`, `password` → 201 |
| POST | `/api/auth/login` | вход → токен и cookie |
| POST | `/api/auth/logout` | выход → 204 |
| GET | `/api/auth/me` | текущий пользователь |
| GET | `/api/chapters?page=&size=` | пагинированный список глав (админ видит черновики) |
| GET | `/api/chapters/{id}` | текст главы без вопросов и ключей |
| GET | `/api/chapters/{id}/progress` | прогресс по параграфам/абзацам и проходы выходного теста |
| GET | `/api/paragraphs/{id}/test` | вопросы по незавершённым абзацам параграфа |
| POST | `/api/blocks/{id}/attempts` | ответы на вопросы абзаца → доля, порог, повтор/завершение (201) |
| POST | `/api/blocks/{id}/give-up` | сдаться по абзацу (201) |
| POST | `/api/chapters/{id}/final/start` | старт/продолжение выходного теста (200/201) |
| GET | `/api/final-runs/{id}` | состояние прохода; просроченный первый проход закрывается |
| POST | `/api/final-runs/{id}/submit` | отправка ответов и оценивание |
| GET | `/api/chapters/{id}/analytics` | цвета итераций, таблицы, корреляция, проходы |
| POST | `/api/admin/chapters` | создать главу (201) |
| GET | `/api/admin/chapters/{id}/structure` | структура главы для админа (без ключей и хешей) |
| PATCH / DELETE | `/api/admin/chapters/{id}` | изменить / удалить главу (200 / 204; с историей — 409) |
| POST / PATCH / DELETE | `/api/admin/paragraphs…`, `/api/admin/blocks…`, `/api/admin/questions…` | управление параграфами, абзацами, вопросами и ключами |
| GET | `/api/health` | проверка живости |
| GET | `/metrics` | метрики Prometheus: HTTP, бизнес-счётчики, очередь, кеш |
| GET | `/api/admin/observability` | SLI/SLO, бюджет ошибок, бизнес-метрики и воронка (админ) |
| GET | `/api/admin/queue?limit=` | статистика очереди и последние события с доставками (админ) |
| POST | `/api/admin/queue/process?limit=` | один проход воркера вручную (админ) |
| POST | `/api/admin/queue/{event_id}/retry` | вернуть событие из DLQ в очередь (админ) |
| GET | `/observability` | HTML-дашборд наблюдаемости и очереди (админ) |

Списки (главы, история проходов в прогрессе/аналитике) не выполняют запросов на каждый элемент: структура главы загружается жадными `selectinload`, список глав — одним запросом с коррелированными подзапросами. Операции, меняющие несколько записей (попытка + ответы, проход + 12 вопросов, финализация + 12 ответов), фиксируются одной транзакцией; при ошибке выполняется rollback. Файл лога дописывается после успешного commit (БД — источник истины), под блокировкой и в режиме JSON Lines.

## Занятие 12: кеш, очередь, SLO и наблюдаемость

### Кеш чтения

- Cache-aside для `GET /api/chapters` и `GET /api/chapters/{id}` с TTL `CACHE_TTL_SECONDS` (по умолчанию 300 с); ответы содержат `X-Cache: HIT|MISS` и `X-Content-Version`.
- Бэкенд: Redis (`redis==5.2.1`), если задан `REDIS_URL` или `CACHE_BACKEND=redis`; иначе потокобезопасный локальный TTL-кеш в памяти. `CACHE_BACKEND=auto` выбирает Redis при наличии URL.
- Инвалидация: ключ включает версию контента из таблицы `content_state` (одна строка id=1). Любая правка контента администратором повышает версию в той же транзакции (`bump_content_version` перед `commit`), поэтому новые запросы получают новый ключ сразу, не дожидаясь TTL.
- Деградация: при недоступном Redis запросы не падают — фасад переходит на локальный кеш, фиксирует счётчик ошибок и пробует Redis повторно через 30 с. При `FORCE_REDIS=true` (используется в CI) недоступность Redis считается ошибкой конфигурации.

### Очередь уведомлений (transactional outbox)

- Финализация выходного теста в одной транзакции с `FinalAnswer` создаёт событие `outbox_events` (`event_type = final_test_completed`, `idempotency_key = final_test_completed:run:<run_id>`, JSON `payload`). При откате транзакции не сохраняется ни результат, ни событие.
- Воркер `python -m app.worker --once | --loop` (флаги `--limit`, `--interval`, `--max-iterations`, `--no-prune`) захватывает пакет событий с арендой `OUTBOX_LEASE_SECONDS`, доставляет в канал `console` (JSONL-файл `NOTIFICATIONS_LOG_PATH` + запись в лог) и завершает событие.
- Повторы: экспоненциальный backoff `OUTBOX_RETRY_BASE_SECONDS * 2^(attempt-1)` с ограничением `OUTBOX_RETRY_MAX_SECONDS`; после `OUTBOX_MAX_ATTEMPTS` попыток событие переходит в `dlq`. Просроченная аренда (`processing` с истёкшим `lease_expires_at`) восстанавливается: событие возвращается в `pending` или при исчерпании попыток попадает в `dlq`. Каждая попытка пишется в `notification_deliveries` (`sent`/`failed`, ошибка).
- Идемпотентность: перед доставкой проверяется наличие успешной доставки события; частичный уникальный индекс `uq_notification_deliveries_sent_event` гарантирует не более одной записи `sent` на событие. Доставка работает в режиме at-least-once: при сбое между внешним эффектом (запись JSONL) и `commit` возможно повторное уведомление; потребитель различает доставки по `idempotency_key` и `event_id`.
- Ручное управление: `POST /api/admin/queue/process` запускает один проход, `POST /api/admin/queue/{event_id}/retry` возвращает событие из DLQ в очередь (сбрасывает `attempts`); страница `/observability` показывает очередь, доставки и ошибки.

### SLI/SLO, бюджет ошибок и бизнес-метрики

- Долговременные минутные бакеты `sli_minute_buckets` пишутся middleware на каждый HTTP-запрос (кроме `/metrics` и `/static/*`): `requests_total`, `errors_5xx`, `client_errors_4xx`, накопительные интервалы задержки `le_100/300/1000 ms` и `gt_1000 ms`.
- Цели по умолчанию: доступность ≥ 99.9 % (`SLO_AVAILABILITY_TARGET`, окно `SLO_WINDOW_DAYS = 28` дней, SLI = 1 − 5xx / все запросы); задержка — не менее 99 % запросов ≤ `SLO_LATENCY_MS = 300` мс (приближение p99 по гистограмме); свежесть очереди — старейшее `pending/processing` событие не старше `SLO_OUTBOX_MAX_AGE_SECONDS = 120` с; доставка — успешных ≥ `SLO_DELIVERY_SUCCESS_TARGET = 99 %` и в пределах `SLO_DELIVERY_WITHIN_SECONDS = 60` с.
- Бюджет ошибок считается двумя способами: по минутам `(1 − target) × окно_минут` (для 28 дней и 99.9 % — 40.32 мин; «плохая минута» — бакет с `errors_5xx > 0`) и по отказам `(1 − target) × запросы`. Отчёт `GET /api/admin/observability` отдаёт SLI, остаток и процент израсходованного бюджета, `overall_met`, а также бизнес-метрики (студенты, попытки по абзацам и доля прохождения, отказы, завершённые выходные тесты, средний балл и доля сдачи) и воронку: регистрация → тесты по абзацам → завершённый выходной тест → сданный выходной тест.
- `/metrics` отдаёт текст в формате Prometheus: `http_requests_total`, `http_request_duration_seconds_bucket/sum/count`, бизнес-счётчики (`adaptive_reading_users_registered_total`, `adaptive_reading_paragraph_attempts_total`, `adaptive_reading_blocks_given_up_total`, `adaptive_reading_final_tests_completed_total`, `adaptive_reading_outbox_events_total`, `adaptive_reading_notifications_total`), счётчики кеша и gauges `adaptive_reading_outbox_events{state=...}`, `adaptive_reading_outbox_oldest_age_seconds`, `adaptive_reading_cache_info`.
- Воркер при каждом проходе удаляет SLI-бакеты старше `SLI_RETENTION_DAYS`.

## Тесты и линтер

```bash
ruff check .
pytest -q
```

Тесты используют временный файл SQLite; если задан `TEST_DATABASE_URL` (в CI — PostgreSQL 16), используются он и сервис-контейнер. По умолчанию тесты кеша работают на локальном TTL-кеше в памяти; если заданы `TEST_REDIS_URL` и `TEST_FORCE_REDIS=true`, проверяется Redis-бэкенд (в CI — отдельный job с Redis 7). Отдельный тест проверяет деградацию на локальный кеш при недоступном Redis, а юнит-тесты — повтор, backoff, аренду, DLQ, идемпотентность, откат транзакции финализации, расчёт SLO/бюджета ошибок и `/metrics`. CI отдельно разворачивает схему на чистой PostgreSQL командой `alembic upgrade head`, проверяет `alembic check` и запускает smoke-проход CLI-воркера.

## CI/CD

Пайплайн: `.github/workflows/pipeline.yml`.

- **При каждом push и pull request:** job `lint` (установка зависимостей, `ruff check .`), затем `test` (PostgreSQL 16 как service-контейнер, `pip install -r requirements.txt`, `alembic upgrade head`, `alembic check`, `pytest -q`, `python -m app.worker --once --no-prune`) и параллельно `redis-cache` (Redis 7 как service-контейнер, `TEST_REDIS_URL` + `TEST_FORCE_REDIS=true`, `pytest -q`). Пароль сервис-контейнера `postgres` — одноразовый локальный для CI и не является боевым секретом; `SECRET_KEY` генерируется из идентификатора запуска.
- **При push в `main`:** после зелёных `lint`, `test` и `redis-cache` job `release` применяет миграции к чистой PostgreSQL, собирает `dist/adaptive-reader-<sha>.zip` и `.tar.gz` и публикует GitHub Release `v1.0.<run_number>`. Это автоматический релиз-артефакт (CD).
- **Внешний деплой:** job `deploy` вызывает Render Deploy Hook, если в GitHub Secrets задан `RENDER_DEPLOY_HOOK`; иначе релизный артефакт публикуется без внешнего деплоя. Для Render в репозитории есть `render.yaml`: `preDeployCommand: alembic upgrade head` применяет схему при деплое, `SECRET_KEY` генерируется Render, `ADMIN_PASSWORD` задаётся вручную. Секреты в репозитории не хранятся.
- **Защищённое хранилище:** GitHub Secrets (`RENDER_DEPLOY_HOOK`); параметры подключения к продакшен-БД и пароль администратора задаются в Render Dashboard.

## Переменные окружения

См. `.env.example`: `ENVIRONMENT`, `DATABASE_URL`, `SECRET_KEY` (обязателен, ≥16 символов), `COOKIE_SECURE`, `SESSION_MAX_AGE_SECONDS`, `PASS_THRESHOLD`, `FIRST_FINAL_SECONDS` (900), `HASH_ITERATIONS`, `ANSWER_LOG_PATH`, `ADMIN_LOGIN`, `ADMIN_PASSWORD`, `PAGES_DEFAULT_SIZE`, `PAGES_MAX_SIZE`, а также параметры занятия 12: `REDIS_URL`, `CACHE_BACKEND` (`auto|redis|memory`), `CACHE_TTL_SECONDS`, `CACHE_KEY_PREFIX`, `FORCE_REDIS`, `OUTBOX_MAX_ATTEMPTS`, `OUTBOX_RETRY_BASE_SECONDS`, `OUTBOX_RETRY_MAX_SECONDS`, `OUTBOX_LEASE_SECONDS`, `OUTBOX_BATCH_SIZE`, `NOTIFICATIONS_LOG_PATH`, `SLO_WINDOW_DAYS`, `SLO_AVAILABILITY_TARGET`, `SLO_LATENCY_MS`, `SLO_LATENCY_TARGET`, `SLO_OUTBOX_MAX_AGE_SECONDS`, `SLO_DELIVERY_SUCCESS_TARGET`, `SLO_DELIVERY_WITHIN_SECONDS`, `SLI_RETENTION_DAYS`. В репозитории нет `.env`, локальных БД и логов — они в `.gitignore`.

## Структура

```
app/
  main.py, config.py, database.py, models.py, schemas.py, security.py, dependencies.py, seed.py, worker.py
  routers/   auth, chapters, study, final, analytics, admin, observability, pages
  services/  content, testing, final, analytics, colors, audit, cache, outbox, metrics, observability
  templates/ Jinja2-страницы (включая observability.html)
  static/    CSS и vanilla-JS (чтение, тесты, аналитика, админка, дашборд наблюдаемости)
alembic/     env.py и 5 версий миграций
tests/       pytest-тесты
.github/workflows/pipeline.yml
Dockerfile, docker-compose.yml (db, redis, app, worker), render.yaml, requirements.txt, pyproject.toml, README.md, .env.example
```

## Публикация репозитория

```bash
git init -b main
git add .
git commit -m "feat: adaptive reading and testing web app"
git remote add origin https://github.com/<owner>/adaptive-reader.git
git push -u origin main
```

После push проверьте, что репозиторий публичный, а workflow зелёный; при необходимости добавьте секрет `RENDER_DEPLOY_HOOK` в Settings → Secrets and variables → Actions.
