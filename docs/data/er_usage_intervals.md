# [ER] Хранилище интервалов пользования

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

### Допустимые сочетания

| `source` | `target_type` | `measurement_basis` |
| --- | --- | --- |
| `android` | `application` | `android_app_foreground` |
| `browser_extension` | `website` | `active_tab_in_focused_window` |
| `windows_agent` | `application` | `windows_foreground_process` |

### Идентификаторы

- `interval_id` — логический UUID; при повторной отправке сохраняется тот же ID.
- `device_id` — постоянный ID устройства. Расширение браузера и Windows-агент на одном ПК используют общий ID.

### Объект и время

- `target_id` — Android package name, Windows app ID или hostname сайта в нижнем регистре. Для сайта URL-путь не включается, поддомены сохраняются.
- `started_at` и `ended_at` — время начала и конца в UTC; `started_at < ended_at`.
- `received_at` — время получения записи сервером в UTC.
- Интервалы с разных устройств независимы и могут пересекаться.

### Причины завершения

- `target_changed` · `target_closed` · `browser_closed` · `focus_lost`
- `idle_timeout` · `screen_off` · `device_locked` · `system_sleep`
- `session_ended` · `collector_stopped` · `permission_revoked`
- `collector_recovered` · `unknown`
