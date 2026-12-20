"""ember-prompt.py --deploy: the read-back after a successful save must wait out the entry's reload (TOOLING-FRICTION
b1abb7b, ha lane 12-19 09:27: the save worked, the read-back hit 'entry_not_loaded' while the entry re-set-up, and
the tool exited 1 as if the deploy had failed). Runs deploy() with HA faked.
Run: python3 homeassistant/tools/test_prompt_readback.py"""
import contextlib
import importlib.util
import io
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("ember_prompt", HERE / "ember-prompt.py")
prompt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prompt)

FUNCS = "- spec: {name: execute_services}\n  function: {type: native}\n"


class FakeHA:
    """Opening a reconfigure flow returns `aborts` (a list of reasons) one by one, then a form carrying `stored`."""
    def __init__(self, aborts_after_save, strip=False):
        self.strip = strip   # HA stores the prompt without its trailing newline (live 12-19: the only repo/live diff)
        self.saved = None
        self.stored = "OLD PROMPT"
        self.aborts = list(aborts_after_save)
        self.opens = 0

    def api(self, method, path, body=None):
        if path.endswith("/subentries/flow") and method == "POST":
            self.opens += 1
            if self.saved is not None and self.aborts:
                return {"type": "abort", "reason": self.aborts.pop(0)}
            return {"type": "form", "flow_id": f"f{self.opens}",
                    "data_schema": [{"name": "prompt", "description": {"suggested_value": self.stored}},
                                    {"name": "functions", "description": {"suggested_value": FUNCS}}]}
        if "/subentries/flow/" in path and method == "POST":
            self.saved = body["prompt"]
            self.stored = body["prompt"].rstrip() if self.strip else body["prompt"]
            return {"type": "abort", "reason": "reconfigure_successful"}
        raise AssertionError(path)


def run(fake, new="NEW PROMPT"):
    real = (prompt.api, prompt.abort_flow, prompt.FUNCTIONS_FILE, prompt.time_sleep)
    slept = []
    prompt.api, prompt.abort_flow = fake.api, (lambda fid: None)
    prompt.time_sleep = slept.append

    class F:
        @staticmethod
        def read_text():
            return FUNCS
    prompt.FUNCTIONS_FILE = F
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            prompt.deploy(new)
        return 0, out.getvalue(), slept
    except SystemExit as e:
        return e.code, out.getvalue(), slept
    finally:
        prompt.api, prompt.abort_flow, prompt.FUNCTIONS_FILE, prompt.time_sleep = real


class ReadBack(unittest.TestCase):
    def test_reload_in_progress_is_waited_out(self):
        code, out, slept = run(FakeHA(["entry_not_loaded", "entry_not_loaded"]))
        self.assertIn(code, (0, None), out)
        self.assertIn("verified", out)
        self.assertEqual(len(slept), 2)

    def test_no_wait_when_the_entry_is_already_back(self):
        code, out, slept = run(FakeHA([]))
        self.assertIn(code, (0, None), out)
        self.assertEqual(slept, [])

    def test_a_reload_that_never_ends_is_not_proven_not_failed(self):
        code, out, slept = run(FakeHA(["entry_not_loaded"] * 100))
        self.assertIsInstance(code, str)
        self.assertIn("SAVED but not verified", code)
        self.assertLessEqual(sum(slept), 60)

    def test_ha_dropping_the_trailing_newline_is_not_a_failed_verify(self):
        code, out, slept = run(FakeHA([], strip=True), new="NEW PROMPT\n")
        self.assertIn(code, (0, None), (code, out))
        self.assertIn("verified", out)

    def test_a_real_difference_still_fails_the_verify(self):
        class Wrong(FakeHA):
            def api(self, method, path, body=None):
                r = super().api(method, path, body)
                if self.saved is not None:
                    self.stored = "SOMETHING ELSE"
                return r
        code, out, slept = run(Wrong([]))
        self.assertIsInstance(code, str)
        self.assertIn("VERIFY FAILED", code)

    def test_another_abort_is_not_retried(self):
        code, out, slept = run(FakeHA(["unknown_entry"]))
        self.assertIsInstance(code, str)
        self.assertEqual(slept, [])
        self.assertIn("unknown_entry", code)


if __name__ == "__main__":
    unittest.main()
