# SPDX-License-Identifier: AGPL-3.0-or-later
"""When a background task runs: a form with common choices, which stand for cron expressions."""

import re
from datetime import time

from croniter import CroniterError
from django import forms
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.dates import WEEKDAYS
from django.utils.translation import gettext, ngettext, pgettext_lazy
from django.utils.translation import gettext_lazy as _
from django_periodic_tasks.cron import compute_next_run_at

# Divisors of an hour. Cron starts anew with each hour, so others leave uneven gaps.
MINUTES = (1, 2, 5, 10, 15, 20, 30)
# Cron counts from Sunday, and Django from Monday.
DAYS = [((number + 1) % 7, name) for number, name in WEEKDAYS.items()]


class Rhythm(models.TextChoices):
    MINUTES = "minutes", _("Every few minutes")
    HOURLY = "hourly", _("Hourly")
    DAILY = "daily", _("Daily")
    WEEKLY = "weekly", _("Weekly")
    CUSTOM = "custom", _("Cron expression")


# What each rhythm needs besides itself.
FIELDS = {
    Rhythm.MINUTES: ("every",),
    Rhythm.HOURLY: ("minute",),
    Rhythm.DAILY: ("time",),
    Rhythm.WEEKLY: ("weekday", "time"),
    Rhythm.CUSTOM: ("expression",),
}


class RhythmForm(forms.Form):
    """Its cleaned data hold the expression as `cron`."""

    rhythm = forms.ChoiceField(label=_("Rhythm"), choices=Rhythm.choices)
    # clean() requires the fields of the chosen rhythm. The page hides the others.
    every = forms.TypedChoiceField(
        label=_("Minutes between two runs"),
        choices=[(number, number) for number in MINUTES],
        coerce=int,
        required=False,
    )
    weekday = forms.TypedChoiceField(label=_("Day"), choices=DAYS, coerce=int, required=False)
    time = forms.TimeField(
        label=pgettext_lazy("of a day", "Time"),
        widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
        input_formats=["%H:%M"],
        required=False,
    )
    minute = forms.IntegerField(
        label=_("Minute of the hour"), min_value=0, max_value=59, required=False
    )
    expression = forms.CharField(
        label=_("Cron expression"),
        max_length=100,
        required=False,
        help_text=_("Minute, hour, day, month and weekday, such as 0 3 1 * *"),
    )

    @staticmethod
    def values(cron: str) -> dict[str, str | int]:
        """What the form shows for an expression. The other fields get a useful start."""

        values: dict[str, str | int] = {"every": 5, "weekday": 1, "time": "03:00", "minute": 0}
        # The same form as clean() writes, so nothing gets lost in a known rhythm.
        if found := re.fullmatch(r"(?:\*/)?(\*|\d+) \* \* \* \*", cron):
            number = 1 if found[1] == "*" else int(found[1])
            if cron.startswith("*") and number in MINUTES:
                return values | {"rhythm": Rhythm.MINUTES, "every": number}
            if cron[0].isdigit() and number < 60:
                return values | {"rhythm": Rhythm.HOURLY, "minute": number}
        if found := re.fullmatch(r"(\d{1,2}) (\d{1,2}) \* \* (\*|[0-6])", cron):
            minute, hour, day = int(found[1]), int(found[2]), found[3]
            if minute < 60 and hour < 24:
                values["time"] = f"{hour:02}:{minute:02}"
                if day == "*":
                    return values | {"rhythm": Rhythm.DAILY}
                return values | {"rhythm": Rhythm.WEEKLY, "weekday": int(day)}
        return values | {"rhythm": Rhythm.CUSTOM, "expression": cron}

    def clean(self):
        data = super().clean() or {}
        rhythm = data.get("rhythm")
        if not rhythm:
            return data

        needed = FIELDS[Rhythm(rhythm)]
        for name in set(self.fields) - {"rhythm", *needed}:
            # A hidden field must not stop the form.
            self.errors.pop(name, None)
        for name in needed:
            if name not in self.errors and data.get(name) in (None, ""):
                self.add_error(name, self.fields[name].error_messages["required"])
        if self.errors:
            return data

        data["cron"] = self.expression_of(Rhythm(rhythm), data)
        return data

    def expression_of(self, rhythm: Rhythm, data: dict) -> str:
        at: time | None = data.get("time")
        match rhythm:
            case Rhythm.MINUTES:
                return "* * * * *" if data["every"] == 1 else f"*/{data['every']} * * * *"
            case Rhythm.HOURLY:
                return f"{data['minute']} * * * *"
            case Rhythm.DAILY if at:
                return f"{at.minute} {at.hour} * * *"
            case Rhythm.WEEKLY if at:
                return f"{at.minute} {at.hour} * * {data['weekday']}"

        parts = data["expression"].split()
        cron = " ".join(parts)
        try:
            # The scheduler computes the next run too, and would stop at one without any date.
            compute_next_run_at(cron)
        except CroniterError, ValueError:
            parts = []
        if len(parts) != 5:
            raise ValidationError({"expression": _("This is no usable cron expression.")})
        return cron


def describe(cron: str) -> str:
    values = RhythmForm.values(cron)
    match values["rhythm"]:
        case Rhythm.MINUTES:
            every = int(values["every"])
            text = ngettext("Every minute", "Every %(number)d minutes", every)
            return text % {"number": every} if every > 1 else text
        case Rhythm.HOURLY:
            return gettext("Hourly at minute %(minute)s") % values
        case Rhythm.DAILY:
            return gettext("Daily at %(time)s") % values
        case Rhythm.WEEKLY:
            day = dict(DAYS)[int(values["weekday"])]
            return gettext("Weekly on %(day)s at %(time)s") % {**values, "day": day}
    return gettext("Cron %(cron)s") % {"cron": cron}
