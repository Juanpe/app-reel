import unittest

from reel import timeline as tl


class KeptSegments(unittest.TestCase):
    def test_starts_before_the_first_action_and_holds_after_the_last(self):
        segments = tl.kept_segments([(5.0, 6.0)], [], 20.0)
        self.assertEqual(segments, [(5.0 - tl.LEAD_IN, 6.0 + tl.HOLD_OUT)])

    def test_a_long_freeze_keeps_only_its_head_and_tail(self):
        segments = tl.kept_segments([(1.0, 2.0), (8.0, 9.0)], [(2.5, 7.5)], 20.0)
        self.assertEqual(segments[0], (0.4, 2.5 + tl.FREEZE_HEAD))
        self.assertEqual(segments[1], (7.5 - tl.FREEZE_TAIL, 9.0 + tl.HOLD_OUT))

    def test_a_short_freeze_stays(self):
        segments = tl.kept_segments([(1.0, 2.0), (3.0, 4.0)], [(2.0, 2.5)], 20.0)
        self.assertEqual(segments, [(0.4, 4.0 + tl.HOLD_OUT)])

    def test_a_gesture_is_never_cut_even_if_the_screen_freezes(self):
        segments = tl.kept_segments([(1.0, 2.0), (8.0, 9.0)], [(2.5, 7.5)], 20.0, protect=[(4.0, 5.0)])
        self.assertTrue(any(a <= 4.0 and b >= 5.0 for a, b in segments))

    def test_a_freeze_mostly_before_the_lead_in_doesnt_repeat_video(self):
        # Frozen from 4.0 to 5.4; the clip starts at 5.33. Only 0.07 s of that freeze is kept.
        segments = tl.kept_segments([(5.93, 9.4), (10.2, 18.6)], [(4.0, 5.4), (7.9, 9.4)], 30.0)
        for (_, b), (a, _) in zip(segments, segments[1:]):
            self.assertLessEqual(b, a)

    def test_never_past_the_end(self):
        self.assertEqual(tl.kept_segments([(1.0, 9.5)], [], 10.0)[-1][1], 10.0)

    def test_without_actions_keeps_everything(self):
        self.assertEqual(tl.kept_segments([], [], 7.0), [(0.0, 7.0)])


class MapTime(unittest.TestCase):
    segments = [(1.0, 3.0), (6.0, 8.0)]

    def test_inside_a_kept_segment(self):
        self.assertAlmostEqual(tl.map_time(self.segments, 2.0), 1.0)
        self.assertAlmostEqual(tl.map_time(self.segments, 7.0), 3.0)

    def test_inside_a_cut_maps_to_the_next_kept_frame(self):
        self.assertAlmostEqual(tl.map_time(self.segments, 4.0), 2.0)

    def test_before_and_after(self):
        self.assertAlmostEqual(tl.map_time(self.segments, 0.0), 0.0)
        self.assertAlmostEqual(tl.map_time(self.segments, 20.0), 4.0)


class StepStarts(unittest.TestCase):
    def test_one_caption_per_action_shown_a_little_before_it(self):
        self.assertEqual(tl.step_starts([0.5, 3.0], 2, 5.0), [0.0, 3.0 - tl.CAPTION_LEAD])

    def test_extra_captions_share_the_time_after_the_last_action(self):
        starts = tl.step_starts([0.5, 2.0], 3, 6.0)
        self.assertEqual(len(starts), 3)
        self.assertAlmostEqual(starts[2], 2.4)

    def test_never_goes_backwards(self):
        starts = tl.step_starts([1.0, 3.0, 3.1], 3, 5.0)
        self.assertEqual(starts, sorted(starts))

    def test_more_actions_than_captions(self):
        self.assertEqual(len(tl.step_starts([1.0, 2.0, 3.0], 2, 5.0)), 2)


class Sync(unittest.TestCase):
    def test_every_clip_lasts_the_same_per_step(self):
        targets, pads = tl.sync_plan([[0.0, 3.0], [0.0, 1.0]], [5.0, 4.0])
        self.assertEqual(targets, [3.0, 3.0])
        self.assertEqual(pads, [[0.0, 1.0], [2.0, 0.0]])

    def test_short_steps_are_held_long_enough_to_read(self):
        targets, _ = tl.sync_plan([[0.0, 0.5]], [1.0])
        self.assertEqual(targets, [tl.MIN_STEP, tl.MIN_LAST_STEP])

    def test_a_tap_keeps_its_place_in_its_step(self):
        bounds, pads = [0.0, 1.0, 4.0], [2.0, 0.0]
        self.assertAlmostEqual(tl.synced_time(bounds, pads, 0.5), 0.5)
        self.assertAlmostEqual(tl.synced_time(bounds, pads, 1.5), 3.5)


if __name__ == "__main__":
    unittest.main()
