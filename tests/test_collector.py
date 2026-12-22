"""Tests for collector/ai_usage_collector.py. Standard library only:

    python3 -m unittest discover -s tests -v
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from contextlib import redirect_stdout, redirect_stderr
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = importlib.util.spec_from_file_location("collector", os.path.join(ROOT, "collector", "ai_usage_collector.py"))
c = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(c)

H, D = 3600, 86400


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def write_jsonl(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def check_contract(test, payload):
    """The schema v2 rules the Android app relies on (HANDOFF.md section 4)."""
    test.assertEqual(payload["version"], 2)
    test.assertIsInstance(payload["updated"], int)
    test.assertIsInstance(payload["errors"], dict)
    for s in payload["services"]:
        test.assertIn(s["id"], ("claude", "codex", "grok", "openrouter"))
        test.assertIn(s["source"], ("api", "logs", "web"))
        test.assertGreaterEqual(len(s["windows"]), 1)
        secs = [w["seconds"] for w in s["windows"]]
        test.assertEqual(secs, sorted(secs))
        for w in s["windows"]:
            money = {"spent_usd", "limit_usd"} if s["id"] == "openrouter" else set()
            test.assertEqual(set(w), {"id", "seconds", "used_percent", "resets_at", "estimate"} | money)
            if money and w["limit_usd"] is None:
                test.assertIsNone(w["used_percent"])
            else:
                test.assertTrue(0 <= w["used_percent"] <= 100)
            test.assertTrue(w["resets_at"] is None or isinstance(w["resets_at"], int))


class Sandbox(unittest.TestCase):
    """Each test gets an empty home: no Claude, no Codex, no config, no GitHub login."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        self.patches = [
            mock.patch.object(c, "CLAUDE_DIR", os.path.join(self.home, ".claude")),
            mock.patch.object(c, "CODEX_DIR", os.path.join(self.home, ".codex")),
            mock.patch.object(c, "CONFIG_PATH", os.path.join(self.home, ".config", "ai-usage-tiles", "config.json")),
            mock.patch.object(c, "LEGACY_CONFIG_PATH", os.path.join(self.home, ".config", "ai-usage-tiles", "config.json")),
            mock.patch.object(c.shutil, "which", lambda name: None),  # no gh, qrencode, security
            mock.patch.object(c, "interactive", lambda: False),  # never wait for typing (NUL is a "tty" on Windows)
            mock.patch.object(c.getpass, "getpass", side_effect=AssertionError("tests must not prompt")),
            mock.patch.object(c, "windows_credential_blobs", lambda *a: []),  # don't read this PC's real logins
            mock.patch.object(c, "link_missing", lambda url: False),  # no network
            mock.patch.dict(os.environ, {}, clear=False),
        ]
        for p in self.patches:
            p.start()
        os.environ.pop("AI_USAGE_GITHUB_TOKEN", None)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()


class Helpers(unittest.TestCase):
    def test_parse_ts(self):
        self.assertEqual(c.parse_ts("1970-01-01T00:00:10Z"), 10)
        self.assertEqual(c.parse_ts(10), 10)
        self.assertEqual(c.parse_ts(1_796_000_000_000), 1_796_000_000)  # milliseconds
        self.assertIsNone(c.parse_ts(None))
        self.assertIsNone(c.parse_ts("garbage"))

    def test_window_id(self):
        self.assertEqual(c.window_id(5 * H), "5h")
        self.assertEqual(c.window_id(7 * D), "7d")
        self.assertEqual(c.window_id(90 * 60), "90m")

    def test_make_window_clamps_and_rolls_over(self):
        now = 1_000_000
        self.assertEqual(c.make_window(5 * H, 140, now + 60, now=now)["used_percent"], 100)
        self.assertEqual(c.make_window(5 * H, -3, now + 60, now=now)["used_percent"], 0)
        past = c.make_window(5 * H, 80, now - 1, now=now)
        self.assertEqual((past["used_percent"], past["resets_at"]), (0, None))


