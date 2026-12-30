"""Exercise real subprocess boundaries without launching Codex or contacting a service."""

import hashlib
import json
import os
from pathlib import Path
import queue
import sys
import tempfile
import unittest
from unittest.mock import patch

import cc_switch
import codex_auto_resume_gui as gui
from test_cc_switch import managed
from test_local_login import sample_login


# With Python as the executable, "codex exec resume ..." runs this temporary
# script named "exec" on all three platforms. Each child must see its peers
# before returning success, so serial launches cannot pass this test.
FAKE_EXEC = """
import hashlib, json, os, sys, time
from pathlib import Path

command, session, source = sys.argv[1:]
if (command, source) != ("resume", "-"):
    sys.exit(2)
home = Path(os.environ["CODEX_HOME"]).resolve()
if not home.is_relative_to(Path.cwd().parent):
    sys.exit(3)
login = json.loads((home / "auth.json").read_text())
record = dict(pid=os.getpid(), home=str(home), workspace=login["tokens"]["account_id"],
              digest=hashlib.sha256(login["tokens"]["access_token"].encode()).hexdigest(),
              message=sys.stdin.read(), overrides=[k for k in (
                  "CODEX_SQLITE_HOME", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN", "OPENAI_API_KEY",
                  "CODEX_THREAD_ID", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID", "OPENAI_BASE_URL"
              ) if k in os.environ])
with open(session + ".ready", "x") as output:
    json.dump(record, output)
deadline = time.monotonic() + 8
while len(list(Path.cwd().glob("*.ready"))) < 4:
    if time.monotonic() > deadline:
        sys.exit(4)
    time.sleep(.01)
"""


class ParallelAccountTests(unittest.TestCase):
    def test_three_switch_logins_and_four_sessions_run_concurrently(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            default = root / "default"
            project = root / "test project"
            default.mkdir()
            project.mkdir()
            (project / ".git").mkdir()
            (project / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
            (project / "exec").write_text(FAKE_EXEC, encoding="utf-8")
            active = default / "auth.json"
            unrelated = json.dumps(sample_login("unrelated", workspace="global"))
            active.write_text(unrelated)
            catalog = root / "codex_oauth_auth.json"
            stash = root / "codex-login-stash.json"
            names = ("alice", "bob", "carol")
            logins = {n: sample_login(n, workspace=n) for n in names}
            entries = {n: managed(logins[n], include_access=(n == "alice")) for n in names}
            catalog.write_text(json.dumps({"accounts": entries}))
            stash.write_text(json.dumps({"logins": {"saved": logins["bob"]}}))
            first = cc_switch.sync_accounts(default, catalog, active)
            self.assertEqual(len(first), 2)
            active.write_text(json.dumps(logins["carol"]))
            homes = cc_switch.sync_accounts(default, catalog, active)
            self.assertTrue(set(first).issubset(homes))
            self.assertEqual(len(homes), 3)
            active.write_text(unrelated)
            profiles = {a["chatgpt_account_id"]: a for a in (
                gui.login_info(default, Path(h) / "auth.json", h) for h in homes)}
            self.assertCountEqual(profiles, names)
            self.assertCountEqual(first, [profiles[n]["home"] for n in ("alice", "bob")])

            app = object.__new__(gui.CodexAutoResumeApp)
            app.lang = "en"
            app.cfg = {"account_homes": homes, "sync_cc_switch": True}
            inherited = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR") if key in os.environ}
            inherited.update(HOME=str(root), CODEX_HOME=str(default), CODEX_SQLITE_HOME=str(default),
                             CODEX_API_KEY="fake", CODEX_ACCESS_TOKEN="fake", OPENAI_API_KEY="fake",
                             CODEX_THREAD_ID="parent", OPENAI_ORG_ID="parent", OPENAI_PROJECT_ID="parent",
                             OPENAI_BASE_URL="https://example.invalid/", PYTHONUTF8="1")
            finished = queue.Queue()

            def dispatch(task):
                try:
                    app._run_task_worker(task)
                finally:
                    finished.put(task)

            jobs = {"a1": "alice", "a2": "alice", "b1": "bob", "c1": "carol"}
            tasks = []
            for session, name in jobs.items():
                account = profiles[name]
                tasks.append(gui.ScheduledTask(
                    session, account["email"], {"id": session, "cwd": str(project)},
                    "message " + session, 1000, 0, 5, home=account["home"], identity=gui.identity(account)))

            with patch.multiple(gui, CODEX_DIR=str(default), AUTH_JSON=str(active), CC_SWITCH_DIR=str(root),
                                OAUTH_ACCOUNTS_FILE=str(catalog),
                                find_codex_executable=lambda: sys.executable, system_tool_env=lambda: inherited,
                                send_desktop_notification=lambda *args: None):
                now = 999.99
                app.scheduler = gui.TaskScheduler(dispatch, clock=lambda: now)
                try:
                    for task in tasks:
                        app.scheduler.submit(task)
                    # A newer login appears while both Alice sessions are queued.
                    saved = Path(profiles["alice"]["home"]) / "auth.json"
                    old = logins["alice"]["tokens"]["access_token"]
                    logins["alice"] = sample_login("alice", workspace="alice", seconds=7200)
                    entries["alice"] = managed(logins["alice"], include_access=True)
                    catalog.write_text(json.dumps({"accounts": entries}))
                    original = {path: path.read_bytes() for path in (active, catalog, stash)}
                    self.assertEqual(json.loads(saved.read_text())["tokens"]["access_token"], old)
                    self.assertTrue(all(task.status == "waiting" for task in tasks))
                    now = 1000
                    self.assertCountEqual([finished.get(timeout=15) for _ in tasks], tasks)
                finally:
                    app.scheduler.close()

            self.assertEqual([t.status for t in tasks], ["done"] * 4)
            pids = set()
            for session, name in jobs.items():
                record = json.loads((project / (session + ".ready")).read_text())
                pids.add(record.pop("pid"))
                expected = logins[name]["tokens"]["access_token"]
                self.assertEqual(record, dict(home=profiles[name]["home"], workspace=name,
                                              digest=hashlib.sha256(expected.encode()).hexdigest(),
                                              message="message " + session, overrides=[]))
            self.assertEqual(len(pids), 4)
            self.assertEqual(inherited["CODEX_HOME"], str(default))
            self.assertEqual(inherited["CODEX_ACCESS_TOKEN"], "fake")
            for path, content in original.items():
                self.assertEqual(path.read_bytes(), content)
