"""Deploy-order guards (Sen 16:10 on 12-14, after the 16:07 half-deploy: ember-toolkit's ssh to ha.lan failed on host-key
verification mid-deploy, and a prompt deploy run right after it went live naming calendar_events ~3 min before that
function existed). These run deploy() itself with HA and ssh faked.
Run: python3 homeassistant/tools/test_deploy_guards.py"""
import contextlib
import importlib.util
import io
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


toolkit = load("ember-toolkit")
prompt = load("ember-prompt")

LIVE_FUNCS = """
- spec: {name: execute_services}
  function: {type: native}
- spec: {name: weather_now}
  function: {type: script}
"""
REPO_FUNCS = LIVE_FUNCS + """
- spec: {name: calendar_events}
  function: {type: script}
"""


class ToolkitSshPreflight(unittest.TestCase):
    def test_failed_ssh_stops_before_anything_is_written(self):
        order = []
        real = (toolkit.push_skills, toolkit.live_subentry, toolkit.repo_functions)
        toolkit.push_skills = lambda *a, **k: order.append("push_skills")
        toolkit.live_subentry = lambda *a, **k: order.append("live_subentry")
        toolkit.repo_functions = lambda: order.append("repo_functions") or LIVE_FUNCS
        real_run = subprocess.run
        subprocess.run = lambda argv, **k: subprocess.CompletedProcess(argv, 255, "", "Host key verification failed.")
        try:
            with self.assertRaises(SystemExit) as c, contextlib.redirect_stdout(io.StringIO()):
                toolkit.deploy(dry=False)
        finally:
            subprocess.run = real_run
            toolkit.push_skills, toolkit.live_subentry, toolkit.repo_functions = real
        self.assertIn("refusing to deploy: ssh", str(c.exception))
        self.assertEqual(order, [])

    def test_preflight_uses_batchmode_and_a_timeout(self):
        seen = []
        toolkit.ssh_preflight(run=lambda argv, **k: seen.append((argv, k)) or subprocess.CompletedProcess(argv, 0, "", ""))
        argv, kw = seen[0]
        self.assertEqual(argv[:5], ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"])
        self.assertEqual(argv[-1], "true")
        self.assertEqual(kw.get("timeout"), 30)

    def test_dry_run_preflights_too(self):
        real = (toolkit.repo_functions, toolkit.push_skills)
        toolkit.repo_functions = lambda: (_ for _ in ()).throw(AssertionError("must not get here"))
        real_run = subprocess.run
        subprocess.run = lambda argv, **k: subprocess.CompletedProcess(argv, 255, "", "")
        try:
            with self.assertRaises(SystemExit) as c:
                toolkit.deploy(dry=True)
        finally:
            subprocess.run = real_run
            toolkit.repo_functions, toolkit.push_skills = real
        self.assertIn("refusing to deploy: ssh", str(c.exception))

    def test_later_ssh_failure_stops_before_submit(self):
        submitted = []
        real = (toolkit.repo_functions, toolkit.repo_skills, toolkit.live_subentry, toolkit.api)
        toolkit.repo_functions = lambda: LIVE_FUNCS
        toolkit.repo_skills = lambda: [HERE.parent / "skills" / "slack"]
        toolkit.live_subentry = lambda *a, **k: submitted.append("live_subentry")
        toolkit.api = lambda *a, **k: submitted.append("api")
        real_run = subprocess.run

        def run(argv, **k):
            if argv[-1] == "true":                               # the preflight passes
                return subprocess.CompletedProcess(argv, 0, "", "")
            raise subprocess.CalledProcessError(255, argv)        # the first real write fails
        subprocess.run = run
        try:
            with self.assertRaises(subprocess.CalledProcessError), contextlib.redirect_stdout(io.StringIO()):
                toolkit.deploy(dry=False)
        finally:
            subprocess.run = real_run
            toolkit.repo_functions, toolkit.repo_skills, toolkit.live_subentry, toolkit.api = real
        self.assertEqual(submitted, [])

    def test_preflight_exception_is_a_refusal_not_a_traceback(self):
        def boom(argv, **k):
            raise subprocess.TimeoutExpired(argv, 30)
        with self.assertRaises(SystemExit):
            toolkit.ssh_preflight(run=boom)


class PromptNamesOnlyLiveTools(unittest.TestCase):
    def test_missing_tools(self):
        p = "- Schedules: call calendar_events FIRST. Weather: weather_now."
        self.assertEqual(prompt.missing_tools(p, LIVE_FUNCS, REPO_FUNCS), ["calendar_events"])
        self.assertEqual(prompt.missing_tools(p, REPO_FUNCS, REPO_FUNCS), [])
        self.assertEqual(prompt.missing_tools("no tools here", LIVE_FUNCS, REPO_FUNCS), [])
        self.assertEqual(prompt.missing_tools("my_calendar_events_x", LIVE_FUNCS, REPO_FUNCS), [])  # whole words
        self.assertEqual(prompt.missing_tools("écalendar_events", LIVE_FUNCS, REPO_FUNCS), [])     # Unicode \\w
        self.assertEqual(prompt.missing_tools("(calendar_events).", LIVE_FUNCS, REPO_FUNCS), ["calendar_events"])

    def test_malformed_or_wrong_shaped_inventories_fail_closed(self):
        for bad in ("not: [valid", "{a: 1}", "just a string", "42", "[]", "- {spec: {}}\n", "- 7\n"):
            with self.assertRaises(ValueError, msg=bad):
                prompt.missing_tools("call calendar_events", bad, REPO_FUNCS)
            with self.assertRaises(ValueError, msg=bad):
                prompt.missing_tools("call calendar_events", LIVE_FUNCS, bad)

    def _deploy_with(self, repo_text, live_funcs=LIVE_FUNCS, new_prompt="- call calendar_events FIRST."):
        aborted, submitted = [], []
        real = (prompt.live_subentry, prompt.abort_flow, prompt.api, prompt.FUNCTIONS_FILE)
        prompt.live_subentry = lambda: {"flow_id": "f1", "fields": ["prompt", "functions"],
                                        "data": {"prompt": "old", "functions": live_funcs}}
        prompt.abort_flow = lambda fid: aborted.append(fid)
        prompt.api = lambda *a, **k: submitted.append(a) or {}
        tmp = HERE / "_repo_funcs_test.yaml"
        if repo_text is None:
            prompt.FUNCTIONS_FILE = HERE / "_does_not_exist.yaml"
        else:
            tmp.write_text(repo_text)
            prompt.FUNCTIONS_FILE = tmp
        try:
            with self.assertRaises(SystemExit) as c:
                prompt.deploy(new_prompt)
        finally:
            prompt.live_subentry, prompt.abort_flow, prompt.api, prompt.FUNCTIONS_FILE = real
            tmp.unlink(missing_ok=True)
        return str(c.exception), aborted, submitted

    def test_missing_repo_file_refuses_and_aborts(self):
        msg, aborted, submitted = self._deploy_with(None)
        self.assertIn("cannot check the tools", msg)
        self.assertEqual((aborted, submitted), (["f1"], []))

    def test_missing_or_empty_live_functions_refuse_and_abort(self):
        for live in (None, "", []):
            msg, aborted, submitted = self._deploy_with(REPO_FUNCS, live_funcs=live)
            self.assertIn("no `functions` in the live payload", msg)
            self.assertEqual((aborted, submitted), (["f1"], []), live)

    def test_malformed_repo_file_refuses_and_aborts(self):
        msg, aborted, submitted = self._deploy_with("not: [valid")
        self.assertIn("cannot check the tools", msg)
        self.assertEqual((aborted, submitted), (["f1"], []))

    def test_deploy_refuses_a_prompt_naming_an_undeployed_tool(self):
        aborted, submitted = [], []
        real = (prompt.live_subentry, prompt.abort_flow, prompt.api, prompt.FUNCTIONS_FILE)
        prompt.live_subentry = lambda: {"flow_id": "f1", "fields": ["prompt", "functions"],
                                        "data": {"prompt": "old", "functions": LIVE_FUNCS}}
        prompt.abort_flow = lambda fid: aborted.append(fid)
        prompt.api = lambda *a, **k: submitted.append(a) or {}
        tmp = HERE / "_repo_funcs_test.yaml"
        tmp.write_text(REPO_FUNCS)
        prompt.FUNCTIONS_FILE = tmp
        try:
            with self.assertRaises(SystemExit) as c:
                prompt.deploy("- call calendar_events FIRST, every time.")
        finally:
            prompt.live_subentry, prompt.abort_flow, prompt.api, prompt.FUNCTIONS_FILE = real
            tmp.unlink()
        self.assertIn("not live yet: ['calendar_events']", str(c.exception))
        self.assertEqual(aborted, ["f1"])
        self.assertEqual(submitted, [])


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