class Claude(Sandbox):
    def test_not_installed_gives_no_tile(self):
        self.assertIsNone(c.claude({}))

    def test_api_used_when_logged_in(self):
        later = time.time() + 2 * H
        os.makedirs(os.path.join(self.home, ".claude"))
        with open(os.path.join(self.home, ".claude", ".credentials.json"), "w") as f:
            json.dump({"claudeAiOauth": {"accessToken": "t", "expiresAt": (time.time() + H) * 1000}}, f)
        api = {"five_hour": {"utilization": 42, "resets_at": iso(later)},
               "seven_day": {"utilization": 18, "resets_at": iso(later + 3 * D)},
               "seven_day_opus": {"utilization": 99, "resets_at": iso(later)}}  # per-model: must be ignored
        with mock.patch.object(c, "http_json", return_value=api) as h:
            s = c.claude({})
        self.assertEqual(h.call_args.kwargs["headers"]["Authorization"], "Bearer t")
        self.assertEqual(s["source"], "api")
        self.assertEqual([(w["id"], w["used_percent"]) for w in s["windows"]], [("5h", 42), ("7d", 18)])

    def test_windows_credential_manager_login(self):
        os.makedirs(os.path.join(self.home, ".claude"))
        with open(os.path.join(self.home, ".claude", ".credentials.json"), "w") as f:
            json.dump({"mcpOAuth": {}}, f)  # newer Claude Code: no claudeAiOauth in the file
        blobs = ["not json", json.dumps({"claudeAiOauth": {"accessToken": "wcm"}})]
        api = {"five_hour": {"utilization": 7, "resets_at": iso(time.time() + H)}}
        with mock.patch.object(c, "windows_credential_blobs", lambda *a: blobs), \
             mock.patch.object(c, "http_json", return_value=api) as h:
            s = c.claude({})
        self.assertEqual(h.call_args.kwargs["headers"]["Authorization"], "Bearer wcm")
        self.assertEqual(s["source"], "api")

    def test_seven_day_only(self):
        os.makedirs(os.path.join(self.home, ".claude"))
        with open(os.path.join(self.home, ".claude", ".credentials.json"), "w") as f:
            json.dump({"claudeAiOauth": {"accessToken": "t"}}, f)
        api = {"five_hour": None, "seven_day": {"utilization": 5, "resets_at": iso(time.time() + D)}}
        with mock.patch.object(c, "http_json", return_value=api):
            self.assertEqual([w["id"] for w in c.claude({})["windows"]], ["7d"])

    def write_saved(self, windows):
        os.makedirs(os.path.join(self.home, ".claude"), exist_ok=True)
        with open(os.path.join(self.home, ".claude", c.SAVED_LIMITS_FILE), "w") as f:
            json.dump({"windows": windows}, f)

    def test_mod_numbers_used_when_login_expired(self):
        now = time.time()
        self.write_saved({
            "five_hour": {"used_percentage": 24, "resets_at": now + H, "saved_at": now - 60},
            "seven_day": {"used_percentage": 19, "resets_at": now + 3 * D, "saved_at": now - 60}})
        with mock.patch.object(c, "http_json", side_effect=AssertionError("no login: API must not be called")):
            s = c.claude({})
        self.assertEqual([(w["id"], w["used_percent"], w["estimate"]) for w in s["windows"]],
                         [("5h", 24, False), ("7d", 19, False)])
        check_contract(self, {"version": 2, "updated": 1, "services": [s], "errors": {}})

    def test_old_or_reset_mod_numbers_are_estimates(self):
        now = time.time()
        self.write_saved({
            "five_hour": {"used_percentage": 80, "resets_at": now - 60, "saved_at": now - 2 * H},
            "seven_day": {"used_percentage": 40, "resets_at": now + D, "saved_at": now - 2 * H}})
        s = c.claude({})
        self.assertEqual([(w["id"], w["used_percent"], w["estimate"]) for w in s["windows"]],
                         [("5h", 0, True), ("7d", 40, True)])

    def test_all_windows_reset_falls_back_to_logs(self):
        now = time.time()
        self.write_saved({"five_hour": {"used_percentage": 80, "resets_at": now - 60, "saved_at": now - D}})
        self.assertIsNone(c.claude_from_mod())

    def test_half_written_file_falls_back(self):
        os.makedirs(os.path.join(self.home, ".claude"), exist_ok=True)
        with open(os.path.join(self.home, ".claude", c.SAVED_LIMITS_FILE), "w") as f:
            f.write('{"windows": {"five_')
        with mock.patch.object(c.time, "sleep", lambda s: None):
            self.assertIsNone(c.claude_from_mod())

    def test_install_claude_mod_keeps_settings_and_other_plugin_dirs(self):
        src = os.path.join(ROOT, "mod", "ai-usage-tiles")
        claude_dir = os.path.join(self.home, ".claude")
        os.makedirs(claude_dir)
        with open(os.path.join(claude_dir, "settings.json"), "w") as f:
            json.dump({"theme": "dark", "env": {"FOO": "1", "CLAUDE_CODE_PLUGIN_DIRS": "/other"}}, f)
        with redirect_stdout(io.StringIO()):
            c.install_claude_mod(src)
            c.install_claude_mod(src)  # again: no duplicate entry
        with open(os.path.join(claude_dir, "settings.json")) as f:
            d = json.load(f)
        self.assertEqual(d["theme"], "dark")
        self.assertEqual(d["env"]["FOO"], "1")
        dirs = d["env"]["CLAUDE_CODE_PLUGIN_DIRS"].split(os.pathsep)
        self.assertEqual(dirs[0], "/other")
        self.assertEqual(len(dirs), 2)
        for rel in c.MOD_FILES:
            self.assertTrue(os.path.isfile(os.path.join(claude_dir, c.MOD_DIR_NAME, *rel.split("/"))))
        c.uninstall_claude_mod()
        with open(os.path.join(claude_dir, "settings.json")) as f:
            d = json.load(f)
        self.assertEqual(d["env"], {"FOO": "1", "CLAUDE_CODE_PLUGIN_DIRS": "/other"})
        self.assertFalse(os.path.exists(os.path.join(claude_dir, c.MOD_DIR_NAME)))

    def test_expired_token_falls_back_to_log_estimate(self):
        now = time.time()
        os.makedirs(os.path.join(self.home, ".claude"))
        with open(os.path.join(self.home, ".claude", ".credentials.json"), "w") as f:
            json.dump({"claudeAiOauth": {"accessToken": "t", "expiresAt": (now - 60) * 1000}}, f)

        def msg(ts, mid, tokens):
            return {"type": "assistant", "timestamp": iso(ts), "requestId": mid,
                    "message": {"id": mid, "usage": {"input_tokens": tokens, "output_tokens": 0}}}
        write_jsonl(os.path.join(self.home, ".claude", "projects", "p", "s.jsonl"), [
            msg(now - 2 * D, "old", 1000),          # an earlier 5h block: sets the limit
            msg(now - 60, "a", 250), msg(now - 30, "a", 250),  # duplicate line counted once
            msg(now - 10, "b", 250),
        ])
        with mock.patch.object(c, "http_json", side_effect=AssertionError("API must not be called")):
            s = c.claude({})
        self.assertEqual(s["source"], "logs")
        self.assertEqual(s["windows"][0]["used_percent"], 50.0)
        self.assertTrue(s["windows"][0]["estimate"])


