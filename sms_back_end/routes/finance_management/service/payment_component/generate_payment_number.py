import secrets


def generate_receipt_number(db):
    # Global unique constraint, independent of per-school visible row counts.
    return "RCT-" + secrets.token_hex(6).upper()
