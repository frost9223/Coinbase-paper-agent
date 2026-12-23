"""Test the restore clock independently of wall time and PostgreSQL startup speed."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from recovery import intake


NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def batch(*ages):
    return [(n, NOW - timedelta(seconds=age)) for n, age in enumerate(ages, 1)]


class ReplayWindowTests(unittest.TestCase):
    def setUp(self):
        self.target = MagicMock()
        self.clock = self.target.connect.return_value.__enter__.return_value.execute.return_value.fetchone
        self.sleep = self.enterContext(patch.object(intake, "sleep"))

    def replay(self, waitlist=(), feedback=()):
        intake.wait_for_intake_window(self.target, ({"waitlist": waitlist, "feedback": feedback}, {}))

    def test_no_timer_for_twenty_total_per_table(self):
        self.replay(batch(*([0] * 20)), batch(*([0] * 20)))
        self.target.connect.assert_not_called()
        self.sleep.assert_not_called()

    def test_exactly_one_minute_is_outside_the_window(self):
        self.clock.return_value = (NOW,)
        self.replay(batch(*([0] * 19), 60, 600))
        self.sleep.assert_not_called()

    def test_both_tables_must_be_ready_regardless_of_row_order(self):
        self.clock.side_effect = [(NOW,), (NOW + timedelta(seconds=14),)]
        self.replay(batch(52, 500, *([1] * 19)), batch(500, *([0] * 19), 46))
        self.sleep.assert_called_once_with(14)
        self.assertEqual(self.clock.call_count, 2)

    def test_more_than_twenty_recent_rows_uses_twentieth_newest(self):
        self.clock.side_effect = [(NOW,), (NOW + timedelta(seconds=60),)]
        self.replay(feedback=batch(500, 10, *([0] * 20)))
        self.sleep.assert_called_once_with(60)

    def test_future_cutoff_refuses_unbounded_wait(self):
        self.clock.return_value = (NOW,)
        with self.assertRaisesRegex(RuntimeError, "exceeds one minute"):
            self.replay(batch(500, *([-1] * 20)))
        self.sleep.assert_not_called()

    def test_stalled_clock_stops_before_copy(self):
        self.clock.return_value = (NOW,)
        with self.assertRaisesRegex(RuntimeError, "before COPY"):
            self.replay(feedback=batch(*([10] * 20), 500))
        self.sleep.assert_called_once_with(50)
