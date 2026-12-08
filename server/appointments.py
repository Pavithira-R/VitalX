"""Validation for follow-up appointment fields."""
import re
from datetime import date

from fastapi import HTTPException


def validate_appointment(follow_up_date, follow_up_time):
    """Accept empty values or strict ISO date / 24-hour time, as sent by the browser inputs."""
    try:
        if follow_up_date:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", follow_up_date):
                raise ValueError
            date.fromisoformat(follow_up_date)
        if follow_up_time and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", follow_up_time):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "Appointment date or time is not valid.")
