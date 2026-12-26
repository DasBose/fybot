"""Headless owner of a single fybot run. Requests are serialized by UnixStreamServer."""
import fcntl
import json
import os
import signal
import socketserver
import threading
import time
import uuid
from datetime import datetime

from loguru import logger

from cli_launcher import PROGRAMS_DIR, ROOT, apply_parameters, discover_programs
from lib.runner_client import MAX_REQUEST, hardware_lock, runtime_dir


class Runner:
    def __init__(self, programs_dir=PROGRAMS_DIR, logs=ROOT / "logs"):
        self.programs_dir = programs_dir
        self.logs = logs
        self.thread = None
        self.info = {"state": "idle", "id": None}
        self.failure = None

    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def status(self):
        if self.active():
            return dict(self.info, elapsed=int(time.monotonic() - self.started))
        if self.thread is not None:
            self.info.update(state="failed" if self.failure else "finished",
                             failure=self.failure)
        return self.info.copy()

    def start(self, program, parameters):
        if self.active():
            raise ValueError("A program is already running")
        # Reload for each run because parameter objects are class attributes.
        cls = discover_programs(self.programs_dir).get(program)
        if cls is None:
            raise ValueError(f"Unknown program: {program}")
        instance = cls()
        apply_parameters(instance, parameters)
        run_id = uuid.uuid4().hex
        self.logs.mkdir(exist_ok=True, parents=True)
        path = self.logs / f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{program}_{run_id[:8]}.log"
        lock = hardware_lock()
        try:
            path.touch(exist_ok=False)
            self.info = dict(id=run_id, state="running", program=program, log=str(path),
                             parameters={k: p.get_value() for k, p in instance.PARAMETERS.items()})
            self.program = instance
            self.failure = None
            self.started = time.monotonic()
            self.thread = threading.Thread(target=self.execute, args=(lock, path))
            self.thread.start()
        except Exception:
            lock.close()
            raise
        return self.status()

    def execute(self, lock, path):
        with lock:
            sink = None
            try:
                sink = logger.add(path, encoding="utf-8")
                logger.info("Starting {} with {}", self.info["program"], self.info["parameters"])
                # Fresh instance. start() would clear a stop received during startup.
                self.program.run()
                logger.info("Program finished")
            except BaseException as exc:
                self.failure = f"{type(exc).__name__}: {exc}"
                logger.exception("Program failed")
            finally:
                if sink is not None:
                    logger.remove(sink)

    def stop(self, id=None):
        if id and id != self.info["id"]:
            raise ValueError("Run has changed")
        if self.active() and self.info["state"] != "stopping":
            self.program.stop()
            self.info["state"] = "stopping"
        return self.status()

    def shutdown(self):
        self.stop()
        if self.thread:
            self.thread.join()


class Control(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(2)
        runner = self.server.runner
        try:
            data = self.rfile.readline(MAX_REQUEST + 1)
            if len(data) > MAX_REQUEST or not data.endswith(b"\n"):
                raise ValueError("Invalid request")
            fields = json.loads(data)
            action = fields.pop("action")
            commands = {"start": runner.start, "stop": runner.stop, "status": runner.status}
            reply = commands[action](**fields)
        except Exception as exc:
            reply = {"error": str(exc)}
        try:
            self.wfile.write(json.dumps(reply).encode() + b"\n")
        except OSError:
            pass  # A departing client never cancels a run.


def serve(runner, stopping):
    path = runtime_dir() / "control.sock"
    path.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(path), Control) as server:
        server.runner = runner
        server.timeout = 0.25
        try:
            while not stopping.is_set():
                server.handle_request()
        finally:
            path.unlink(missing_ok=True)
            runner.shutdown()


if __name__ == "__main__":
    os.umask(0o077)
    stopping = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.set())
    with (runtime_dir() / "service.lock").open("a") as singleton:
        fcntl.flock(singleton, fcntl.LOCK_EX | fcntl.LOCK_NB)
        serve(Runner(), stopping)