class Codex(Sandbox):
    def test_not_installed_gives_no_tile(self):
        self.assertIsNone(c.codex({}))

    def test_latest_snapshot_wins(self):
        now = time.time()
        sess = os.path.join(self.home, ".codex", "sessions", "2026", "12", "09")
        old = {"timestamp": iso(now - H), "payload": {"rate_limits": {"primary": {"used_percent": 90}}}}
        new = {"timestamp": iso(now - 60), "payload": {"type": "token_count", "rate_limits": {
            "primary": {"used_percent": 12.5, "window_minutes": 300, "resets_in_seconds": 3600},
            "secondary": {"used_percent": 40, "window_minutes": 10080, "resets_at": now + 2 * D}}}}
        write_jsonl(os.path.join(sess, "a.jsonl"), [old])
        write_jsonl(os.path.join(sess, "b.jsonl"), [{"timestamp": iso(now), "type": "noise"}, new])
        s = c.codex({})
        self.assertEqual([(w["id"], w["used_percent"]) for w in s["windows"]], [("5h", 12.5), ("7d", 40)])
        self.assertAlmostEqual(s["windows"][0]["resets_at"], now - 60 + 3600, delta=2)

    def test_empty_premium_bucket_does_not_hide_plan_limits(self):
        # Real Codex logs: a "codex" snapshot with numbers, then an empty "premium" one 0.5 s later
        now = time.time()
        sess = os.path.join(self.home, ".codex", "sessions")
        write_jsonl(os.path.join(sess, "a.jsonl"), [
            {"timestamp": iso(now - 1), "payload": {"type": "token_count", "rate_limits": {
                "limit_id": "codex", "primary": {"used_percent": 99, "window_minutes": 300, "resets_at": now + H},
                "secondary": {"used_percent": 90, "window_minutes": 10080, "resets_at": now + 5 * D}}}},
            {"timestamp": iso(now - 0.5), "payload": {"type": "token_count", "rate_limits": {
                "limit_id": "premium", "primary": None, "secondary": None}}},
        ])
        s = c.codex({})
        self.assertEqual([(w["id"], w["used_percent"]) for w in s["windows"]], [("5h", 99), ("7d", 90)])

    def test_plan_bucket_beats_newer_other_bucket(self):
        now = time.time()
        sess = os.path.join(self.home, ".codex", "sessions")
        write_jsonl(os.path.join(sess, "a.jsonl"), [
            {"timestamp": iso(now - 60), "payload": {"rate_limits": {
                "limit_id": "codex", "primary": {"used_percent": 30, "window_minutes": 300}}}},
            {"timestamp": iso(now), "payload": {"rate_limits": {
                "limit_id": "premium", "primary": {"used_percent": 5, "window_minutes": 300}}}},
        ])
        self.assertEqual(c.codex({})["windows"][0]["used_percent"], 30)

    def test_seven_day_only_plan(self):
        sess = os.path.join(self.home, ".codex", "sessions")
        write_jsonl(os.path.join(sess, "a.jsonl"), [{"timestamp": iso(time.time()), "payload": {"rate_limits": {
            "primary": None, "secondary": {"used_percent": 44, "window_minutes": 10080}}}}])
        self.assertEqual([w["id"] for w in c.codex({})["windows"]], ["7d"])


