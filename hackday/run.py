#!/usr/bin/env python3
"""Start the issuer and both venue services in one terminal. Ctrl-C stops them all.

  python3 run.py                     status cache 30 s (the default)
  python3 run.py --status-cache 0    services check revocation on every request
  python3 run.py --fresh             wipe the logs first
"""

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status-cache", type=int, default=30)
    ap.add_argument("--principal", default="Marc")
    ap.add_argument("--fresh", action="store_true", help="delete existing logs before starting")
    args = ap.parse_args()

    if args.fresh:
        for f in os.listdir(HERE):
            if f.startswith("log-") and f.endswith(".jsonl"):
                os.remove(os.path.join(HERE, f))

    py = sys.executable
    procs = [
        subprocess.Popen([py, "issuer.py", "--port", "8001", "--principal", args.principal], cwd=HERE),
        subprocess.Popen([py, "service.py", "--name", "venue", "--port", "8002",
                          "--status-cache", str(args.status_cache)], cwd=HERE),
        subprocess.Popen([py, "service.py", "--name", "venue-annex", "--port", "8003",
                          "--status-cache", str(args.status_cache)], cwd=HERE),
    ]
    time.sleep(1)
    print("\nRunning. Issuer (you): http://localhost:8001   venue log: http://localhost:8002/log"
          "   annex log: http://localhost:8003/log\nIn another terminal: python3 agent.py   then later: python3 flags.py\n")
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
