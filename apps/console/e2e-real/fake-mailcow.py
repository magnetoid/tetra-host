"""A stand-in for Mailcow's API, enough for the calls `app/services/mailcow.py` makes.

It keeps everything in memory, answers on the port it is given, and checks the API key
from TETRA_FAKE_MAILCOW_KEY. Started by playwright.real.config.ts.
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ.get("TETRA_FAKE_MAILCOW_KEY", "")
OK = [{"type": "success", "msg": ["done"]}]

domains: dict[str, dict] = {}
mailboxes: dict[str, dict] = {}
aliases: dict[int, dict] = {}
dkim: dict[str, str] = {}
next_id = [0]


def error(message: str) -> list[dict]:
    return [{"type": "danger", "msg": [message]}]


def get(path: str):
    parts = path.strip("/").split("/")[3:]  # after api/v1/get
    what = parts[0] if parts else ""
    if what == "domain":
        return [
            {
                "domain_name": name, "active": "1", "maxquota": d["quota"],
                "max_num_mboxes_for_domain": d["mailboxes"], "max_num_aliases_for_domain": d["aliases"],
            }
            for name, d in domains.items()
        ]
    if what == "mailbox":
        return list(mailboxes.values())
    if what == "alias":
        return list(aliases.values())
    if what == "dkim":
        domain = parts[1] if len(parts) > 1 else ""
        return {"dkim_selector": "dkim", "dkim_txt": dkim[domain]} if domain in dkim else {}
    if what in ("quarantine", "relayhost", "app-passwd"):
        return []
    return None


def write(action: str, body):
    if action == "add/domain":
        name = body["domain"]
        if name in domains:
            return error("domain_exists")
        domains[name] = {"quota": int(body["quota"]) * 1024 * 1024, "mailboxes": body["mailboxes"], "aliases": body["aliases"]}
        return OK
    if action == "delete/domain":
        for name in body:
            domains.pop(name, None)
            for username in [u for u in mailboxes if u.endswith("@" + name)]:
                mailboxes.pop(username)
        return OK
    if action == "add/dkim":
        dkim[body["domains"]] = f"v=DKIM1;k=rsa;p=FAKE-{body['domains']}"
        return OK
    if action == "add/mailbox":
        username = f"{body['local_part']}@{body['domain']}"
        if body["domain"] not in domains:
            return error("domain_not_found")
        if username in mailboxes:
            return error("object_exists")
        mailboxes[username] = {
            "username": username, "name": body.get("name", ""), "domain": body["domain"],
            "quota": int(body["quota"]) * 1024 * 1024, "quota_used": 0, "messages": 0, "active": "1",
        }
        return OK
    if action == "edit/mailbox":
        for username in body["items"]:
            box = mailboxes.get(username)
            if box is None:
                return error("access_denied")
            attr = body["attr"]
            if "quota" in attr:
                box["quota"] = int(attr["quota"]) * 1024 * 1024
            if "name" in attr:
                box["name"] = attr["name"]
            if "active" in attr:
                box["active"] = attr["active"]
        return OK
    if action == "delete/mailbox":
        for username in body:
            mailboxes.pop(username, None)
        return OK
    if action == "add/alias":
        next_id[0] += 1
        address = body["address"]
        aliases[next_id[0]] = {"id": next_id[0], "address": address, "goto": body["goto"], "domain": address.split("@")[-1], "active": "1"}
        return OK
    if action == "delete/alias":
        for alias_id in body:
            aliases.pop(int(alias_id), None)
        return OK
    if action == "edit/domain":
        return OK
    return None


class Handler(BaseHTTPRequestHandler):
    def answer(self, status: int, body) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self) -> bool:
        if self.headers.get("X-API-Key") == KEY:
            return True
        self.answer(401, {"type": "error", "msg": "authentication failed"})
        return False

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            return self.answer(200, {"ok": True})
        if not self.allowed():
            return
        body = get(self.path) if self.path.startswith("/api/v1/get/") else None
        self.answer(404 if body is None else 200, {"type": "error", "msg": "not found"} if body is None else body)

    def do_POST(self) -> None:  # noqa: N802
        if not self.allowed():
            return
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"null")
        body = write(self.path.removeprefix("/api/v1/"), payload) if self.path.startswith("/api/v1/") else None
        self.answer(404 if body is None else 200, {"type": "error", "msg": "not found"} if body is None else body)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass  # Mailbox addresses stay out of the test output.


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
