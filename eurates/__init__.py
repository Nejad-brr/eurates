"""eurates — a pedagogical EUR rates pricing library.

Milestone 1: conventions, multi-curve bootstrapping (ESTR discounting,
Euribor 6M projection), log-linear vs monotone-cubic interpolation.
"""
from .conventions.calendars import BusinessDayConvention, Target
from .conventions.daycount import DayCount, year_fraction
from .conventions.schedule import add_tenor, generate_schedule, parse_tenor, spot_date
from .curves.bootstrap import bootstrap
from .curves.curve import Curve
from .instruments.linear import make_deposit, make_irs, make_ois

__all__ = [
    "BusinessDayConvention", "Target", "DayCount", "year_fraction",
    "add_tenor", "generate_schedule", "parse_tenor", "spot_date",
    "bootstrap", "Curve", "make_deposit", "make_irs", "make_ois",
]
__version__ = "0.4.0"
