"""Exercise the Windows collector logic against a running Gaze API."""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windows_agent.agent import Collector
from windows_agent.api import GazeApi
from windows_agent.platform_win import Foreground
from windows_agent.store import QueueStore


class Probe:
    active = Foreground("gaze-smoke.exe", "Gaze smoke")

    def foreground(self):
        return self.active

    def locked(self):
        return False


class Clock:
    wall = 1_767_225_600.0
    mono = 100.0

    def now(self):
        return self.wall

    def monotonic(self):
        return self.mono

    def advance(self, seconds):
        self.wall += seconds
        self.mono += seconds


with tempfile.TemporaryDirectory() as folder:
    store = QueueStore(Path(folder) / "queue.sqlite3")
    api = GazeApi(os.environ.get("GAZE_API_URL", "http://127.0.0.1:8000/api/v1"))
    api.login(os.environ["INITIAL_PASSWORD"], store.collector_id)
    probe, clock = Probe(), Clock()
    agent = Collector(store, api, probe, clock)
    agent.set_allowed(True)
    agent.tick()
    clock.advance(10)
    probe.active = Foreground("gaze-smoke-next.exe", "Gaze smoke next")
    agent.tick()
    assert store.pending() == []
    assert agent.logout()
    assert api.token is None
    store.close()
print("Windows collector smoke test passed")
