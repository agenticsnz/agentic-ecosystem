"""A throwaway world for probes: a fresh issuer and both services on spare ports, with their own logs.

    with World(status_cache=0) as w:
        a = w.agent("a")
        a.issue(actions=["list", "hold"], limit=2)
        assert a.call("hold", room="Kauri")["verdict"] == "allow"
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from common import http  # noqa: E402
from slipkit import Agent  # noqa: E402


def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class World:
    def __init__(self, status_cache=0):
        self.dir = tempfile.mkdtemp(prefix="slipworld-")
        self.ports = {"issuer": _port(), "venue": _port(), "venue-annex": _port()}
        self.issuer = f"http://localhost:{self.ports['issuer']}"
        self.services = {n: f"http://localhost:{self.ports[n]}" for n in ("venue", "venue-annex")}
        py = sys.executable
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "cwd": ROOT}
        self.procs = [subprocess.Popen([py, "issuer.py", "--port", str(self.ports["issuer"])], **quiet)]
        for n in ("venue", "venue-annex"):
            self.procs.append(subprocess.Popen(
                [py, "service.py", "--name", n, "--port", str(self.ports[n]), "--issuer", self.issuer,
                 "--status-cache", str(status_cache), "--log-dir", self.dir], **quiet))
        self._wait()

    def _wait(self):
        for _ in range(50):
            try:
                if all(http("GET", u + p)[0] == 200 for u, p in
                       [(self.issuer, "/keys")] + [(u, "/contract") for u in self.services.values()]):
                    return
            except Exception:
                pass
            time.sleep(0.1)
        raise RuntimeError("world didn't start")

    def agent(self, name, verbose=False):
        return Agent(name, self.issuer, self.services, verbose=verbose)

    def log(self, service="venue"):
        path = os.path.join(self.dir, f"log-{service}.jsonl")
        return [json.loads(l) for l in open(path)] if os.path.exists(path) else []

    def close(self):
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            p.wait()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