class OpenRouter(Sandbox):
    KEY = "sk-or-v1-SECRET"
    NOW = 1798020000  # Wed 2026-12-23 10:00 UTC; December has 31 days

    def info(self, **changes):
        return {"data": {"label": "sk-or-v1-abc...123", "limit": None, "limit_reset": None, "limit_remaining": None,
                         "usage": 40.0, "usage_daily": 0.5, "usage_weekly": 3.0, "usage_monthly": 6.2,
                         "byok_usage": 9, "byok_usage_daily": 9, "byok_usage_weekly": 9, "byok_usage_monthly": 9,
                         "include_byok_in_limit": False, "is_management_key": False, **changes}}

    def read(self, cfg=None, **changes):
        with mock.patch.object(c, "http_json", return_value=self.info(**changes)) as h, \
                mock.patch.object(c.time, "time", return_value=self.NOW):
            s = c.openrouter({"openrouter_key": self.KEY, **(cfg or {})})
        self.assertEqual(h.call_args.kwargs["headers"]["Authorization"], f"Bearer {self.KEY}")
        check_contract(self, {"version": 2, "updated": 1, "services": [s], "errors": {}})
        self.assertNotIn("sk-or", json.dumps(s))
        return [(w["id"], w["used_percent"], w["spent_usd"], w["limit_usd"]) for w in s["windows"]], s

    def test_off_without_a_key(self):
        self.assertIsNone(c.openrouter({}))

    def test_no_limit_gives_amounts_only(self):
        rows, s = self.read()
        self.assertEqual(rows, [("1d", None, 0.5, None), ("mo", None, 6.2, None)])
        self.assertEqual([iso(w["resets_at"]) for w in s["windows"]],
                         ["2026-12-24T00:00:00Z", "2027-01-01T00:00:00Z"])

    def test_own_budget_fills_both_bars_and_beats_the_key_limit(self):
        rows, _ = self.read({"openrouter_monthly_budget": 31.0}, limit=5, limit_reset="daily")
        self.assertEqual(rows, [("1d", 50.0, 0.5, 1.0), ("mo", 20.0, 6.2, 31.0)])

    def test_key_limits(self):
        self.assertEqual(self.read(limit=62, limit_reset="monthly")[0],
                         [("1d", 25.0, 0.5, 2.0), ("mo", 10.0, 6.2, 62.0)])
        self.assertEqual(self.read(limit=2, limit_reset="daily")[0],
                         [("1d", 25.0, 0.5, 2.0), ("mo", None, 6.2, None)])
        rows, s = self.read(limit=6, limit_reset="weekly")
        self.assertEqual(rows, [("7d", 50.0, 3.0, 6.0), ("mo", None, 6.2, None)])
        self.assertEqual(iso(s["windows"][0]["resets_at"]), "2026-12-28T00:00:00Z")  # Monday
        self.assertEqual(self.read(limit=50, limit_reset=None)[0],
                         [("all", 80.0, 40.0, 50.0), ("mo", None, 6.2, None)])
        self.assertEqual(self.read(limit=0, limit_reset=None)[0][0], ("all", 100.0, 40.0, 0.0))

    def test_byok_counts_only_when_the_key_counts_it(self):
        self.assertEqual(self.read(include_byok_in_limit=True)[0][1], ("mo", None, 15.2, None))

    def test_a_mangled_key_is_never_printed_or_uploaded(self):
        err = io.StringIO()
        with redirect_stderr(err):
            p = c.collect({"openrouter_key": self.KEY + "\nx"})
        self.assertEqual(p["errors"], {"openrouter": "parse"})
        self.assertNotIn("SECRET", err.getvalue() + json.dumps(p))

    def setup_with(self, key, budget, http):
        out = io.StringIO()
        with mock.patch.object(c, "interactive", lambda: True), mock.patch.object(c, "http_json", http), \
                mock.patch.object(c.getpass, "getpass", return_value=key), \
                mock.patch("builtins.input", side_effect=budget), \
                mock.patch.object(sys, "argv", ["ai-usage-tiles", "--openrouter"]), redirect_stdout(out):
            c.main()
        return c.load_config(), out.getvalue()

    def test_setup_saves_key_and_budget_and_can_change_only_the_budget(self):
        c.save_config({"gist_id": "abc"})
        ok = lambda *a, **k: self.info()
        cfg, out = self.setup_with(self.KEY, ["lots", "20"], ok)
        self.assertEqual(cfg, {"gist_id": "abc", "openrouter_key": self.KEY, "openrouter_monthly_budget": 20.0})
        self.assertNotIn("SECRET", out)
        self.assertEqual(self.setup_with("", ["12,50"], ok)[0]["openrouter_monthly_budget"], 12.5)
        self.assertEqual(self.setup_with("", [""], ok)[0]["openrouter_monthly_budget"], 12.5)
        self.assertNotIn("openrouter_monthly_budget", self.setup_with("", ["0"], ok)[0])
        with redirect_stdout(io.StringIO()):
            c.remove_openrouter()
        self.assertEqual(c.load_config(), {"gist_id": "abc"})

    def test_rejected_key_changes_nothing(self):
        c.save_config({"gist_id": "abc"})

        def refuse(*a, **k):
            raise urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
        with self.assertRaises(SystemExit) as e:
            self.setup_with(self.KEY, [], refuse)
        self.assertNotIn("SECRET", str(e.exception.code))
        self.assertEqual(c.load_config(), {"gist_id": "abc"})

    def test_setup_refuses_to_run_without_a_person(self):
        with self.assertRaises(SystemExit):
            c.setup_openrouter()


