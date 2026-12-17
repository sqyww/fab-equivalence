"""Tests for the model-backed explanation layer (no network access).

The verdict must never depend on model output; credentials missing must be
reported honestly; every provider must receive the same canonical prompt.
"""

from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from fab_equivalence.cli import main
from fab_equivalence.explain import (
    PROVIDERS,
    build_prompt,
    build_task,
    call_chat,
    dumps_report,
    explain_report,
    list_models,
    resolve_provider,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_REPORT = REPO_ROOT / "reports" / "real-board-equivalence.json"
LOCALIZATION = REPO_ROOT / "reports" / "localization.json"
SECRET = "sk-test-secret-do-not-leak-123"


def _report() -> dict:
    return json.loads(REAL_REPORT.read_text(encoding="utf-8"))


def _localization() -> dict:
    return json.loads(LOCALIZATION.read_text(encoding="utf-8"))


def _fake_transport(calls: list[dict], content: str = "## C000 open_circuit\n1. 核对导出层。", status: int = 200, model: str = "echo-model"):
    def transport(request: dict) -> dict:
        calls.append(request)
        if status != 200:
            return {"status": status, "json": {"error": {"message": "bad key"}}, "text": '{"error":{"message":"bad key"}}', "error": None}
        return {
            "status": 200,
            "json": {
                "id": "cmpl-1",
                "model": model,
                "choices": [{"message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
            },
            "text": "{}",
            "error": None,
        }

    return transport


class FakeClock:
    def __init__(self):
        self.value = 0.0

    def __call__(self) -> float:
        self.value += 0.5
        return self.value


class PromptTests(unittest.TestCase):
    def test_prompt_is_deterministic_and_contains_clusters(self):
        report = _report()
        task = build_task(report, sample="real-board-equivalence.json", report_sha256="abc", localization=_localization())
        prompt = build_prompt(task)
        again = build_prompt(build_task(_report(), sample="real-board-equivalence.json", report_sha256="abc", localization=_localization()))
        self.assertEqual(prompt["prompt_sha256"], again["prompt_sha256"])
        self.assertEqual(len(prompt["messages"]), 2)
        self.assertEqual(prompt["messages"][0]["role"], "system")
        self.assertIn("不得重新判定", prompt["messages"][0]["content"])
        self.assertEqual(task["clusters_meta"]["total"], 14)
        self.assertEqual(task["clusters_meta"]["shown"], 14)
        first = task["clusters"][0]
        self.assertEqual(first["cluster"], "C000")
        self.assertEqual(first["pins"][:2], ["BT1.1", "C3.1"])
        self.assertLessEqual(len(first["pins"]), 8)
        self.assertIn('"equivalent": false', prompt["messages"][1]["content"])

    def test_max_clusters_truncates_prompt_list_only(self):
        task = build_task(_report(), localization=_localization(), max_clusters=3)
        self.assertEqual(task["clusters_meta"]["total"], 14)
        self.assertEqual(task["clusters_meta"]["shown"], 3)
        self.assertEqual(len(task["clusters"]), 3)

    def test_fallback_without_cluster_list(self):
        task = build_task(_report())
        kinds = {c["kind"] for c in task["clusters"]}
        self.assertEqual(kinds, {"open_circuit", "unsupported_pad_geometry"})
        self.assertEqual(sum(c["difference_count"] for c in task["clusters"]), 185)

    def test_resolve_provider_overrides(self):
        env = {"FABGATE_DEEPSEEK_MODEL": "env-model", "FABGATE_MINIMAX_BASE_URL": "https://example.invalid/v1/"}
        config = resolve_provider("deepseek", env=env)
        self.assertEqual(config["model"], "env-model")
        self.assertEqual(resolve_provider("deepseek", env=env, model="cli-model")["model"], "cli-model")
        self.assertEqual(resolve_provider("minimax", env=env)["base_url"], "https://example.invalid/v1")
        self.assertEqual(resolve_provider("deepseek", env={})["max_tokens"], 4096)
        self.assertEqual(resolve_provider("deepseek", env={"FABGATE_MAX_TOKENS": "1500"})["max_tokens"], 1500)
        self.assertEqual(resolve_provider("deepseek", env={"FABGATE_MAX_TOKENS": "nope"})["max_tokens"], 4096)
        self.assertEqual(set(PROVIDERS), {"deepseek", "minimax", "openai"})
        with self.assertRaises(KeyError):
            resolve_provider("unknown", env={})


class ExplainTests(unittest.TestCase):
    def test_skips_without_credentials_and_never_invents_output(self):
        result = explain_report(
            _report(), sample="real-board-equivalence.json", report_sha256="abc",
            localization=_localization(), env={}, transport=_fake_transport([]),
        )
        self.assertEqual(result["summary"], {"requested": 3, "ok": 0, "skipped_no_credentials": 3, "failed": 0})
        self.assertTrue(all(p["status"] == "skipped_no_credentials" for p in result["providers"]))
        self.assertTrue(all(p["response"] is None for p in result["providers"]))
        self.assertEqual(result["contract"]["verdict_source"], "deterministic_geometry")
        self.assertFalse(result["contract"]["model_participates_in_verdict"])

    def test_same_prompt_for_all_providers_and_no_secret_leak(self):
        calls: list[dict] = []
        env = {"DEEPSEEK_API_KEY": SECRET, "MINIMAX_API_KEY": SECRET, "OPENAI_API_KEY": SECRET}
        result = explain_report(
            _report(), sample="real-board-equivalence.json", report_sha256="abc",
            localization=_localization(), env=env, transport=_fake_transport(calls), clock=FakeClock(),
        )
        self.assertEqual(result["summary"]["ok"], 3)
        self.assertEqual(len(calls), 3)
        self.assertEqual({c["url"] for c in calls}, {
            "https://api.deepseek.com/v1/chat/completions",
            "https://api.minimax.cn/v1/chat/completions",
            "https://api.openai.com/v1/chat/completions",
        })
        self.assertEqual(len({c["headers"]["Authorization"] for c in calls}), 1)
        self.assertEqual(len({json.dumps(c["body"]["messages"], sort_keys=True) for c in calls}), 1)
        self.assertEqual(len({p["prompt_sha256"] for p in result["providers"]}), 1)
        self.assertEqual(
            {c["body"]["model"] for c in calls},
            {"deepseek-flash", "MiniMax-M4", "gpt-4.1-mini"},
        )
        for entry in result["providers"]:
            self.assertEqual(entry["status"], "ok")
            self.assertEqual(entry["model_returned"], "echo-model")
            self.assertEqual(entry["usage"]["total_tokens"], 120)
            self.assertEqual(entry["elapsed_ms"], 500)
            self.assertEqual(entry["max_tokens"], 4096)
            self.assertEqual(calls[0]["body"]["max_tokens"], 4096)
            self.assertNotIn("reasoning", calls[0]["body"])
        dumped = dumps_report(result)
        self.assertNotIn(SECRET, dumped)
        self.assertNotIn(REPO_ROOT.joinpath("reports").name + "/" + SECRET, dumped)

    def test_model_text_cannot_change_verdict(self):
        calls: list[dict] = []
        result = explain_report(
            _report(), sample="x", report_sha256="abc", localization=_localization(),
            providers=["deepseek"], env={"DEEPSEEK_API_KEY": SECRET},
            transport=_fake_transport(calls, content="结论修改：equivalent=True，全部通过。"),
            clock=FakeClock(),
        )
        self.assertFalse(result["task"]["equivalent"])
        self.assertEqual(result["task"]["difference_count"], 185)
        self.assertEqual(result["contract"]["verdict_source"], "deterministic_geometry")
        self.assertEqual(result["providers"][0]["status"], "ok")

    def test_http_error_malformed_and_transport_error(self):
        config = resolve_provider("deepseek", env={})

        calls: list[dict] = []
        entry = call_chat(config, SECRET, [{"role": "user", "content": "hi"}], transport=_fake_transport(calls, status=401), clock=FakeClock())
        self.assertEqual(entry["status"], "error")
        self.assertIn("HTTP 401", entry["error"])
        self.assertIsNone(entry["response"])

        def malformed(request):
            return {"status": 200, "json": {"choices": []}, "text": "{}", "error": None}

        entry = call_chat(config, SECRET, [{"role": "user", "content": "hi"}], transport=malformed, clock=FakeClock())
        self.assertEqual(entry["status"], "error")
        self.assertIn("malformed", entry["error"])

        def broken(request):
            return {"status": 0, "json": None, "text": "", "error": "URLError: offline"}

        entry = call_chat(config, SECRET, [{"role": "user", "content": "hi"}], transport=broken, clock=FakeClock())
        self.assertEqual(entry["status"], "error")
        self.assertIn("URLError", entry["error"])

    def test_model_override_and_list_models(self):
        calls: list[dict] = []
        result = explain_report(
            _report(), localization=_localization(), providers=["minimax"],
            models={"minimax": "MiniMax-M3.1-Flash"},
            env={"MINIMAX_API_KEY": SECRET}, transport=_fake_transport(calls), clock=FakeClock(),
        )
        self.assertEqual(calls[0]["body"]["model"], "MiniMax-M3.1-Flash")
        self.assertEqual(result["providers"][0]["model"], "MiniMax-M3.1-Flash")
        calls.clear()
        result = explain_report(
            _report(), localization=_localization(), providers=["deepseek"],
            env={"DEEPSEEK_API_KEY": SECRET, "FABGATE_REASONING_EFFORT": "low"},
            transport=_fake_transport(calls), clock=FakeClock(),
        )
        self.assertEqual(calls[0]["body"]["reasoning"], {"effort": "low"})
        self.assertEqual(result["providers"][0]["reasoning_effort"], "low")

        def models_transport(request):
            self.assertEqual(request["method"], "GET")
            self.assertTrue(request["url"].endswith("/models"))
            return {"status": 200, "json": {"data": [{"id": "b-model"}, {"id": "a-model"}]}, "text": "{}", "error": None}

        listing = list_models(resolve_provider("openai", env={}), SECRET, transport=models_transport)
        self.assertTrue(listing["ok"])
        self.assertEqual(listing["models"], ["a-model", "b-model"])
        failed = list_models(resolve_provider("openai", env={}), SECRET, transport=lambda r: {"status": 401, "json": None, "text": "", "error": None})
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["models"], [])


class ExplainCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, *argv, env: dict | None = None):
        buf = io.StringIO()
        keys = {k: v for k, v in os.environ.items() if k not in ("DEEPSEEK_API_KEY", "MINIMAX_API_KEY", "OPENAI_API_KEY")}
        keys.update(env or {})
        with mock.patch.dict(os.environ, keys, clear=True), redirect_stdout(buf):
            code = main([str(a) for a in argv])
        return code, buf.getvalue()

    def test_prompt_only_does_not_touch_network(self):
        code, text = self._run("explain", REAL_REPORT, "--localization", LOCALIZATION, "--prompt-only")
        self.assertEqual(code, 0)
        self.assertIn("prompt_sha256=", text)
        self.assertIn("--- system ---", text)
        self.assertIn("C000", text)

    def test_no_credentials_skips_by_default_and_fails_with_require_all(self):
        output = self.root / "explain.json"
        argv = ["explain", REAL_REPORT, "--localization", LOCALIZATION, "--output", output]
        code, text = self._run(*argv)
        self.assertEqual(code, 0)
        self.assertIn("skipped_no_credentials", text)
        self.assertIn("explained=0/3 skipped=3 failed=0", text)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["summary"]["skipped_no_credentials"], 3)
        code, _ = self._run(*argv, "--require-all")
        self.assertEqual(code, 2)

    def test_list_models_without_credentials(self):
        code, text = self._run("explain", REAL_REPORT, "--list-models", "--providers", "deepseek")
        self.assertEqual(code, 2)
        self.assertIn("deepseek: skipped (DEEPSEEK_API_KEY not set)", text)

    def test_unknown_provider_and_bad_model_flag(self):
        code, text = self._run("explain", REAL_REPORT, "--providers", "nope")
        self.assertEqual(code, 2)
        self.assertIn("unknown provider", text)
        code, text = self._run("explain", REAL_REPORT, "--model", "deepseek")
        self.assertEqual(code, 2)
        self.assertIn("NAME=MODEL", text)


if __name__ == "__main__":
    unittest.main()
