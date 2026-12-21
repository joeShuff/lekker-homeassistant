"""Constants for the Lekker integration."""

import logging
from datetime import timedelta

DOMAIN = "lekker"
LOGGER = logging.getLogger(__package__)

# Changes arrive as they happen; this only catches anything missed while the feed was down.
UPDATE_INTERVAL = timedelta(minutes=5)

# How far ahead the calendar looks for its next meal.
DAYS_AHEAD = 14

SLOTS = ["breakfast", "lunch", "dinner", "snack"]
