# [ER] Хранилище авторизации

```mermaid
erDiagram
    direction LR
    OWNER_ACCOUNT ||--o{ AUTH_SESSIONS : "имеет"

    OWNER_ACCOUNT {
        INTEGER owner_id PK
        TEXT password_hash
        TEXT created_at
        TEXT password_changed_at
    }

    AUTH_SESSIONS {
        TEXT session_id PK
        INTEGER owner_id FK
        TEXT token_hash UK
        TEXT client_type
        TEXT device_id
        TEXT created_at
        TEXT last_used_at
        TEXT expires_at
        TEXT revoked_at
    }
```

### Учётная запись

В `OWNER_ACCOUNT` одна запись с `owner_id = 1`. Пароль хранится только как хеш.

### Токен и клиент

Для каждого клиента создаётся сессия. `client_type`: `web`, `android`, `browser_extension` или `windows_agent`. В БД хранится только хеш случайного токена. Веб-клиент передаёт его в cookie, остальные — как Bearer-токен.

### Срок и отзыв сессии

Сессия активна, если `revoked_at IS NULL` и `expires_at` ещё не наступил. После успешного защищённого запроса обновляются `last_used_at` и `expires_at` (`текущее время + 90 дней`). Выход отзывает текущую сессию, смена пароля — все сессии.

Времена хранятся в UTC. `device_id` и `revoked_at` могут быть `NULL`.
