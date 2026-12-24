"""Stands in for `docker` in the browser tests: keeps images and stacks as files, runs nothing.

An app "listens" where the backend under test does, so its health check is answered. One whose
repository holds a file named `broken` stops right after it starts, and one with `keeps-files` has
a volume. restic, which keeps the backups, says that all went well.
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
            json.dumps({"broken": (source / "broken").exists(), "keeps": (source / "keeps-files").exists(), "says": (source / "hello.txt").read_text().strip()})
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
        volume = {"Type": "volume", "Name": f"{args[1]}_uploads", "Destination": "/app/uploads", "RW": True}
        print(json.dumps([{
            "State": {"Status": status, "Running": status == "running"},
            "Config": {"Image": args[1], "Env": [], "Labels": {"com.docker.compose.service": "app"}},
            "Mounts": [volume] if stack.get("keeps") else [],
            "NetworkSettings": {"Networks": {"n": {"IPAddress": "127.0.0.1"}}},
        }]))
        return 0
    if args[0] == "run" and any(part.startswith("restic/") for part in args):
        if "backup" in args:
            print(json.dumps({"message_type": "summary", "snapshot_id": "made-in-a-test", "total_files_processed": 1,
                              "total_bytes_processed": 2048, "data_added": 1024}))
        elif "du" in args:
            print("2 /source")
        elif "ls" in args:
            print("photo.jpg")
        return 0
    if args[:2] == ["logs", "--timestamps"]:
        # The router's log. A test writes it.
        log = HOME / "router.log"
        print(log.read_text() if log.exists() else "")
        return 0
    if args[:2] == ["volume", "ls"]:
        for path in HOME.glob("volume-*.json"):
            print("\t".join(json.loads(path.read_text())))
        return 0
    if args[:2] == ["volume", "rm"]:
        stored("volume", args[2]).unlink(missing_ok=True)
        return 0
    if args[:2] == ["compose", "ls"]:
        stacks = [json.loads(p.read_text()) for p in HOME.glob("stack-*.json")]
        print(json.dumps([{"Name": s["name"], "Status": "running(1)"} for s in stacks]))
        return 0
    if args[:2] == ["compose", "-p"]:
        name, path = args[2], stored("stack", args[2])
        if "up" in args:
            compose = sys.stdin.read()
            image = re.search(r"^\s*image:\s*(\S+)", compose, re.M)[1].strip("'\"")
            built = stored("image", image)
            # One pulled from a registry, such as a database's, was never built here.
            made = json.loads(built.read_text()) if built.exists() else {"broken": False, "says": f"{image} is running"}
            path.write_text(json.dumps({"name": name, **made}))
            if re.search(r"^volumes:", compose, re.M):
                stored("volume", f"{name}_data").write_text(json.dumps([f"{name}_data", name]))
        elif "exec" in args:
            # A database dump: its output is the backup. A restore reads what it is given.
            if "dump" in args[-1]:
                print("-- a dump made in the browser tests")
            else:
                sys.stdin.read()
        elif "down" in args:
            path.unlink(missing_ok=True)
            if "--volumes" in args:
                stored("volume", f"{name}_data").unlink(missing_ok=True)
        elif "ps" in args and path.exists():
            print(json.dumps([{"ID": name}]))
        elif "logs" in args and path.exists():
            stack = json.loads(path.read_text())
            at = "2026-12-23T10:00:00.000000000Z " if "--timestamps" in args else ""
            print(f"app-1  | {at}{stack['says']}")
            if stack["broken"]:
                print(f"app-1  | {at}Error: no such table")
        return 0
    return 0  # networks, and cleaning up


sys.exit(main(sys.argv[1:]))
