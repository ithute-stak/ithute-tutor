"""Exchange a single RFC 5322 message at a time over a private pipe with the mail relay."""
import sys
from database.session import SessionLocal
from utils.auth.recovery import deliver_one
from utils.auth.invitations import deliver_invitation
from utils.admission_mail import deliver_pending
from utils.report_mail import deliver_reports


def relay(message):
    data = message.as_bytes()
    print(len(data), flush=True)
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
    if sys.stdin.buffer.readline() != b"accepted\n":
        raise RuntimeError("Mail relay did not accept the message")


if __name__ == "__main__":
    if sys.stdout.isatty() or sys.stdin.buffer.readline() != b"relay\n":
        raise SystemExit("Run via the Tutor mail relay")
    with SessionLocal() as db:
        for _ in range(25):
            if not deliver_one(db, relay):
                break
    for _ in range(25):
        with SessionLocal() as db:
            if not deliver_invitation(db, relay):
                break
    deliver_pending(relay)
    deliver_reports(relay)
