"""Daily watchlist email: once a day, users who turned it on get their alerts (only when there are any).

    python -m app.email_alerts          # run by the hourly job; sends at most once per user per day
    python -m app.email_alerts --test   # print the emails instead of sending them

Needs SMTP_HOST etc. in backend/.env; without them it logs that email is off and does nothing."""

import argparse
import logging
import secrets
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from html import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_engine
from app.models import EmailAlertPref, User, WatchItem
from app.services.watchlist import watchlist

log = logging.getLogger(__name__)


def configured() -> bool:
    s = get_settings()
    return bool(s.smtp_host and s.email_from)


def pref(session: Session, user_id: int) -> EmailAlertPref:
    p = session.get(EmailAlertPref, user_id)
    if p is None:
        p = EmailAlertPref(user_id=user_id, enabled=False, unsubscribe_token=secrets.token_urlsafe(32))
        session.add(p)
        session.commit()
    return p


def unsubscribe(session: Session, token: str) -> bool:
    p = session.scalar(select(EmailAlertPref).where(EmailAlertPref.unsubscribe_token == token))
    if p is None:
        return False
    p.enabled = False
    session.commit()
    return True


def compose(user: User, alerts: list[dict], token: str, now: datetime) -> EmailMessage | None:
    if not alerts:
        return None
    s = get_settings()
    n = len(alerts)
    msg = EmailMessage()
    msg["Subject"] = f"MarketMind: {n} thing{'s' if n > 1 else ''} to know about your watchlist"
    msg["From"], msg["To"] = s.email_from, user.email
    watch, stop = f"{s.app_url}/watchlist", f"{s.app_url}/unsubscribe?token={token}"
    msg["List-Unsubscribe"] = f"<{stop}>"
    lines = [f"Hi {user.name},", "", f"From the latest closing prices ({now:%a %d %b %Y}):", ""]
    lines += [f"- {a['text']}" for a in alerts]
    lines += ["", f"Open your watchlist: {watch}", "",
              "End-of-day data for learning and research. Not investment advice.",
              f"Stop these emails: {stop}"]
    msg.set_content("\n".join(lines))
    items = "".join(f"<li style='margin:0 0 8px'>{escape(a['text'])}</li>" for a in alerts)
    msg.add_alternative(f"""<div style="font-family:system-ui,sans-serif;max-width:560px;color:#1a1a1a">
<p style="font-size:18px;font-weight:600;margin:0 0 4px">Market<span style="color:#8f6611">Mind</span></p>
<p>Hi {escape(user.name)}, from the latest closing prices ({now:%a %d %b %Y}):</p><ul style="padding-left:18px">{items}</ul>
<p><a href="{escape(watch)}" style="background:#8f6611;color:#fff;padding:8px 14px;border-radius:4px;text-decoration:none">Open your watchlist</a></p>
<p style="font-size:12px;color:#666">End-of-day data for learning and research. Not investment advice.
<a href="{escape(stop)}" style="color:#666">Stop these emails</a>.</p></div>""", subtype="html")
    return msg


def send_due(session: Session, now: datetime, send=None) -> dict:
    """Send today's email to every opted-in user not yet sent today. `send(msg)` defaults to SMTP."""
    s = get_settings()
    if send is None:
        if not configured():
            log.info("email alerts: SMTP not configured, skipping")
            return {"sent": 0, "skipped": "not configured"}
        if now.hour < s.email_hour_utc:
            return {"sent": 0, "skipped": "too early"}
        send = smtp_send
    sent = empty = 0
    for p, user in session.execute(select(EmailAlertPref, User).join(User, User.id == EmailAlertPref.user_id)
                                   .where(EmailAlertPref.enabled)).all():
        if p.last_sent == now.date():
            continue
        markets = session.scalars(select(WatchItem.market).where(WatchItem.user_id == user.id).distinct()).all()
        alerts = [a for m in markets for a in watchlist(session, user.id, m, now)["alerts"]]
        msg = compose(user, alerts, p.unsubscribe_token, now)
        if msg is None:
            empty += 1
        else:
            try:
                send(msg)
            except (OSError, smtplib.SMTPException) as exc:  # try again next hour
                log.warning("email to user %d failed: %s", user.id, exc)
                continue
            sent += 1
        p.last_sent = now.date()  # also on a quiet day: one check per day, no repeat later
        session.commit()
    log.info("email alerts: %d sent, %d with nothing to report", sent, empty)
    return {"sent": sent, "nothing_to_report": empty}


def smtp_send(msg: EmailMessage) -> None:
    s = get_settings()
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=30) as smtp:
        smtp.starttls()
        if s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password)
        smtp.send_message(msg)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--test", action="store_true", help="print emails, send nothing, don't mark as sent")
    args = parser.parse_args()
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(message)s")
    with Session(get_engine()) as session:
        now = datetime.now(timezone.utc)
        if args.test:
            session.commit = session.flush  # type: ignore[method-assign]  # nothing is saved in a test run
            send_due(session, now, send=lambda m: print(m.get_body(("plain",)).get_content()))
            session.rollback()
        else:
            send_due(session, now)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
