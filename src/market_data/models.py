from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


@dataclass
class Instrument:
    provider: str
    provider_instrument_id: str
    symbol: str
    asset_class: str
    instrument_type: str
    exchange: str | None = None
    base_currency: str | None = None
    quote_currency: str | None = None
    timezone: str | None = None
    volume_type: str | None = None
    is_active: bool = True


@dataclass(kw_only=True)
class StoredInstrument(Instrument):
    id: int
    created_at: datetime


class Timeframe(StrEnum):
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    H4 = "4h"
    H12 = "12h"
    D1 = "1d"
    W1 = "1w"
    MN1 = "1M"
