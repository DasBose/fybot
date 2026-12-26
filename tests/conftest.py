"""Shared pytest fixtures for fybot tests."""

import sys
from pathlib import Path

# Ensure project root is importable when pytest collects tests.
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import threading
import time

import pytest

from fybot_service import Runner, serve


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("FYBOT_RUNTIME_DIR", str(tmp_path))
    runner = Runner(tmp_path / "programs", tmp_path / "logs")
    stop = threading.Event()
    thread = threading.Thread(target=serve, args=(runner, stop))
    thread.start()
    try:
        for _ in range(100):
            if (tmp_path / "control.sock").exists():
                break
            time.sleep(0.01)
        yield runner
    finally:
        stop.set()
        thread.join(8)
        assert not thread.is_alive()
