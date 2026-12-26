"""Local protocol shared by the launchers and fybot.service."""
import fcntl
import json
import os
import socket
from pathlib import Path

MAX_REQUEST = 65536


def runtime_dir():
    return Path(os.environ.get("FYBOT_RUNTIME_DIR", "/run/fybot"))


def hardware_lock():
    """Hold the returned file open for the entire run, including cleanup."""
    handle = (runtime_dir() / "hardware.lock").open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise ValueError("Hardware is busy with a program or IO test") from None
    return handle


def request(action, **fields):
    data = json.dumps(dict(action=action, **fields)).encode() + b"\n"
    if len(data) > MAX_REQUEST:
        raise ValueError("Configuration too large")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        try:
            client.connect(str(runtime_dir() / "control.sock"))
        except OSError as exc:
            raise ConnectionError(f"Cannot connect to fybot.service: {exc}") from exc
        client.sendall(data)
        with client.makefile("rb") as stream:
            reply = json.loads(stream.readline())
    if "error" in reply:
        raise ValueError(reply["error"])
    return reply
