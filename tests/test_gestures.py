import unittest

from reel import gestures as g


class TapFrames(unittest.TestCase):
    def test_a_tap_pops_in_and_leaves_one_ring(self):
        scale, opacity, rings, fill = g.tap_frame(0.15, "tap")
        self.assertEqual(opacity, 1)
        self.assertEqual(len(rings), 1)
        self.assertIsNone(fill)
        self.assertEqual(g.tap_frame(g.duration("tap"), "tap")[1], 0)

    def test_a_double_tap_has_two_rings_at_once(self):
        _, _, rings, _ = g.tap_frame(g.DOUBLE_GAP + 0.1, "double")
        self.assertEqual(len(rings), 2)

    def test_a_long_press_fills_its_ring_while_held_then_lets_one_ring_out(self):
        _, _, rings, half = g.tap_frame((g.DOT_POP + g.LONG_HOLD) / 2, "long")
        self.assertAlmostEqual(half, 0.5, places=1)
        self.assertEqual(rings, [])
        _, _, rings, full = g.tap_frame(g.LONG_HOLD, "long")
        self.assertEqual(full, 1.0)
        self.assertEqual(len(g.tap_frame(g.LONG_HOLD + 0.1, "long")[2]), 1)

    def test_the_dot_sinks_while_a_long_press_holds(self):
        self.assertLess(g.tap_frame(0.6, "long")[0], g.tap_frame(0.6, "tap")[0] + 0.01)
        self.assertLess(g.tap_frame(0.6, "long")[0], 0.9)

    def test_one_html_frame_per_video_frame(self):
        _, _, frames = g.tap_frames("long", 60, 30, "#FF592F")
        self.assertEqual(len(frames), round(g.duration("long") * 30))
        self.assertIn("stroke-dasharray", frames[10])


class SwipeFrames(unittest.TestCase):
    def test_the_dot_goes_from_start_to_end(self):
        self.assertEqual(g.swipe_frame(0, 0.4)[0], 0)
        self.assertEqual(g.swipe_frame(g.DOT_POP + 0.4, 0.4)[0], 1)

    def test_the_trail_follows_behind(self):
        head, _, tail = g.swipe_frame(g.DOT_POP + 0.3, 0.4)
        self.assertLess(tail, head)

    def test_the_cell_covers_the_path(self):
        (left, top), w, h, frames = g.swipe_frames(50, (200, 700), (200, 300), 0.4, 30, "#FF592F")
        self.assertEqual((left, top), (150, 250))
        self.assertEqual((w, h), (100, 500))
        self.assertEqual(len(frames), round(g.duration("swipe", 0.4) * 30))


class RingColour(unittest.TestCase):
    def test_accent_on_white_and_dark(self):
        self.assertEqual(g.ring_color("#FF592F", (255, 255, 255)), "#FF592F")
        self.assertEqual(g.ring_color("#FF592F", (33, 33, 33)), "#FF592F")

    def test_white_on_the_accent_itself(self):
        self.assertEqual(g.ring_color("#FF592F", (250, 92, 50)), "#FFFFFF")

    def test_accent_on_grey_where_white_wouldnt_stand_out_more(self):
        self.assertEqual(g.ring_color("#2563EB", (200, 200, 200)), "#2563EB")

    def test_accent_when_the_screen_is_unknown(self):
        self.assertEqual(g.ring_color("#FF592F", None), "#FF592F")


if __name__ == "__main__":
    unittest.main()
