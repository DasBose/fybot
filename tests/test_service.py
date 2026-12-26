"""Integration checks with a simulated, blocking program and real CLI clients."""
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from lib.runner_client import hardware_lock, request

CLI = [sys.executable, str(Path(__file__).resolve().parents[1] / "cli_launcher.py")]


@pytest.fixture
def config(tmp_path, service):
    programs = tmp_path / "programs"
    programs.mkdir()
    (programs / "demo.py").write_text("""
from program_elements.program import Program

class Demo(Program):
    def run(self):
        self.main_stop_event.wait(15)

class Error(Program):
    def run(self):
        raise RuntimeError("demo failure")
""")
    path = tmp_path / "demo.yml"
    path.write_text("program: Demo\n")
    return path


def test_hangup_and_reattach(config, service):
    for args in (["--config", str(config)], ["--attach"]):
        with subprocess.Popen(CLI + args, stdout=subprocess.PIPE, text=True) as client:
            assert "Demo running" in client.stdout.readline()
            client.send_signal(signal.SIGHUP)
            assert client.wait(3) == -signal.SIGHUP
        assert service.active()
    assert "Demo running" in subprocess.check_output(CLI + ["--status"], text=True)
    subprocess.run(CLI + ["--stop"], check=True)
    service.thread.join(2)
    assert request("status")["state"] == "finished"


def test_exclusive_and_scoped_stop(config, service):
    with hardware_lock(), pytest.raises(ValueError, match="busy"):
        request("start", program="Demo", parameters={})
    subprocess.run(CLI + ["--config", str(config), "--detach"], check=True)
    with pytest.raises(ValueError, match="already running"):
        request("start", program="Demo", parameters={})
    with pytest.raises(ValueError, match="busy"):
        hardware_lock()
    with pytest.raises(ValueError, match="changed"):
        request("stop", id="stale")
    assert service.active()


def test_failure_releases_hardware(config, service):
    request("start", program="Error", parameters={})
    service.thread.join(2)
    assert "demo failure" in request("status")["failure"]
    assert request("start", program="Demo", parameters={})["state"] == "running"