class Collect(Sandbox):
    def test_one_broken_source_does_not_hide_others(self):
        good = c.make_service("codex", "Codex", "logs", [c.make_window(5 * H, 10, None)])
        with mock.patch.object(c, "COLLECTORS", (("claude", lambda cfg: 1 / 0), ("codex", lambda cfg: good))), \
             redirect_stderr(io.StringIO()):
            p = c.collect({})
        self.assertEqual([s["id"] for s in p["services"]], ["codex"])
        self.assertEqual(p["errors"]["claude"], "ZeroDivisionError")
        check_contract(self, p)

    def test_errors_never_upload_local_paths(self):
        def broken(cfg):
            raise OSError(13, "Permission denied", "/home/alice/.codex/sessions/x.jsonl")
        with mock.patch.object(c, "COLLECTORS", (("codex", broken),)), redirect_stderr(io.StringIO()):
            p = c.collect({})
        self.assertEqual(p["errors"], {"codex": "file"})

    def test_empty_machine_uploads_nothing_fake(self):
        p = c.collect({})
        self.assertEqual(p["services"], [])
        check_contract(self, p)


class FakeGitHub:
    """Stands in for api.github.com/gists; records what would be uploaded."""

    def __init__(self, missing=()):
        self.gists, self.calls, self.missing = {}, [], set(missing)

    def __call__(self, url, method="GET", headers=None, body=None, timeout=20):
        self.calls.append((method, url, headers))
        if method == "POST" and url.endswith("/gists"):
            gid = f"{len(self.gists) + 1:032x}"
            self.gists[gid] = body
            return {"id": gid}
        gid = url.rsplit("/", 1)[1]
        if method == "PATCH" and gid in self.gists and gid not in self.missing:
            self.gists[gid]["files"].update(body["files"])
            return {"id": gid}
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)


