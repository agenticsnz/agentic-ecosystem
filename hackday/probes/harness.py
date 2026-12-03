"""A throwaway world for probes: a fresh issuer and gateway on spare ports, with every service in services/.

    with World() as w:
        a = w.agent("a")
        a.issue([{"service": "library", "actions": ["view_member"]}])
        assert a.call("library", "view_member")["verdict"] == "allow"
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
    def __init__(self, status_cache=0, services=None):
        self.dir = tempfile.mkdtemp(prefix="world-")
        pi, pg = _port(), _port()
        self.issuer, self.gateway = f"http://localhost:{pi}", f"http://localhost:{pg}"
        py, quiet = sys.executable, {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "cwd": ROOT}
        self.procs = [
            subprocess.Popen([py, "issuer.py", "--port", str(pi), "--gateway", self.gateway], **quiet),
            subprocess.Popen([py, "gateway.py", "--port", str(pg), "--issuer", self.issuer,
                              "--status-cache", str(status_cache), "--log-dir", self.dir,
                              "--services", services or os.path.join(ROOT, "services")], **quiet),
        ]
        for _ in range(60):
            try:
                if http("GET", self.issuer + "/keys")[0] == 200 and http("GET", self.gateway + "/services")[0] == 200:
                    return
            except Exception:
                pass
            time.sleep(0.1)
        self.close()
        raise RuntimeError("world didn't start")

    def agent(self, name, verbose=False):
        return Agent(name, self.issuer, self.gateway, verbose=verbose)

    def log(self):
        path = os.path.join(self.dir, "log-gateway.jsonl")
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
