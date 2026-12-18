"""The paid trial the owner runs once before the Hugging Face plugin is built.

Everything here runs against a stand-in for Hugging Face: no request leaves the machine.
"""

import importlib.util
import io
import json
from pathlib import Path

import httpx
import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "huggingface_trial.py"
_spec = importlib.util.spec_from_file_location("huggingface_trial", _SCRIPT)
trial = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(trial)

TOKEN = "hf_stand_in_token_not_real_0123456789"
ENV = {"HUGGINGFACE_TOKEN": TOKEN, "HUGGINGFACE_NAMESPACE": "example-org"}
ANSWER = "Hello from the model"


class StandIn:
    """Hugging Face as far as the trial sees it. Records every request."""

    def __init__(self, *, states=("initializing", "running"), refuse_type=(), on_create=None,
                 answers=None):
        self.requests: list[httpx.Request] = []
        self.states = list(states)
        self.refuse_type = set(refuse_type)
        self.created: str | None = None
        # Called after the endpoint exists, e.g. to lose the answer to the create request.
        self.on_create = on_create
        # Status codes for the chat requests, in order: (with token, without token) pairs.
        self.answers = list(answers) if answers else None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/api/v1/catalog/list":
            return httpx.Response(200, json={"items": [
                _model("small/text-model", "text-generation", [("r-cpu", "cpu", "intel-spr-x4")]),
                _model("big/text-model", "text-generation", [("r-gpu", "gpu", "nvidia-l4-x1")]),
                _model("small/image-model", "text-to-image", [("r-img", "cpu", "intel-spr-x2")]),
            ]})
        if path == "/v2/compute/example-org":
            return httpx.Response(200, json={"computes": [
                _machine("intel-spr", "x4", "cpu", 0.8, us="available"),
                _machine("intel-spr", "x2", "cpu", 0.1, us="available"),
                _machine("nvidia-l4", "x1", "gpu", 1.8, us="available"),
                _machine("nvidia-t4", "x1", "gpu", 0.5, us="not_available"),
            ]})
        if path.startswith("/api/v1/catalog/recipe/") and request.method == "POST":
            body = json.loads(request.content)
            if body["config"]["type"] in self.refuse_type:
                return httpx.Response(400, json={"error": "type not allowed"})
            self.created = body["config"]["name"]
            if self.on_create:
                self.on_create(request)
            return httpx.Response(200, json={"endpoint": _endpoint(self.created, "pending")})
        if self.created and path == f"/v2/endpoint/example-org/{self.created}":
            if request.method == "DELETE":
                return httpx.Response(200, json={})
            state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
            return httpx.Response(200, json=_endpoint(self.created, state))
        if request.url.host == "model.example" and path == "/v1/chat/completions":
            if self.answers is not None:
                return httpx.Response(self.answers.pop(0), json={"error": "stand-in"})
            if request.headers.get("authorization") != f"Bearer {TOKEN}":
                return httpx.Response(401, json={"error": "unauthorized"})
            return httpx.Response(200, json={"choices": [{"message": {"content": ANSWER}}]})
        return httpx.Response(404, json={"error": f"no stand-in for {request.method} {path}"})

    def calls(self, method: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == method]


def _model(repo: str, task: str, recipes: list[tuple[str, str, str]]) -> dict:
    return {
        "repoId": repo, "modelName": repo.split("/")[1], "task": task, "license": "apache-2.0",
        "recipes": [
            {"publicId": pid, "accelerator": acc, "defaultInstance": inst, "engineType": "vllm"}
            for pid, acc, inst in recipes
        ],
    }


def _machine(kind: str, size: str, accelerator: str, price: float, *, us: str) -> dict:
    return {
        "instanceType": kind, "instanceSize": size, "accelerator": accelerator,
        "pricePerHour": price, "deprecated": False, "reserved": False,
        "geoRegions": [{"geoRegionName": "us", "computeStatus": us},
                       {"geoRegionName": "eu", "computeStatus": "not_available"}],
    }


def _endpoint(name: str, state: str) -> dict:
    status = {"state": state}
    if state == "running":
        status["url"] = "https://model.example"
    return {"name": name, "type": "private", "status": status}


def run(stand_in: StandIn, tmp_path: Path, *args: str, sleep=lambda _s: None) -> tuple[int, str, Path]:
    out = io.StringIO()
    result = tmp_path / "trial-result.json"
    client = httpx.Client(transport=httpx.MockTransport(stand_in))
    code = trial.main(list(args), client=client, env=ENV, out=out, sleep=sleep, result_path=result)
    return code, out.getvalue(), result


def test_without_yes_nothing_is_created(tmp_path):
    stand_in = StandIn()
    code, out, result = run(stand_in, tmp_path)
    assert code == 0
    assert "small/text-model" in out and "$0.80 per hour" in out
    assert "image-model" not in out
    assert stand_in.calls("POST") == [] and stand_in.calls("DELETE") == []
    assert not result.exists()