class Upload(Sandbox):
    def run_main(self, *args, gh=None, token="tok"):
        gh = gh or FakeGitHub()
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["ai-usage-tiles", *args]), \
             mock.patch.object(c, "github_token", lambda cfg: token), \
             mock.patch.object(c, "http_json", gh), redirect_stdout(out), redirect_stderr(io.StringIO()):
            c.main()
        return gh, out.getvalue()

    def test_setup_creates_secret_gist_and_prints_pairing_link(self):
        gh, out = self.run_main("--setup")
        (gid, body), = gh.gists.items()
        self.assertIs(body["public"], False)
        check_contract(self, json.loads(body["files"]["usage.json"]["content"]))
        self.assertEqual(gh.calls[0][2]["Authorization"], "Bearer tok")
        self.assertIn(f"pair.html#{gid}", out)
        with open(c.CONFIG_PATH) as f:
            self.assertEqual(json.load(f)["gist_id"], gid)
        if os.name == "posix":
            self.assertEqual(os.stat(c.CONFIG_PATH).st_mode & 0o777, 0o600)

    def test_timer_run_updates_same_gist(self):
        gh, _ = self.run_main("--setup")
        self.run_main(gh=gh)
        self.assertEqual(len(gh.gists), 1)
        self.assertEqual([m for m, _, _ in gh.calls], ["POST", "PATCH"])

    def test_deleted_gist_is_recreated(self):
        gh, _ = self.run_main("--setup")
        gh.missing.update(gh.gists)
        self.run_main(gh=gh)
        self.assertEqual(len(gh.gists), 2)

    def test_upload_holds_no_secrets(self):
        os.makedirs(os.path.dirname(c.CONFIG_PATH))
        with open(c.CONFIG_PATH, "w") as f:
            json.dump({"github_token": "ghp_SECRET", "grok_cookie": "sso=SECRET"}, f)
        with mock.patch.object(c, "grok", lambda cfg: None), \
             mock.patch.object(c, "COLLECTORS", (("claude", c.claude), ("codex", c.codex))):
            gh, _ = self.run_main("--setup")
        (body,) = gh.gists.values()
        self.assertNotIn("SECRET", json.dumps(body))

    def test_no_login_stops_with_help(self):
        with self.assertRaises(SystemExit) as e:
            self.run_main("--setup", token=None)
        self.assertIn("gh auth login", str(e.exception.code))

    def test_missing_gist_scope_explains_fix(self):
        def refuse(*a, **k):
            raise urllib.error.HTTPError("u", 403, "Forbidden", {}, None)
        with self.assertRaises(SystemExit) as e:
            self.run_main("--setup", gh=refuse)
        self.assertIn("gh auth refresh -s gist", str(e.exception.code))


