"""calendar_events (ha flow 1879fef2, 2026-12-14): Ember reads the family calendars through ONE read-only function with a
FIXED allowlist. These checks pin the privacy contract in the YAML; the behaviour was checked live against HA by
rendering the function's own templates (ha scratch/voice-quality/calendar-expose-2026-12-14/try_function.py).
Run: python3 homeassistant/tools/test_calendar_events.py"""
import re
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
FUNCS = yaml.safe_load((ROOT / "functions/ember-functions.yaml").read_text())
FN = next(f for f in FUNCS if f["spec"]["name"] == "calendar_events")
SEQ = FN["function"]["sequence"]
CALS_TPL = SEQ[0]["variables"]["cals"]
RESULT_TPL = SEQ[2]["variables"]["_function_result"]
FAMILY = {"calendar.jeffrey_pine_hein", "calendar.work", "calendar.jphein_consulting", "calendar.luna_s_schedule",
          "calendar.cassandraleeclark_gmail_com", "calendar.work_2", "calendar.dada_s_work",
          "calendar.oma_s_availability", "calendar.shawna_personal", "calendar.julia_juliakelliher_com",
          "calendar.glenn"}


class CalendarEventsContract(unittest.TestCase):
    def test_allowlist_is_exactly_the_family(self):
        self.assertEqual(set(re.findall(r"calendar\.[a-z0-9_]+", CALS_TPL)), FAMILY)

    def test_never_izzi_or_non_family(self):
        text = yaml.safe_dump(FN)
        for banned in ("izzi", "holiday", "techempower", "phases_of_the_moon", "working_location"):
            self.assertNotIn(banned, text.lower(), banned)

    def test_enum_matches_the_map(self):
        enum = set(FN["spec"]["parameters"]["properties"]["whose"]["enum"])
        keys = set(re.findall(r"'([a-z_]+)': \[", CALS_TPL))
        self.assertEqual(enum - {"family"}, keys)
        self.assertIn("family", enum)

    def test_cassandra_work_is_always_busy(self):
        self.assertIn("'cassandra_work': ['calendar.work_2']", CALS_TPL)
        self.assertRegex(RESULT_TPL, r"busy = c == 'calendar\.work_2' or")
        self.assertIn("'busy' if busy else", RESULT_TPL)

    def test_titles_and_times_only(self):
        for field in ("description", "location", "attendee"):
            self.assertNotIn(field, RESULT_TPL)

    def test_empty_and_failure_are_explicit(self):
        self.assertIn("nothing_on=true", RESULT_TPL)
        self.assertIn("error=calendar read failed", RESULT_TPL)

    def test_read_only(self):
        actions = [s.get("action") for s in SEQ if isinstance(s, dict) and "action" in s]
        actions += [t.get("action") for s in SEQ if isinstance(s, dict) for t in s.get("then", [])]
        self.assertEqual([a for a in actions if a], ["calendar.get_events"])

    def test_prompt_routes_schedule_questions_to_it(self):
        prompt = (ROOT / "prompts/ember-system.md.j2").read_text()
        self.assertIn("calendar_events FIRST, every time", prompt)


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
