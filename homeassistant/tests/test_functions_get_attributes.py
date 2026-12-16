"""get_attributes returns the entity's STATE as well as its attributes (ha lane, Flow 351fee5e, 2026-12-16).

    python3 -B homeassistant/tests/test_functions_get_attributes.py

Until 12-16 the template rendered `states[entity].attributes` only. The prompt's entity table has no state column, so
a plain sensor's reading (PM2.5, a temperature) was unreachable: "what is the air quality in the kitchen?" looped on
get_attributes to the 10-call cap and then spoke raw tool-call XML (4 of 8 runs through HA), or invented "PM2.5 12"
when the real value was 0.0. The tool's spec (name, description, parameters) is unchanged on purpose: the eval gate
measured exactly this template change. Rendered here with plain Jinja and a fake `states` like HA's: `states(x)`
is the state string ("unknown" when missing), `states[x]` the state object (None when missing)."""
import os
import unittest

import jinja2
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
FUNCS = os.path.join(HERE, "..", "functions", "ember-functions.yaml")


class _State:
    def __init__(self, state, attributes):
        self.state, self.attributes = state, attributes


class _States:
    def __init__(self, world):
        self.world = world

    def __call__(self, entity_id):
        s = self.world.get(entity_id)
        return s.state if s else "unknown"

    def __getitem__(self, entity_id):
        return self.world.get(entity_id)


WORLD = {
    "sensor.air_particulate_matter_2_5_m_concentration": _State("7.4", {"unit_of_measurement": "µg/m³"}),
    "sensor.aqi": _State("31", {"device_class": "aqi"}),
    "light.kitchen_lights": _State("on", {"brightness": 255}),
}


def spec_and_template():
    funcs = yaml.safe_load(open(FUNCS, encoding="utf-8"))
    f = [x for x in funcs if x["spec"]["name"] == "get_attributes"][0]
    return f["spec"], f["function"]


def render(entity_ids):
    _, fn = spec_and_template()
    return jinja2.Environment().from_string(fn["value_template"]).render(states=_States(WORLD), entity_id=entity_ids)


class GetAttributes(unittest.TestCase):
    def test_reading_is_in_the_result(self):
        out = render(["sensor.air_particulate_matter_2_5_m_concentration", "sensor.aqi"])
        self.assertIn("sensor.air_particulate_matter_2_5_m_concentration,7.4,", out)
        self.assertIn("sensor.aqi,31,", out)

    def test_attributes_still_there(self):
        out = render(["sensor.air_particulate_matter_2_5_m_concentration", "light.kitchen_lights"])
        self.assertIn("µg/m³", out)
        self.assertIn("'brightness': 255", out)
        self.assertIn("light.kitchen_lights,on,", out)

    def test_header_names_the_columns(self):
        self.assertIn("entity,state,attributes", render(["sensor.aqi"]))

    def test_missing_entity_renders_unknown(self):
        out = render(["sensor.not_there"])
        self.assertIn("sensor.not_there,unknown,", out)

    def test_template_type_and_spec_unchanged(self):
        spec, fn = spec_and_template()
        self.assertEqual(fn["type"], "template")
        self.assertEqual(spec["description"], "Get attributes of entity or multiple entities.")
        self.assertEqual(spec["parameters"]["properties"]["entity_id"]["type"], "array")


if __name__ == "__main__":
    unittest.main(verbosity=1)
