# Payments Service

Асинхронный микросервис обработки платежей: FastAPI + SQLAlchemy 2.0 (async) +
PostgreSQL + RabbitMQ (FastStream) + Alembic, с транзакционным **Outbox
pattern**, идемпотентностью, exponential-backoff retry и **Dead Letter Queue**.

---

## Архитектура

```
           ┌──────────┐    POST /payments     ┌──────────────┐
           │  Client  │ ────────────────────► │   FastAPI    │
           └──────────┘    (Idempotency-Key)  │   (api)      │
                                              └──────┬───────┘
                                                     │  1 TX
                                                     ▼
                                       ┌──────────────────────────┐
                                       │  Postgres                │
                                       │   - payments             │
                                       │   - outbox_events        │◄──┐
                                       └──────────┬───────────────┘   │
                                                  │                   │
                              poll + SKIP LOCKED  │                   │
                                                  ▼                   │
                                          ┌──────────────┐            │
                                          │ Outbox relay │            │ status
                                          │   (in API)   │            │ update
                                          └──────┬───────┘            │
                                                 │ publish            │
                                                 ▼                    │
                          payments (exchange) ──► payments.new ──► Consumer
                                                                     │
                                                 (reject / DLX)      │
                                                     ▼               ▼
                                             payments.dlx ──► payments.dlq
                                                                     │
                                                             Webhook (retry x3)
                                                                     ▼
                                                             client endpoint
```

### Ключевые компоненты

| Модуль                       | Назначение                                                              |
| ---------------------------- | ----------------------------------------------------------------------- |
| `app/api/v1/payments.py`     | REST-эндпоинты `POST /payments`, `GET /payments/{id}`.                  |
| `app/services/payment_service.py` | Создание платежа и outbox-события в одной транзакции.              |
| `app/services/outbox_relay.py` | Фоновая задача API: публикует pending события из outbox в RabbitMQ.   |
| `app/broker/consumer.py`     | Consumer: gateway-эмуляция → update DB → webhook (retry).               |
| `app/broker/broker.py`       | Топология: exchanges, очереди, DLX.                                     |
| `app/services/webhook.py`    | HTTP-клиент с tenacity exponential backoff.                             |
| `app/services/gateway.py`    | Эмуляция внешнего платёжного шлюза (2–5 с, 90% success).                |
| `alembic/`                   | Миграции (async env).                                                   |

### Гарантии доставки

* **Outbox**. При `POST /payments` в одной транзакции создаются записи в
  `payments` и `outbox_events`. Даже если брокер недоступен, событие
  сохранено в БД и будет опубликовано позже.
* **Relay**. Периодически выбирает pending-события с
  `SELECT ... FOR UPDATE SKIP LOCKED` и публикует их. После успешной
  публикации помечает `published`.
* **Idempotency**. `Idempotency-Key` — уникальный индекс в БД; повторный
  запрос с тем же ключом возвращает существующий платёж, нового события не
  создаётся.
* **Retry + DLQ**. Consumer считает попытки в заголовке `x-attempt`.
  После `CONSUMER_MAX_ATTEMPTS` (по умолчанию 3) сообщение уходит в
  `payments.dlq` через DLX.
* **Webhook retry**. Tenacity: 3 попытки, экспоненциальная задержка,
  retry только на 5xx / 408 / 429 / network-errors.

---

## Быстрый старт

```bash
cp .env.example .env
docker compose up --build
```

Сервисы:

| Сервис    | URL                                      |
| --------- | ---------------------------------------- |
| API       | http://localhost:8000                    |
| Swagger   | http://localhost:8000/docs               |
| RabbitMQ  | http://localhost:15672 (guest / guest)   |
| Postgres  | localhost:5432 (payments / payments)     |

Миграции применяются автоматически отдельным сервисом `migrator`.

---

## Примеры запросов

### Создание платежа

```bash
curl -i -X POST http://localhost:8000/api/v1/payments \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: super-secret-api-key' \
  -H 'Idempotency-Key: 5f2e8e2a-3d3c-4d3f-a3a2-f0a58f0a58f0' \
  -d '{
    "amount": "1499.90",
    "currency": "RUB",
    "description": "Order #42",
    "metadata": {"order_id": "42", "user_id": "u-1"},
    "webhook_url": "https://example.com/webhooks/payment"
  }'
```

Ответ `202 Accepted`:

```json
{
  "payment_id": "7f9c24b3-....",
  "status": "pending",
  "created_at": "2026-04-16T12:34:56+00:00"
}
```

### Идемпотентный повтор

Повторный запрос с тем же `Idempotency-Key` вернёт тот же `payment_id` и не создаст новое событие.

### Получение платежа

```bash
curl -s http://localhost:8000/api/v1/payments/7f9c24b3-.... \
  -H 'X-API-Key: super-secret-api-key' | jq
```

### Неверный API-ключ

```bash
curl -i http://localhost:8000/api/v1/payments/7f9c24b3-....
# HTTP/1.1 401 Unauthorized
```

### Тест DLQ (принудительный fail webhook)

Укажите заведомо недоступный `webhook_url` (например, `http://localhost:65535/`)
— consumer трижды попробует доставить, затем сообщение уйдёт в `payments.dlq`.
Содержимое DLQ можно посмотреть в RabbitMQ Management UI.

---

## Разработка локально (без Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'

# Запустить только БД и брокер
docker compose up -d postgres rabbitmq

# Применить миграции
export $(grep -v '^#' .env | xargs) # или source .env
alembic upgrade head

# API
uvicorn app.main:app --reload

# В другом терминале — consumer
python -m app.worker
```

### Создать новую миграцию

```bash
alembic revision --autogenerate -m "описание"
```

---

## Конфигурация (переменные окружения)

См. `.env.example`. Наиболее важные:

| Переменная                  | По умолчанию | Описание                                     |
| --------------------------- | ------------ | -------------------------------------------- |
| `API_KEY`                   | —            | Статический ключ для `X-API-Key`.            |
| `PAYMENT_SUCCESS_RATE`      | `0.9`        | Вероятность успеха gateway-эмуляции.         |
| `CONSUMER_MAX_ATTEMPTS`     | `3`          | Попыток обработки перед отправкой в DLQ.     |
| `WEBHOOK_MAX_ATTEMPTS`      | `3`          | Попыток доставки webhook.                    |
| `WEBHOOK_BACKOFF_BASE_SEC`  | `1.0`        | База экспоненциального backoff.              |
| `OUTBOX_POLL_INTERVAL_SEC`  | `1.0`        | Интервал опроса outbox relay.                |

---

## Структура проекта

```
app/
├── api/            # HTTP слой (FastAPI)
│   ├── deps.py
│   ├── errors.py
│   ├── security.py
│   └── v1/
├── broker/         # RabbitMQ (FastStream): топология + consumer
├── db/             # SQLAlchemy base и session
├── models/         # ORM-модели (Payment, OutboxEvent)
├── repositories/   # Чистые репозитории
├── schemas/        # Pydantic v2 DTO
├── services/       # Бизнес-логика: payment_service, outbox_relay, webhook, gateway
├── config.py
├── logging.py
├── main.py         # FastAPI entrypoint
└── worker.py       # Consumer entrypoint
alembic/            # Миграции
docker-compose.yml
Dockerfile
```
