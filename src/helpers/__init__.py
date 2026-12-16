import datetime

from .bonus_helper import BonusType, calculate_worker_bonus_info
from .lexer_machine import CustomEncoder, Lexer, Status
from .country_machine import CountryTools
from .jaccard_machine import Jaccard


def utcnow():
    """Current UTC time as a naive datetime, matching what PyMongo returns for stored dates."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)