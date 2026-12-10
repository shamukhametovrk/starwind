# [ER] Хранилище активности

```mermaid
erDiagram
    direction LR

    ACTIVITY_INTERVALS {
        UUID interval_id
        UUID device_id
        String source
        String target_type
        String target_id
        String measurement_basis
        DateTime64 started_at
        DateTime64 ended_at
        String end_reason
        DateTime64 received_at
    }
```

## Поля

- `interval_id` — логический UUIDv4 события.
- `device_id` — постоянный UUID экземпляра сборщика. Каждый экземпляр создаёт собственный ID и сохраняет его между сессиями; Windows-агент и расширение браузера на одном ПК используют разные ID.
- `target_id` — Android package name, Windows app ID или hostname сайта в нижнем регистре. Для сайта URL-путь не включается, поддомены сохраняются.
- `started_at` и `ended_at` — время начала и конца интервала.
- `received_at` — время одного из приёмов события сервером.

## Ограничения

- Времена хранятся в UTC.
- `started_at < ended_at`.
- Интервалы разных экземпляров сборщиков независимы и могут пересекаться, в том числе на одном устройстве.

Допустимые сочетания источника, типа объекта и способа измерения:

| `source` | `target_type` | `measurement_basis` |
| --- | --- | --- |
| `android` | `application` | `android_app_foreground` |
| `browser_extension` | `website` | `active_tab_in_focused_window` |
| `windows_agent` | `application` | `windows_foreground_process` |

Причина завершения `end_reason` принимает одно из значений:

- `target_changed` · `target_closed` · `browser_closed` · `focus_lost`
- `idle_timeout` · `screen_off` · `device_locked` · `system_sleep`
- `session_ended` · `collector_stopped` · `permission_revoked`
- `collector_recovered` · `unknown`
