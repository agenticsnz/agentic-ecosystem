#!/usr/bin/env python3
"""A tripwire for service pull requests, not a sandbox.

A merged service's handler.py runs as Python on every laptop that pulls main. Services should be
plain logic on dicts. This flags anything that reaches further (imports, files, eval, dunder tricks)
so a maintainer reads it before merging. Passing this check is not a security review.

Run from the repo root:  python3 .github/scripts/review_services.py
"""

import ast
import os
import sys

SERVICES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "hackday", "services")
OK_IMPORTS = {"json", "datetime", "re", "math", "random", "string", "decimal", "uuid", "hashlib",
              "collections", "itertools", "functools", "dataclasses", "typing", "enum", "time"}
OK_FILES = {"contract.json", "handler.py", "README.md", "__pycache__"}
BAD_NAMES = {"open", "eval", "exec", "compile", "__import__", "globals", "locals", "vars", "getattr",
             "setattr", "delattr", "breakpoint", "input", "memoryview"}


def review(folder):
    found = []
    for f in sorted(os.listdir(folder)):
        if f not in OK_FILES:
            found.append(f"extra file '{f}': a service is contract.json and handler.py")
    path = os.path.join(folder, "handler.py")
    if not os.path.exists(path):
        return found + ["no handler.py"]
    try:
        tree = ast.parse(open(path, encoding="utf-8").read(), path)
    except SyntaxError as e:
        return found + [f"handler.py doesn't parse: {e}"]
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mods = [node.module or "."]
        else:
            mods = []
        for m in mods:
            if m.split(".")[0] not in OK_IMPORTS:
                found.append(f"line {line}: imports '{m}'")
        if isinstance(node, ast.Name) and node.id in BAD_NAMES:
            found.append(f"line {line}: uses '{node.id}'")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            found.append(f"line {line}: reaches for '{node.attr}'")
    return found


def main():
    flagged = 0
    for name in sorted(os.listdir(SERVICES)):
        folder = os.path.join(SERVICES, name)
        if not os.path.isdir(folder) or name.startswith("."):
            continue
        found = review(folder)
        if found:
            flagged += 1
            print(f"services/{name}: needs a maintainer to read it before merging")
            for f in found:
                print(f"  - {f}")
        else:
            print(f"services/{name}: plain logic only")
    if flagged:
        print("\nThis is a tripwire, not a sandbox. If the code is fine, a maintainer can merge anyway and say why.")
    sys.exit(1 if flagged else 0)


if __name__ == "__main__":
    main()