def test_gpu_picks_a_graphics_card(tmp_path):
    code, out, _ = run(StandIn(), tmp_path, "--gpu")
    assert code == 0
    # The cheaper T4 isn't available in the US, so the L4 is chosen.
    assert "big/text-model" in out and "nvidia-l4-x1" in out and "$1.80 per hour" in out


def test_endpoint_is_deleted_when_waiting_fails(tmp_path):
    stand_in = StandIn(states=("initializing", "failed"))
    code, out, result = run(stand_in, tmp_path, "--yes")
    assert code == 1
    deleted = stand_in.calls("DELETE")
    assert len(deleted) == 1 and deleted[0].url.path == f"/v2/endpoint/example-org/{stand_in.created}"
    assert "Deleted." in out
    assert json.loads(result.read_text())["states_seen"] == ["pending", "initializing", "failed"]


def test_endpoint_is_deleted_on_interrupt(tmp_path):
    stand_in = StandIn(states=("initializing",))

    def interrupt(_seconds):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(stand_in, tmp_path, "--yes", sleep=interrupt)
    assert len(stand_in.calls("DELETE")) == 1


def test_token_is_not_in_output_or_result(tmp_path):
    stand_in = StandIn()
    code, out, result = run(stand_in, tmp_path, "--yes")
    assert code == 0
    saved = result.read_text()
    for text in (out, saved):
        assert TOKEN not in text
        assert ANSWER not in text
    found = json.loads(saved)
    assert found["access_mode"] == "private"
    assert found["scaling_accepted_at_creation"] is True
    assert found["with_token"] == 200 and found["without_token"] == 401
    assert found["create_body"]["config"]["scaling"] == {
        "minReplica": 0, "maxReplica": 1, "scaleToZeroTimeout": 15,
    }
    assert found["create_body"]["config"]["geoRegion"] == "us"
    assert len(stand_in.calls("DELETE")) == 1


def test_falls_back_to_authenticated(tmp_path):
    stand_in = StandIn(refuse_type={"private"})
    code, out, result = run(stand_in, tmp_path, "--yes")
    assert code == 0
    found = json.loads(result.read_text())
    assert found["access_mode"] == "authenticated"
    assert "private" in out  # says that private was refused
    assert len(stand_in.calls("DELETE")) == 1


def test_missing_settings_spend_nothing(tmp_path):
    stand_in = StandIn()
    out = io.StringIO()
    client = httpx.Client(transport=httpx.MockTransport(stand_in))
    code = trial.main(["--yes"], client=client, env={}, out=out, sleep=lambda _s: None,
                      result_path=tmp_path / "r.json")
    assert code == 2
    assert "HUGGINGFACE_TOKEN" in out.getvalue()
    assert stand_in.requests == []


def test_endpoint_is_deleted_when_the_start_answer_is_lost(tmp_path):
    def lose_answer(request):
        raise httpx.ReadTimeout("no answer", request=request)

    stand_in = StandIn(on_create=lose_answer)
    code, out, _ = run(stand_in, tmp_path, "--yes")
    assert code == 1
    deleted = stand_in.calls("DELETE")
    assert len(deleted) == 1 and deleted[0].url.path == f"/v2/endpoint/example-org/{stand_in.created}"


def test_endpoint_is_deleted_on_interrupt_while_starting(tmp_path):
    def interrupt(_request):
        raise KeyboardInterrupt

    stand_in = StandIn(on_create=interrupt)
    with pytest.raises(KeyboardInterrupt):
        run(stand_in, tmp_path, "--yes")
    assert len(stand_in.calls("DELETE")) == 1


def test_nothing_left_when_every_mode_is_refused(tmp_path):
    stand_in = StandIn(refuse_type={"private", "authenticated"})
    code, out, result = run(stand_in, tmp_path, "--yes")
    assert code == 1
    assert "Couldn't delete" not in out
    assert json.loads(result.read_text())["deleted"] is True


def test_errors_without_a_token_are_not_proof(tmp_path):
    stand_in = StandIn(answers=[200, 503])
    code, out, result = run(stand_in, tmp_path, "--yes")
    assert code == 1
    assert "Only your account" not in out
    assert json.loads(result.read_text())["access_check"] == "inconclusive"
    assert len(stand_in.calls("DELETE")) == 1


def test_a_model_that_answers_without_a_token_fails_the_trial(tmp_path):
    code, out, result = run(StandIn(answers=[200, 200]), tmp_path, "--yes")
    assert code == 1
    assert json.loads(result.read_text())["access_check"] == "open"


def test_the_model_must_answer_with_the_token(tmp_path):
    code, out, result = run(StandIn(answers=[503] * 8 + [401]), tmp_path, "--yes")
    assert code == 1
    found = json.loads(result.read_text())
    assert found["with_token"] == 503 and found["access_check"] == "inconclusive"


def test_waits_while_the_model_wakes(tmp_path):
    code, out, result = run(StandIn(answers=[503, 503, 200, 401]), tmp_path, "--yes")
    assert code == 0
    found = json.loads(result.read_text())
    assert found["with_token"] == 200 and found["access_check"] == "restricted"
