"""One paid try of Hugging Face Inference Endpoints, before the panel's plugin is built.

Run by the owner with their own token. Without --yes it only shows what it would start and
spends nothing. With --yes it starts the cheapest text model from Hugging Face's catalog on
one machine in the US, checks that only the owner's account can call it, and deletes it again,
also when something fails or you press Ctrl-C. What it learns goes into trial-result.json,
without the token and without the model's answers.

    HUGGINGFACE_TOKEN=... HUGGINGFACE_NAMESPACE=... python scripts/huggingface_trial.py [--gpu] [--yes]

Uses only httpx and the standard library: nothing from the panel.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import string
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, TextIO

import httpx

CATALOG = "https://endpoints.huggingface.co/api/v1/catalog"
ENDPOINTS = "https://api.endpoints.huggingface.cloud/v2"
TEXT_TASKS = {"text-generation"}
SCALING = {"minReplica": 0, "maxReplica": 1, "scaleToZeroTimeout": 15}
WAIT_SECONDS = 20 * 60
POLL_SECONDS = 15
STARTING = {"pending", "initializing", "updating"}
FAILED = {"failed", "updateFailed"}
WAKING = {502, 503}
WAKE_TRIES = 8
REFUSED = {401, 403}


class TrialError(Exception):
    """Something the owner should read. Never contains the token."""


def main(
    argv: list[str] | None = None,
    *,
    client: httpx.Client | None = None,
    env: Mapping[str, str] = os.environ,
    out: TextIO = sys.stdout,
    sleep: Callable[[float], None] = time.sleep,
    result_path: Path | str = "trial-result.json",
) -> int:
    parser = argparse.ArgumentParser(description="Try one Hugging Face model, then delete it.")
    parser.add_argument("--yes", action="store_true", help="start the model (costs money)")
    parser.add_argument("--gpu", action="store_true", help="choose a model on a graphics card")
    args = parser.parse_args(argv)

    token = env.get("HUGGINGFACE_TOKEN", "").strip()
    namespace = env.get("HUGGINGFACE_NAMESPACE", "").strip()
    if not token or not namespace:
        print("Set HUGGINGFACE_TOKEN and HUGGINGFACE_NAMESPACE first. Nothing was started.", file=out)
        return 2

    say = _sayer(out, token)
    http = client or httpx.Client(timeout=60.0)
    trial = Trial(http, token, namespace, say, sleep)
    try:
        choice = trial.choose(gpu=args.gpu)
    except (TrialError, httpx.HTTPError) as exc:
        say(f"Couldn't read the catalog or the prices: {exc}. Nothing was started.")
        return 1
    say(f"Cheapest {'graphics card' if args.gpu else 'text'} model in the US: {choice['repo']}")
    say(f"Machine {choice['machine']}, ${choice['price']:.2f} per hour.")
    if not args.yes:
        say("Nothing was started. Run again with --yes to start it (the trial costs under $1).")
        return 0

    found: dict[str, Any] = {"model": choice["repo"], "recipe": choice["recipe"],
                             "machine": choice["machine"], "price_per_hour": choice["price"]}
    code = 1
    try:
        trial.run(choice, found)
        code = 0
    except (TrialError, httpx.HTTPError) as exc:
        found["error"] = _scrub(str(exc), token)
        say(f"The trial stopped: {found['error']}")
    finally:
        trial.delete(found)
        Path(result_path).write_text(_scrub(json.dumps(found, indent=2), token) + "\n")
        say(f"What was found is in {result_path}.")
    return code


class Trial:
    def __init__(self, http: httpx.Client, token: str, namespace: str,
                 say: Callable[[str], None], sleep: Callable[[float], None]) -> None:
        self.http = http
        self.token = token
        self.namespace = namespace
        self.say = say
        self.sleep = sleep
        self.name: str | None = None

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _get(self, url: str) -> Any:
        response = self.http.get(url, headers=self._headers())
        if response.status_code >= 400:
            raise TrialError(f"Hugging Face answered {response.status_code} for {url}")
        return response.json()

    def choose(self, *, gpu: bool) -> dict[str, Any]:
        """The cheapest catalog recipe for a text model on a machine available in the US."""
        prices = {}
        for compute in self._get(f"{ENDPOINTS}/compute/{self.namespace}")["computes"]:
            regions = {g["geoRegionName"]: g["computeStatus"] for g in compute.get("geoRegions", [])}
            if compute.get("deprecated") or regions.get("us") not in {"available", "low_availability"}:
                continue
            prices[f"{compute['instanceType']}-{compute['instanceSize']}"] = float(compute["pricePerHour"])
        wanted = "gpu" if gpu else "cpu"
        options = [
            {"repo": item["repoId"], "recipe": recipe["publicId"],
             "machine": recipe["defaultInstance"], "price": prices[recipe["defaultInstance"]]}
            for item in self._get(f"{CATALOG}/list")["items"] if item.get("task") in TEXT_TASKS
            for recipe in item.get("recipes", [])
            if recipe.get("accelerator") == wanted and recipe.get("defaultInstance") in prices
        ]
        if not options:
            raise TrialError(f"no text model on a {wanted} machine is available in the US")
        return min(options, key=lambda option: option["price"])

    def run(self, choice: dict[str, Any], found: dict[str, Any]) -> None:
        endpoint = self._create(choice["recipe"], found)
        states = [endpoint["status"]["state"]]
        found["states_seen"] = states
        url = self._wait_until_running(states)
        found["url_form"] = _url_form(url)
        found["with_token"] = with_token = self._ask(url, choice["repo"], with_token=True)
        found["without_token"] = without = self._ask(url, choice["repo"], with_token=False)
        if with_token < 300 and without in REFUSED:
            found["access_check"] = "restricted"
            self.say(f"Only your account can call it: without a token it answered {without}.")
        elif without < 300:
            found["access_check"] = "open"
            raise TrialError("the model answered a request without a token. Anybody could call it")
        else:
            found["access_check"] = "inconclusive"
            raise TrialError(f"nothing was proven: with the token the model answered {with_token}, "
                             f"without it {without}. Both must be clear: an answer, then a refusal")

    def _create(self, recipe: str, found: dict[str, Any]) -> dict[str, Any]:
        name = "tetra-trial-" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(6))
        # Known before asking: if the answer is lost or Ctrl-C comes, it may exist all the same,
        # and delete() must still try.
        self.name = name
        refused = []
        for mode in ("private", "authenticated"):
            for with_scaling in (True, False):
                config: dict[str, Any] = {"name": name, "type": mode, "geoRegion": "us"}
                if with_scaling:
                    config["scaling"] = dict(SCALING)
                body = {"namespace": self.namespace, "config": config}
                response = self.http.post(f"{CATALOG}/recipe/{recipe}/deploy",
                                          headers=self._headers(), json=body)
                if response.status_code >= 500:
                    raise TrialError(f"Hugging Face answered {response.status_code} while starting "
                                     "the model, so it may exist")
                if response.status_code < 400:
                    endpoint = response.json()["endpoint"]
                    self.name = endpoint.get("name", name)
                    found.update(access_mode=mode, scaling_accepted_at_creation=with_scaling,
                                 create_body=body, refused=refused)
                    self.say(f"Started {self.name} with access mode {mode}.")
                    return endpoint
                refused.append({"type": mode, "scaling": with_scaling,
                                "status": response.status_code,
                                "answer": _scrub(response.text[:300], self.token)})
                self.say(f"Hugging Face refused access mode {mode}"
                         f"{' with sleep settings' if with_scaling else ''} ({response.status_code}).")
        found["refused"] = refused
        raise TrialError("Hugging Face refused every way of starting the model")

    def _wait_until_running(self, states: list[str]) -> str:
        waited = 0.0
        while True:
            state = states[-1]
            if state in FAILED:
                raise TrialError(f"the model's state became {state}")
            if waited >= WAIT_SECONDS:
                raise TrialError(f"the model was still {state} after 20 minutes")
            self.sleep(POLL_SECONDS)
            waited += POLL_SECONDS
            status = self._get(f"{ENDPOINTS}/endpoint/{self.namespace}/{self.name}")["status"]
            if status["state"] != states[-1]:
                states.append(status["state"])
                self.say(f"State: {status['state']}")
            if status["state"] == "running":
                if not status.get("url"):
                    raise TrialError("the model runs but Hugging Face gave no address")
                return status["url"]

    def _ask(self, url: str, model: str, *, with_token: bool) -> int:
        """The status of one chat request. With the token, waits while the model wakes."""
        body = {"model": model, "max_tokens": 5,
                "messages": [{"role": "user", "content": "Say hello."}]}
        for attempt in range(WAKE_TRIES if with_token else 1):
            if attempt:
                self.sleep(POLL_SECONDS)
            response = self.http.post(f"{url.rstrip('/')}/v1/chat/completions", json=body,
                                      headers=self._headers() if with_token else {}, timeout=120.0)
            if response.status_code not in WAKING:
                break
        return response.status_code

    def delete(self, found: dict[str, Any]) -> None:
        if not self.name:
            return
        try:
            response = self.http.delete(f"{ENDPOINTS}/endpoint/{self.namespace}/{self.name}",
                                        headers=self._headers())
            # 404: it was never made, because Hugging Face refused to start it.
            found["deleted"] = response.status_code < 400 or response.status_code == 404
        except httpx.HTTPError:
            found["deleted"] = False
        if found["deleted"] and response.status_code == 404:
            self.say("Nothing was left at Hugging Face.")
        elif found["deleted"]:
            self.say("Deleted. Check https://endpoints.huggingface.co that nothing is left.")
        else:
            self.say(f"Couldn't delete {self.name}. Delete it at https://endpoints.huggingface.co "
                     "now, or it keeps costing money.")


def _url_form(url: str) -> str:
    """The address without its own name, e.g. https://*.us-east-1.aws.endpoints.huggingface.cloud."""
    host = httpx.URL(url).host
    return f"https://*.{host.partition('.')[2]}" if "." in host else url


def _scrub(text: str, token: str) -> str:
    return text.replace(token, "[token]") if token else text


def _sayer(out: TextIO, token: str) -> Callable[[str], None]:
    def say(text: str) -> None:
        print(_scrub(text, token), file=out, flush=True)

    return say


if __name__ == "__main__":
    sys.exit(main())
