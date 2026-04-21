# Payments Service

Асинхронный микросервис обработки платежей: FastAPI + SQLAlchemy 2.0 (async) +
PostgreSQL + RabbitMQ (FastStream) + Alembic, с транзакционным **Outbox
pattern**, идемпотентностью, exponential-backoff retry и **Dead Letter Queue**.

---

## Архитектура

```
           ┌──────────┐    POST /payments     ┌──────────────┐
           │  Client  │ ────────────────────► │   FastAPI    │
           └──────────┘                       │    (api)     │
                                              └──────┬───────┘
                                                     │ 
                                                     ▼
                                       ┌──────────────────────────┐
                                       │  Postgres                │
                                       │   - payments             │
                                       │   - outbox_events        │◄──┐
                                       └──────────┬───────────────┘   │
                                                  │                   │ status
                                                  │                   │ update
                                                  ▼                   │
                                       ┌──────────────────┐           │
                                       │  Outbox Producer  │          │
                                       │    (outbox)       │          │
                                       └────────┬──────────┘          │
                                                │ publish             │
                                                ▼                     │
                                       ┌──────────────────┐           │
                                       │     RabbitMQ      │          │
                                       │  (payments.new)   │          │
                                       │                   │          │
                                       └────────┬──────────┘          │
                                                │                     │
                                                │                     │
                                                │                     │
                                                ▼                     │
                                       ┌──────────────────┐           │
                                       │     Payment       │          │
                                       │     processing    │          │
                                       │     pipeline      │          │
                                       │  (push to gateway,│          │
                                       │    DLQ on fails)  │          │
                                       │                   │──────────│
                                       └────────┬──────────┘          
                                                │
                                                │                      
                                                ▼                     
                                       ┌────────────────── ┐           
                                       │                   │          
                                       │     webhook       │          
                                       │                   │          
                                       └──────── ──────────┘  
```

---

## Быстрый старт

```bash
cp .env.example .env          # или используй готовый .env
docker compose up --build
```

---

## Примеры запросов

### Создание платежа

```bash
curl -i -X POST http://localhost:8000/api/v1/payments \
  -H 'Content-Type: application/json' \
  -H 'X-API-Key: local-dev-api-key-12345' \
  -H 'Idempotency-Key: 5f2e8e2a-3d3c-4d3f-a3a2-f0a58f0a58f0' \
  -d '{
    "amount": "1499.90",
    "currency": "RUB",
    "description": "Order #42",
    "webhook_url": "https://example.com/webhooks/payment"
  }'
```

Ответ `202 Accepted`:

```json
{
  "payment_id": "7f9c24b3-1234-5678-abcd-ef0123456789",
  "status": "pending",
  "created_at": "2026-04-20T12:34:56+00:00"
}
```

### Получение платежа

```bash
curl -s http://localhost:8000/api/v1/payments/7f9c24b3-1234-5678-abcd-ef0123456789 \
  -H 'X-API-Key: local-dev-api-key-12345'
```

Ответ:

```json
{
  "id": "7f9c24b3-1234-5678-abcd-ef0123456789",
  "idempotency_key": "5f2e8e2a-3d3c-4d3f-a3a2-f0a58f0a58f0",
  "amount": "1499.90",
  "currency": "RUB",
  "description": "Order #42",
  "status": "succeeded",
  "webhook_url": "https://example.com/webhooks/payment",
  "failure_reason": null,
  "processed_at": "2026-04-20T12:34:59+00:00",
  "created_at": "2026-04-20T12:34:56+00:00",
  "updated_at": "2026-04-20T12:34:59+00:00"
}
```


### Проверка DLQ
Настройте заведомо нерабочий шлюз через
переменную `PAYMENT_SUCCESS_RATE=0`, тогда gateway будет всегда возвращать
ошибку, платёж получит статус `failed` и уйдёт в `payments.dlq`. Содержимое
очереди видно в RabbitMQ Management UI → Queues → `payments.dlq`.

