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

## Поля

- `password_hash` — хеш пароля учётной записи.
- `token_hash` — хеш токена сессии.
- `device_id` — постоянный UUID экземпляра сборщика, переданный при входе. У каждого экземпляра собственный ID, сохраняемый между сессиями, в том числе у Windows-агента и расширения браузера на одном ПК.

## Ограничения

- В `OWNER_ACCOUNT` одна запись с `owner_id = 1`.
- `client_type`: `web`, `android`, `browser_extension` или `windows_agent`.
- Времена хранятся в UTC.
- `device_id` обязателен для сессии сборщика; для веб-клиента может быть `NULL`.
- `revoked_at` может быть `NULL`.
