"""To add a strategy, write a module with find() and list it here."""
from . import chart_patterns, previous_day, round_levels

STRATEGIES = {
    "round_levels": ("Round levels and 100 MA", round_levels.find),
    "chart_patterns": ("Chart patterns", chart_patterns.find),
    "previous_day": ("Previous day high and low", previous_day.find),
}