class Pairing(Sandbox):
    def pair(self):
        out = io.StringIO()
        with redirect_stdout(out):
            c.show_pairing("abc123")
        return out.getvalue()

    def test_link_shown_when_page_is_online(self):
        self.assertIn("pair.html#abc123", self.pair())

    def test_dead_link_is_not_offered(self):
        with mock.patch.object(c, "link_missing", lambda url: True):
            out = self.pair()
        self.assertIn("Gist ID: abc123", out)
        self.assertNotIn("pair.html", out)

    def test_apk_url_follows_the_pairing_page(self):
        with mock.patch.object(c, "PAIR_PAGE", "https://me.github.io/fork/pair.html"):
            self.assertEqual(c.apk_url(), "https://github.com/me/fork/releases/latest/download/ai-usage-tiles.apk")
        with mock.patch.object(c, "PAIR_PAGE", "https://example.com/pair.html"):
            self.assertIsNone(c.apk_url())


class LinkMissing(unittest.TestCase):
    def check(self, error):
        with mock.patch.object(c.urllib.request, "urlopen", side_effect=error):
            return c.link_missing("https://example.com/x")

    def test_only_a_missing_page_counts(self):
        self.assertTrue(self.check(urllib.error.HTTPError("u", 404, "Not Found", {}, None)))
        self.assertFalse(self.check(urllib.error.HTTPError("u", 503, "Busy", {}, None)))
        self.assertFalse(self.check(urllib.error.URLError("offline")))


class Doctor(Sandbox):
    schedules = ["AI Usage Tiles"]

    def run_doctor(self, oauth=None, api=None, private=False):
        os.makedirs(os.path.join(self.home, ".claude"))
        if oauth:
            with open(os.path.join(self.home, ".claude", ".credentials.json"), "w") as f:
                json.dump({"claudeAiOauth": oauth}, f)

        def http(url, *a, **k):
            if "anthropic" in url:
                if api is None:
                    raise urllib.error.URLError("down")
                return api
            usage = json.dumps({"updated": time.time(), "services": []})
            return {"files": {c.GIST_FILE: {"content": usage}}}

        user = mock.MagicMock()
        user.__enter__.return_value = mock.Mock(read=lambda: b'{"login": "me"}', headers={"X-OAuth-Scopes": "gist"})
        out = io.StringIO()
        with mock.patch.object(c, "http_json", http), \
                mock.patch.object(c, "github_token", lambda cfg: "tok"), \
                mock.patch.object(c, "scheduler_status", lambda: ("ok", "Scheduler", "x", "")), \
                mock.patch.object(c, "collector_schedules", lambda: self.schedules), \
                mock.patch.object(c, "private_app_copy", lambda p: private), \
                mock.patch.object(c.urllib.request, "urlopen", return_value=user), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = c.doctor({"gist_id": "abc"})
        return code, out.getvalue()

    def test_exact_numbers_are_all_good(self):
        api = {"five_hour": {"utilization": 34, "resets_at": iso(time.time() + H)}}
        code, out = self.run_doctor({"accessToken": "t"}, api)
        self.assertEqual(code, 0)
        self.assertIn("all good", out)

    def test_estimate_is_not_all_good(self):
        code, out = self.run_doctor()
        self.assertEqual(code, 0)  # it works, so it must not block the install
        self.assertNotIn("all good", out)
        self.assertIn("only an estimate", out)
        self.assertIn("claude auth login", out)

    def test_expired_login_is_named(self):
        _, out = self.run_doctor({"accessToken": "t", "expiresAt": (time.time() - 60) * 1000})
        self.assertIn("saved login expired", out)

    def test_duplicate_schedules_fail(self):
        self.schedules = ["AI Usage Tiles", "My usage task"]
        code, out = self.run_doctor()
        self.assertEqual(code, 1)
        self.assertIn("[FAIL] Duplicates: 2 schedules", out)

    def test_private_app_copy_fails(self):
        code, out = self.run_doctor(private=True)
        self.assertEqual(code, 1)
        self.assertIn("[FAIL] Install location", out)


