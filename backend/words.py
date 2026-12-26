"""Small words in the sentences the server writes (English; frontend/src/i18n/<language>/server.ts has them translated)."""
from datetime import date


def count(n, one, many=None):
    """"1 row", "2 rows", "0 deliveries" (many: when it isn't one + s)."""
    return f"{n} {one if n == 1 else many or one + 's'}"


def day(iso):
    """2026-12-31 -> 31.12.2026, as everywhere people read a date."""
    return f"{date.fromisoformat(iso):%d.%m.%Y}"
