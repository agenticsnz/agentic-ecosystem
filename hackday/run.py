#!/usr/bin/env python3
"""Start the person's issuer and the gateway (with every service in services/) in one terminal.
Ctrl-C stops both.

  python3 run.py                       check revocation on every request (the default)
  python3 run.py --status-cache 30     trust a fetched revocation list for 30 s
  python3 run.py --fresh               wipe the gateway log first
"""

import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status-cache", type=int, default=0)
    ap.add_argument("--person", default="Alex Morgan")
    ap.add_argument("--fresh", action="store_true")
    args = ap.parse_args()

    py = sys.executable
    gw = [py, "gateway.py", "--port", "8002", "--status-cache", str(args.status_cache)] + (["--reset-log"] if args.fresh else [])
    procs = [subprocess.Popen([py, "issuer.py", "--port", "8001", "--person", args.person], cwd=HERE),
             subprocess.Popen(gw, cwd=HERE)]
    time.sleep(1.2)
    print("\nRunning.\n  The person:  http://localhost:8001\n  The gateway: http://localhost:8002"
          "   (every verdict: http://localhost:8002/log)\n"
          "In another terminal:  python3 agents/movehouse.py --auto\n")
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
