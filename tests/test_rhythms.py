# SPDX-License-Identifier: AGPL-3.0-or-later
"""The form for the times of a background task, and its cron expressions."""

from django.test import SimpleTestCase

from chapisho.rhythms import RhythmForm, describe


class RhythmTest(SimpleTestCase):
    KNOWN = (
        ("* * * * *", "Every minute"),
        ("*/15 * * * *", "Every 15 minutes"),
        ("17 * * * *", "Hourly at minute 17"),
        ("5 4 * * *", "Daily at 04:05"),
        ("0 3 * * 1", "Weekly on Monday at 03:00"),
        ("0 3 * * 0", "Weekly on Sunday at 03:00"),
        ("0 3 1 * *", "Cron 0 3 1 * *"),
        ("*/7 * * * *", "Cron */7 * * * *"),
        ("0 3 * * 1-5", "Cron 0 3 * * 1-5"),
        ("@daily", "Cron @daily"),
    )

    def test_each_expression_has_a_description(self):
        for cron, expected in self.KNOWN:
            with self.subTest(cron=cron):
                self.assertEqual(describe(cron), expected)

    def test_an_unchanged_form_keeps_the_expression(self):
        for cron, _text in self.KNOWN[:-1]:
            with self.subTest(cron=cron):
                form = RhythmForm(RhythmForm.values(cron))
                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.cleaned_data["cron"], cron)

    def test_unusable_times_are_refused(self):
        for data in (
            {},
            {"rhythm": "x"},
            {"rhythm": "minutes"},
            {"rhythm": "minutes", "every": "7"},
            {"rhythm": "hourly", "minute": "60"},
            {"rhythm": "hourly"},
            {"rhythm": "daily"},
            {"rhythm": "daily", "time": "25:00"},
            {"rhythm": "weekly", "time": "03:00"},
            {"rhythm": "custom"},
            {"rhythm": "custom", "expression": "a b c d e"},
            # croniter accepts it, and then finds no date.
            {"rhythm": "custom", "expression": "0 0 31 2 *"},
            # The scheduler looks four times a minute, so seconds mean nothing.
            {"rhythm": "custom", "expression": "0 3 * * * 5"},
            {"rhythm": "custom", "expression": "@daily"},
        ):
            with self.subTest(data=data):
                self.assertFalse(RhythmForm(data).is_valid())

    def test_only_the_chosen_rhythm_counts(self):
        form = RhythmForm({"rhythm": "hourly", "minute": "5", "time": "x", "expression": "y"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["cron"], "5 * * * *")

    def test_spaces_do_not_matter(self):
        form = RhythmForm({"rhythm": "custom", "expression": " 0  3 1 * * "})
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data["cron"], "0 3 1 * *")
