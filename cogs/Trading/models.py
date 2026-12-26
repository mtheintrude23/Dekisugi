from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Asset:
    symbol: str
    name: str
    kind: str          # "stock" | "crypto"
    exchange: str      # HOSE/HNX/UPCOM hoặc CRYPTO
    ref_price: Decimal # VND (cổ phiếu) hoặc USDT (crypto)


@dataclass
class Quote:
    symbol: str
    price: Decimal
    ref: Decimal
    open: Decimal
    high: Decimal
    low: Decimal
    volume: int
    ts: int
    status: str        # "live" | "delayed" | "simulated"

    @property
    def change_pct(self) -> Decimal:
        return (self.price - self.ref) / self.ref * 100 if self.ref else Decimal(0)


@dataclass
class Candle:
    ts: int
    o: Decimal
    h: Decimal
    l: Decimal
    c: Decimal
    v: int
