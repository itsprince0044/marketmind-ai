"""Company names and industries: the '# Name | Group' comments in the universe files, and SEC industry codes."""

import logging
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.markets import MACRO
from app.models import CompanyProfile, Instrument

log = logging.getLogger(__name__)

# SIC code ranges -> broad, beginner-readable industry groups (SEC's own codes, grouped by us)
SIC_GROUPS = [
    (100, 999, "Farming"), (1000, 1499, "Mining"), (1300, 1399, "Energy"), (1500, 1799, "Construction"),
    (2000, 2199, "Food & drink"), (2830, 2836, "Health care"), (2800, 2899, "Chemicals"), (2900, 2999, "Energy"),
    (3570, 3579, "Technology"), (3600, 3699, "Technology"), (3670, 3679, "Semiconductors"), (3711, 3716, "Cars"),
    (3720, 3729, "Aerospace & defense"), (3760, 3769, "Aerospace & defense"), (3840, 3851, "Health care"),
    (2200, 3999, "Industrial goods"), (4000, 4799, "Transport"), (4800, 4899, "Telecom & media"),
    (4900, 4999, "Utilities"), (5000, 5199, "Wholesale"), (5200, 5999, "Retail"), (6000, 6199, "Banks & lending"),
    (6200, 6299, "Investing firms"), (6300, 6499, "Insurance"), (6500, 6599, "Real estate"), (6798, 6798, "Real estate"), (6700, 6799, "Investing firms"),
    (7370, 7379, "Software & internet"), (7000, 7999, "Services"), (8000, 8099, "Health care"), (8000, 8999, "Services"),
]


@lru_cache
def listings() -> dict[tuple[str, str], tuple[str, str | None]]:
    """(symbol, market) -> (company name, industry group), from the '# Name | Group' comments in the universe files."""
    out = {}
    for market, file in (("US", "us_sp500.txt"), ("UK", "uk_core.txt"), ("IN", "in_core.txt")):
        path = Path(__file__).parents[2] / "universe" / file
        for line in path.read_text().splitlines() if path.exists() else []:
            symbol, _, rest = line.partition("#")
            if symbol.strip() and rest.strip():
                name, _, group = rest.partition("|")
                out[(symbol.strip().upper(), market)] = (name.strip(), group.strip() or None)
    return out


def group_of(sic: str | None) -> str:
    """Narrowest SIC range wins (e.g. 3674 semiconductors before 3600 electronics)."""
    if not sic or not sic.isdigit():
        return "Other"
    n = int(sic)
    hits = [(hi - lo, g) for lo, hi, g in SIC_GROUPS if lo <= n <= hi]
    return min(hits)[1] if hits else "Other"


def fill_profiles(session: Session, provider, limit: int = 600) -> int:
    """Store SEC name and industry for US stocks that don't have them yet (one request each, rate-limited)."""
    missing = session.execute(select(Instrument.id, Instrument.symbol).outerjoin(
        CompanyProfile, CompanyProfile.instrument_id == Instrument.id).where(
        Instrument.market == "US", Instrument.symbol.not_in(MACRO), CompanyProfile.instrument_id.is_(None)).limit(limit)).all()
    done = 0
    for iid, symbol in missing:
        try:
            cik, name = provider.company_for(symbol)
            sub = provider.submissions(cik)
        except Exception as exc:  # ETFs and odd tickers have no SEC company; skip, try again next run
            log.info("profile %s: %s", symbol, exc)
            continue
        session.merge(CompanyProfile(instrument_id=iid, cik=cik, name=sub.get("name") or name,
                                     sic=sub.get("sic") or None, sic_description=sub.get("sicDescription") or None))
        session.commit()
        done += 1
    return done


if __name__ == "__main__":  # python -m app.services.companies  (fills missing industries; needs SEC_USER_AGENT)
    from app.config import get_settings
    from app.db import get_engine
    from app.providers.sec_edgar import SecEdgarProvider
    logging.basicConfig(level="INFO", format="%(levelname)s %(message)s")
    with Session(get_engine()) as s:
        log.info("industries stored for %d stocks", fill_profiles(s, SecEdgarProvider(get_settings().sec_user_agent)))
