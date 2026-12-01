"""Technician notifications for V2 VentilatorIntelligence.

Channels:
  * in-app      - always: stored in the `notifications` table and shown on the dashboard
  * browser     - the dashboard polls new notifications and raises a browser
                  Notification when the user has granted permission
  * email       - only when SMTP is configured through environment variables:
                  VI_V2_SMTP_HOST, VI_V2_SMTP_PORT (587), VI_V2_SMTP_USER,
                  VI_V2_SMTP_PASSWORD, VI_V2_SMTP_FROM, VI_V2_ALERT_EMAIL_TO
Email is sent on a background thread so the analysis loop is never blocked; the
outcome (sent / failed / not_configured) is written back to the notification row.

Event structure includes:
  - Unique event ID
  - Timestamp
  - Source: HARDWARE or OPENVENTSIM
  - Source connection status
  - Parameter name
  - Previous value
  - Current value
  - Unit, when available
  - Whether the reading is calibrated
  - Trend direction
  - Deviation information
  - Data quality
  - Event category
  - Event severity appropriate to this non-clinical prototype
  - Possible reasons (labelled as POSSIBLE CAUSES)
  - Recommended technical inspection
  - Event status
  - Acknowledgement status
"""

from __future__ import annotations

import os
import smtplib
import threading
from email.message import EmailMessage
from typing import Optional


def email_settings() -> Optional[dict]:
    host = os.environ.get("VI_V2_SMTP_HOST")
    to = os.environ.get("VI_V2_ALERT_EMAIL_TO")
    if not host or not to:
        return None
    return {
        "host": host,
        "port": int(os.environ.get("VI_V2_SMTP_PORT", "587")),
        "user": os.environ.get("VI_V2_SMTP_USER"),
        "password": os.environ.get("VI_V2_SMTP_PASSWORD"),
        "sender": os.environ.get("VI_V2_SMTP_FROM") or os.environ.get("VI_V2_SMTP_USER") or "ventilator-intelligence-v2@localhost",
        "to": [a.strip() for a in to.split(",") if a.strip()],
        "starttls": os.environ.get("VI_V2_SMTP_STARTTLS", "1") == "1",
    }


class Notifier:
    def __init__(self, db, send_async: bool = True):
        self.db = db
        self.send_async = send_async

    def __call__(self, *, event_id: Optional[int], source: str, is_synthetic: bool, level: str,
                 title: str, body: str) -> int:
        settings = email_settings()
        status = "pending" if settings else "not_configured"
        nid = self.db.create_notification(event_id, source, is_synthetic, level, title, body, status)
        if settings:
            if self.send_async:
                threading.Thread(target=self._send, args=(nid, settings, title, body), daemon=True).start()
            else:
                self._send(nid, settings, title, body)
        return nid

    def _send(self, nid: int, s: dict, title: str, body: str) -> None:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"[VentilatorIntelligence V2 - experimental prototype] {title}"
            msg["From"] = s["sender"]
            msg["To"] = ", ".join(s["to"])
            msg.set_content(body + "\n\nThis message comes from an educational, non-clinical simulation prototype. "
                                    "Not clinically validated. Must not be used for patient monitoring or treatment decisions.")
            with smtplib.SMTP(s["host"], s["port"], timeout=15) as smtp:
                if s["starttls"]:
                    smtp.starttls()
                if s["user"] and s["password"]:
                    smtp.login(s["user"], s["password"])
                smtp.send_message(msg)
            self.db.update_notification_email(nid, "sent")
        except Exception as exc:  # report, never crash the monitor
            self.db.update_notification_email(nid, f"failed: {type(exc).__name__}: {exc}"[:300])