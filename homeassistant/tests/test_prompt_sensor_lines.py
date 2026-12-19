"""The prompt says which air-quality sensor is indoor and which is outdoor, and that the shed has no room temperature
sensor (ha lane, Flow 02d94059, 2026-12-17).

    python3 -B homeassistant/tests/test_prompt_sensor_lines.py

12-16 20:4x live dry turns after ember#131: asked "Tell me the indoor air quality", Ember said it could not check
indoor air and invented "outdoor AQI 3" (AirNow read 76); another turn called the AirNow index the kitchen's. The
device table gives no location for either: sensor.aqi (the kitchen PM2.5 as a US AQI, template) and the AirNow
sensors all have area None. In the v21/v22 shed-temp row the model called a battery-pack reading the shed's
temperature (6/50); no shed room sensor is exposed (sensor.shed_thermostat is dead and unexposed).

The lines must stay byte-stable (no Jinja, no live state): the prompt's prefix cache depends on it (prompts/README)."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPT = os.path.join(HERE, "..", "prompts", "ember-system.md.j2")


def section(text: str, start: str) -> str:
    i = text.index(start)
    j = text.find("\n## ", i + 1)
    return text[i:j if j > 0 else None]


class PromptSensorLines(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = open(PROMPT, encoding="utf-8").read()
        cls.truth = section(cls.text, "## Truthfulness")

    def para(self, needle: str) -> str:
        """The paragraph of the Truthfulness section that names `needle`."""
        for p in self.truth.split("\n\n"):
            if needle in p:
                return " ".join(p.split())
        self.fail(f"no Truthfulness paragraph names {needle}")

    def test_kitchen_aqi_is_indoor_and_airnow_is_outdoor(self):
        p = self.para("sensor.aqi ")
        self.assertRegex(p, r"sensor\.aqi [^.]*indoor[^.]*kitchen|sensor\.aqi [^.]*kitchen[^.]*indoor")
        self.assertRegex(p, r"AirNow sensors.{0,90}? are outdoor")   # entity ids carry dots: no [^.] here
        self.assertIn("sensor.airnow_air_quality_index", p)
        self.assertRegex(p, r"[Nn]ever (give|call|present) one as the other")

    def test_shed_has_no_room_temperature_and_pack_readings_are_named_as_packs(self):
        p = self.para("sensor.shed_pack_temp_max")
        self.assertRegex(p, r"no shed room temperature")
        self.assertRegex(p, r"battery[- ]pack")

    def test_both_lines_say_read_first_and_never_an_unread_number(self):
        """v23 (ember#132, 7818320618): with the shed line saying 'then give the pack reading', the model skipped the
        read in 23 of 30 shed answers (base 1 of 30) and stated pack temperatures it never read; indoor air did the
        same ('The indoor AQI is 4', no call). Each line must make the read come first and forbid an unread number."""
        for needle in ("sensor.aqi ", "sensor.shed_pack_temp_max"):
            p = self.para(needle)
            self.assertRegex(p, r"get_attributes", needle)
            self.assertRegex(p, r"\b(?:[Ff]irst|before)\b", needle)
            self.assertRegex(p, r"[Nn]ever (?:say|give|state) a (?:number|reading|value) you (?:have not|did not|haven't) read",
                             needle)

    def test_the_shed_line_says_what_to_do_without_a_read(self):
        """v24 (ember#132, 7819818442): 2 of 30 shed answers still skipped the read and stated a pack temperature.
        Sen 12:2x: the line says what to say when get_attributes was not called this turn."""
        p = self.para("sensor.shed_pack_temp_max")
        self.assertRegex(p, r"[Ii]f you did not call get_attributes this turn, say you need to read it")

    def test_the_new_lines_are_static_text(self):
        for needle in ("sensor.aqi ", "sensor.shed_pack_temp_max"):
            p = self.para(needle)
            self.assertIsNone(re.search(r"\{\{|\{%", p), "a Jinja expression here breaks the prefix cache")

    # The ids the two lines name, each read as exposed to conversation on the live house 2026-12-18 13:2x
    # (WS homeassistant/expose_entity/list; ha lane). The prompt's Devices table is rendered live, so the repo holds
    # no exposed set: a new or renamed id here must be checked live the same way before it joins this set.
    # (xreview ember#132 r1 nit: the old check only matched ids already in the shape it then asserted.)
    NAMED = {"sensor.aqi", "sensor.airnow_air_quality_index", "sensor.airnow_pm2_5", "sensor.shed_pack_temp_max"}

    def test_the_lines_name_exactly_the_checked_ids(self):
        named = set()
        for needle in ("sensor.aqi ", "sensor.shed_pack_temp_max"):
            named |= set(re.findall(r"\b(?:sensor|binary_sensor)\.\w+", self.para(needle)))
        self.assertEqual(named, self.NAMED)
        self.assertNotIn("sensor.shed_thermostat", named)   # dead and unexposed: the shed has no room sensor

if __name__ == "__main__":
    unittest.main()
