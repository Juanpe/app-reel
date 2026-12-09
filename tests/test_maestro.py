import datetime
import json
import os
import shutil
import tempfile
import unittest

from reel import maestro

DAY = datetime.date(2026, 12, 9)


def ms(clock):
    return maestro._ms(DAY, clock)


COMMANDS = [
    {"command": {"defineVariablesCommand": {"env": {"MAESTRO_DEMO_PIN": "secret"}}},
     "metadata": {"status": "COMPLETED", "timestamp": ms("13:00:00.000"), "duration": 2}},
    {"command": {"tapOnElement": {"selector": {"textRegex": "27,00.€"}, "longPress": True}},
     "metadata": {"status": "COMPLETED", "timestamp": ms("13:00:01.000"), "duration": 4000}},
    {"command": {"assertConditionCommand": {"condition": {}}},
     "metadata": {"status": "COMPLETED", "timestamp": ms("13:00:05.000"), "duration": 100}},
    {"command": {"tapOnElement": {"selector": {"textRegex": "Cobrar"}}},
     "metadata": {"status": "COMPLETED", "timestamp": ms("13:00:05.100"), "duration": 2000}},
    {"command": {"swipeCommand": {}}, "metadata": {"status": "FAILED", "timestamp": ms("13:00:08.000"), "duration": 10}},
]

IOS_LOG = """13:00:01.200 [ INFO] maestro.Maestro.tap-HgV9Ck0: Tapping on element:  UiElement(treeNode=TreeNode(attributes={accessibilityText=27,00 €, bounds=[179,330][222,346], enabled=true}
13:00:05.300 [ INFO] maestro.Maestro.tap-HgV9Ck0: Tapping on element:  UiElement(treeNode=TreeNode(attributes={accessibilityText=Cobrar, resource-id=creditcard, bounds=[76,450][326,492], enabled=true}
13:00:00.100 [ INFO] maestro.x: DeviceInfo(platform=IOS, widthPixels=1206, heightPixels=2622, widthGrid=402, heightGrid=874)
"""

ANDROID_LOG = """13:00:01.200 [ INFO] maestro.Maestro.tap-HgV9Ck0: Tapping on element:  UiElement(treeNode=TreeNode(attributes={text=27,00 €, bounds=[500,880][580,920]}
13:00:02.400 [ INFO] maestro.Maestro.hierarchyBasedTap-ogj28Uc: Tapping at (540, 896) using hierarchy based logic for wait
"""


class Actions(unittest.TestCase):
    def test_only_visible_completed_actions(self):
        found = maestro.actions(COMMANDS)
        self.assertEqual([a["label"] for a in found], ["27,00.€", "Cobrar"])
        self.assertTrue(found[0]["long"])
        self.assertFalse(found[1]["long"])


class Gestures(unittest.TestCase):
    def entry(self, name, body):
        return {"command": {name: body}, "metadata": {"status": "COMPLETED", "timestamp": 1000, "duration": 900}}

    def test_long_double_and_plain_taps(self):
        found = maestro.actions([
            self.entry("tapOnElement", {"selector": {"textRegex": "8"}, "longPress": True}),
            self.entry("tapOnElement", {"selector": {"textRegex": "7"}, "repeat": {"repeat": 2, "delay": 100}}),
            self.entry("tapOnElement", {"selector": {"textRegex": "OK"}}),
        ])
        self.assertEqual([a["gesture"] for a in found], ["long", "double", "tap"])

    def test_a_swipe_between_two_points_of_the_screen(self):
        found = maestro.actions([self.entry("swipeCommand",
                                            {"startRelative": "50%, 70%", "endRelative": "50%, 30%", "duration": 600})])
        self.assertEqual(found[0]["path"], ((0.5, 0.7), (0.5, 0.3)))
        self.assertEqual(found[0]["path_units"], "rel")
        self.assertEqual(found[0]["move"], 0.6)

    def test_a_swipe_by_direction_and_a_scroll(self):
        found = maestro.actions([self.entry("swipeCommand", {"direction": "LEFT", "duration": 400}),
                                 self.entry("scrollCommand", {}),
                                 self.entry("scrollUntilVisible", {"direction": "DOWN"})])
        self.assertEqual(found[0]["path"], ((0.8, 0.5), (0.2, 0.5)))
        # Scrolling the content down: the finger goes up.
        self.assertEqual(found[1]["path"], found[2]["path"])
        self.assertGreater(found[1]["path"][0][1], found[1]["path"][1][1])


class Taps(unittest.TestCase):
    def test_ios_taps_are_element_centres_in_points(self):
        taps = maestro.taps(IOS_LOG, DAY)
        self.assertEqual((taps[0]["x"], taps[0]["y"]), (200.5, 338.0))
        self.assertEqual(maestro.scale(IOS_LOG), 3.0)

    def test_android_keeps_the_exact_point_of_a_tap(self):
        taps = maestro.taps(ANDROID_LOG, DAY)
        self.assertEqual(len(taps), 1)
        self.assertEqual((taps[0]["x"], taps[0]["y"]), (540, 896))
        self.assertIsNone(maestro.scale(ANDROID_LOG))

    def test_each_action_gets_the_tap_inside_it(self):
        found = maestro.attach_taps(maestro.actions(COMMANDS), maestro.taps(IOS_LOG, DAY))
        self.assertEqual(found[0]["tap"]["t_ms"], ms("13:00:01.200"))
        self.assertEqual(found[1]["tap"]["y"], 471.0)


class Redact(unittest.TestCase):
    def test_hides_maestro_variables_but_not_the_app_id(self):
        env = {"MAESTRO_DEMO_PIN": "4321", "MAESTRO_APP_ID": "com.example.app", "HOME": "/Users/x"}
        text = maestro.redact("pin 4321 in com.example.app at /Users/x", env)
        self.assertEqual(text, "pin ••• in com.example.app at /Users/x")


class Parse(unittest.TestCase):
    def test_reads_maestros_output_folders(self):
        work = tempfile.mkdtemp()
        try:
            run = os.path.join(work, "out", "2026-12-09_130000", "Demo")
            os.makedirs(os.path.join(run, "logs"))
            with open(os.path.join(run, "commands.json"), "w") as f:
                json.dump(COMMANDS, f)
            with open(os.path.join(run, "logs", "maestro.log"), "w") as f:
                f.write(IOS_LOG)
            result = maestro.parse(work)
            self.assertEqual(len(result["actions"]), 2)
            self.assertEqual(len(result["taps"]), 2)
            self.assertEqual(result["scale"], 3.0)
        finally:
            shutil.rmtree(work)


if __name__ == "__main__":
    unittest.main()