class OneInstall(Sandbox):
    def test_windows_config_moves_next_to_the_script_once(self):
        old = os.path.join(self.home, "old", "config.json")
        new = os.path.join(self.home, "Local", "ai-usage-tiles", "config.json")
        os.makedirs(os.path.dirname(old))
        with open(old, "w") as f:
            json.dump({"gist_id": "abc"}, f)
        with mock.patch.object(c, "LEGACY_CONFIG_PATH", old), mock.patch.object(c, "CONFIG_PATH", new):
            self.assertEqual(c.load_config(), {"gist_id": "abc"})
            self.assertFalse(os.path.exists(old))
            self.assertEqual(c.load_config(), {"gist_id": "abc"})

    def test_only_one_run_at_a_time(self):
        first = c.run_lock()
        self.assertTrue(first)
        self.assertIsNone(c.run_lock())
        os.remove(first)
        self.assertTrue(c.run_lock())

    def test_stale_lock_is_taken_over(self):
        lock = c.run_lock()
        old = time.time() - c.LOCK_STALE_SECONDS - 5
        os.utime(lock, (old, old))
        self.assertEqual(c.run_lock(), lock)

    def test_locked_run_uploads_nothing(self):
        c.run_lock()
        with mock.patch.object(sys, "argv", ["ai-usage-tiles"]), \
                mock.patch.object(c, "upload_and_report", side_effect=AssertionError("must not upload")), \
                redirect_stderr(io.StringIO()):
            c.main()

    def test_windows_task_list_finds_every_copy(self):
        csv_out = ('"HostName","TaskName","Next Run Time","Status","Logon Mode","Last Run Time","Last Result",'
                   '"Author","Task To Run"\n'
                   '"PC","\\AI Usage Tiles","x","Ready","I","x","0","me","C:\\Py\\pythonw.exe C:\\a\\ai_usage_collector.py"\n'
                   '"PC","\\AI Usage Tiles","x","Ready","I","x","0","me","C:\\Py\\pythonw.exe C:\\a\\ai_usage_collector.py"\n'
                   '"PC","\\Usage copy","x","Ready","I","x","0","me","wscript.exe C:\\L\\ai-usage-tiles\\run-hidden.vbs"\n'
                   '"PC","\\Other","x","Ready","I","x","0","me","notepad.exe"\n')
        with mock.patch.object(c.sys, "platform", "win32"), \
                mock.patch.object(c, "run_hidden", lambda cmd, timeout: mock.Mock(returncode=0, stdout=csv_out)):
            self.assertEqual(c.collector_schedules(), ["AI Usage Tiles", "Usage copy"])


class PrivateAppCopy(unittest.TestCase):
    def check(self, real):
        with mock.patch.object(c.os.path, "realpath", return_value=real):
            return c.private_app_copy("x")

    def test_detects_redirected_folder(self):
        base = "C:\\Users\\me\\AppData\\Local\\"
        self.assertTrue(self.check(base + "Packages\\Claude_abc\\LocalCache\\Local\\ai-usage-tiles\\c.py"))
        self.assertFalse(self.check(base + "ai-usage-tiles\\c.py"))
        self.assertFalse(self.check("/home/me/.local/share/ai-usage-tiles/c.py"))


class NoVisibleWindows(unittest.TestCase):
    """Windows: the 5-min task must never flash a console (gh, schtasks, python.exe)."""

    def test_gh_is_started_without_a_window(self):
        flags = {"creationflags": 0x08000000}
        with mock.patch.object(c, "NO_WINDOW", flags), \
                mock.patch.object(c.shutil, "which", return_value="gh"), \
                mock.patch.object(c.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="tok\n")
            self.assertEqual(c.github_token({}), "tok")
        self.assertEqual(run.call_args.kwargs.get("creationflags"), 0x08000000)
        self.assertEqual(run.call_args.kwargs.get("stdin"), c.subprocess.DEVNULL)

    def test_no_window_flag_only_on_windows(self):
        self.assertEqual(bool(c.NO_WINDOW), sys.platform == "win32")

    def test_hidden_task_command(self):
        xml = "<Exec><Command>{}</Command><Arguments>x</Arguments></Exec>"
        self.assertTrue(c.hidden_task_command(xml.format(r"C:\Py312\pythonw.exe")))
        self.assertTrue(c.hidden_task_command(xml.format(r'"C:\Windows\System32\WScript.exe"')))
        self.assertFalse(c.hidden_task_command(xml.format(r"C:\Py312\python.exe")))
        self.assertFalse(c.hidden_task_command(xml.format("py.exe")))
        self.assertFalse(c.hidden_task_command("<Task/>"))


if __name__ == "__main__":
    unittest.main()
