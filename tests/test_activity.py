from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import activity
from app.auth import get_current_session


COLLECTOR = uuid4()


class FakeResult:
    result_rows = []


class FakeClickHouse:
    def __init__(self):
        self.inserted = []
        self.query_args = None
        self.closed = False

    def command(self, _sql):
        pass

    def insert(self, table, rows, column_names):
        self.inserted.append((table, rows, column_names))

    def query(self, sql, parameters):
        self.query_args = (sql, parameters)
        return FakeResult()

    def close(self):
        self.closed = True


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.state.settings = SimpleNamespace(
        clickhouse_url="http://localhost:8123", clickhouse_db="gaze",
        clickhouse_user="default", clickhouse_password="",
    )
    app.include_router(activity.router)
    app.dependency_overrides[get_current_session] = lambda: {"collector_id": COLLECTOR, "client_type": "android"}
    fake = FakeClickHouse()
    monkeypatch.setattr(activity, "_client", lambda _: fake)
    http = TestClient(app)
    http.headers.update({"Authorization": "Bearer test-token"})
    return http, fake


def event(**changes):
    payload = {
        "interval_id": str(uuid4()),
        "collector_id": str(COLLECTOR),
        "source": "android",
        "target_type": "application",
        "target_id": "com.example.app",
        "measurement_basis": "android_app_foreground",
        "started_at": "2026-01-01T10:00:00+03:00",
        "ended_at": "2026-01-01T10:00:10+03:00",
        "end_reason": "periodic_flush",
    }
    payload.update(changes)
    return payload


def test_batch_validates_entire_packet_before_insert(client):
    http, fake = client
    response = http.post("/activity-intervals/batch", json={"events": [event(), event(ended_at="bad")]})
    assert response.status_code == 422
    assert response.json()["event_errors"][0]["index"] == 1
    assert fake.inserted == []


def test_batch_rejects_semantic_error_and_collector_mismatch(client):
    http, fake = client
    response = http.post("/activity-intervals/batch", json={"events": [
        event(ended_at="2026-01-01T10:00:00+03:00"),
        event(collector_id=str(uuid4())),
    ]})
    assert response.status_code == 400
    assert [item["index"] for item in response.json()["event_errors"]] == [0, 1]
    assert fake.inserted == []


def test_batch_rejects_other_collector_type(client):
    http, fake = client
    response = http.post("/activity-intervals/batch", json={"events": [event(
        source="windows_agent", measurement_basis="windows_foreground_process",
    )]})
    assert response.status_code == 400
    assert response.json()["event_errors"][0]["code"] == "invalid_event"
    assert fake.inserted == []


def test_batch_persists_normalized_events_and_returns_204(client):
    http, fake = client
    response = http.post("/activity-intervals/batch", json={"events": [event()]})
    assert response.status_code == 204
    table, rows, columns = fake.inserted[0]
    assert table == "activity_intervals"
    assert columns == list(activity._FIELDS)
    assert rows[0][6].utcoffset() == datetime.now(timezone.utc).utcoffset()
    assert rows[0][6].hour == 7  # converted from the +03:00 input
    assert fake.closed


def test_list_uses_half_open_overlap_filters_and_keyset_cursor(client):
    http, fake = client
    response = http.get(
        "/activity-intervals",
        params={"from": "2026-01-01T00:00:00Z", "to": "2026-01-02T00:00:00Z", "source": "android"},
    )
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}
    sql, params = fake.query_args
    assert "started_at <" in sql and "ended_at >" in sql
    assert "GROUP BY interval_id" in sql
    assert params["source"] == "android"


def test_cursor_rejects_tampering_or_changed_filters(client):
    http, _ = client
    response = http.get("/activity-intervals", params={
        "from": "2026-01-01T00:00:00Z", "to": "2026-01-02T00:00:00Z", "cursor": "bad",
    })
    assert response.status_code == 400
