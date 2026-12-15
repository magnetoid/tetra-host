"""Stands in for `docker` in the browser tests: keeps images and stacks as files, runs nothing.

An app "listens" where the backend under test does, so its health check is answered. One whose
repository holds a file named `broken` stops right after it starts.
"""

import json
import os
import re
import sys
from pathlib import Path

HOME = Path(os.environ["TETRA_FAKE_DOCKER"])
HOME.mkdir(parents=True, exist_ok=True)


def stored(kind: str, name: str) -> Path:
    return HOME / f"{kind}-{re.sub(r'[^A-Za-z0-9_.-]', '-', name)}.json"


def main(args: list[str]) -> int:
    if args[0] == "build":
        source = Path(args[-1])
        print("Step 1/1 : FROM scratch")
        if (source / "unbuildable").exists():
            print("npm ERR! Cannot find module 'csv-parse'")
            return 1
        stored("image", args[args.index("-t") + 1]).write_text(
            json.dumps({"broken": (source / "broken").exists(), "says": (source / "hello.txt").read_text().strip()})
        )
        return 0
    if args[:2] == ["image", "inspect"]:
        return 0 if stored("image", args[-1]).exists() else 1
    if args[0] == "inspect" and "--format" in args:
        print(json.dumps({"8099/tcp": {}}))
        return 0
    if args[0] == "inspect":
        stack = json.loads(stored("stack", args[1]).read_text())
        status = "exited" if stack["broken"] else "running"
        print(json.dumps([{"State": {"Status": status}, "NetworkSettings": {"Networks": {"n": {"IPAddress": "127.0.0.1"}}}}]))
        return 0
    if args[:2] == ["compose", "ls"]:
        stacks = [json.loads(p.read_text()) for p in HOME.glob("stack-*.json")]
        print(json.dumps([{"Name": s["name"], "Status": "running(1)"} for s in stacks]))
        return 0
    if args[:2] == ["compose", "-p"]:
        name, path = args[2], stored("stack", args[2])
        if "up" in args:
            image = re.search(r"^\s*image:\s*(\S+)", sys.stdin.read(), re.M)[1].strip("'\"")
            path.write_text(json.dumps({"name": name, **json.loads(stored("image", image).read_text())}))
        elif "down" in args:
            path.unlink(missing_ok=True)
        elif "ps" in args and path.exists():
            print(json.dumps([{"ID": name}]))
        elif "logs" in args and path.exists():
            stack = json.loads(path.read_text())
            print(f"app-1  | {stack['says']}")
            if stack["broken"]:
                print("app-1  | Error: no such table")
        return 0
    return 0  # networks, and cleaning up


sys.exit(main(sys.argv[1:]))
