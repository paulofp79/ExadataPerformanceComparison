"""Connect strings: host:port/service, TNS alias, full descriptor, and user@dsn splitting."""
from __future__ import annotations

import re
from dataclasses import dataclass

_EASY = re.compile(r"^(?://)?[\w.\-\[\]:]+(?::\d+)?/[\w.\-$#]+(?::\w+)?(?:/[\w.\-]+)?$")
_ALIAS = re.compile(r"^[A-Za-z][\w.\-$#]*$")


@dataclass(frozen=True)
class Login:
    user: str
    dsn: str
    password: str | None = None   # only when pasted as user/password@dsn; never stored


def dsn_kind(dsn: str) -> str:
    """'descriptor' | 'easy' | 'alias' | 'invalid'."""
    d = dsn.strip()
    if d.startswith("("):
        return "descriptor" if d.count("(") == d.count(")") else "invalid"
    if _EASY.match(d):
        return "easy"
    if _ALIAS.match(d):
        return "alias"
    return "invalid"


def split_login(user: str, dsn: str) -> Login:
    """Accept 'user@dsn' (or 'user/password@dsn') typed in either the user or the connect-string box.

    A descriptor starting with '(' is never split. The password part, if any, is returned separately
    so the caller can treat it as a secret.
    """
    user, dsn = (user or "").strip(), (dsn or "").strip()

    def cut(text: str) -> tuple[str, str | None, str] | None:
        if "@" not in text or text.startswith("("):
            return None
        head, tail = text.split("@", 1)
        if not head or not tail:
            return None
        pw = None
        if "/" in head:
            head, pw = head.split("/", 1)
        return head, (pw or None), tail

    if (c := cut(dsn)) is not None:          # pasted into the connect-string box
        head, pw, tail = c
        return Login(user or head, tail, pw)
    if not dsn and (c := cut(user)) is not None:   # typed into the user box, connect string empty
        head, pw, tail = c
        return Login(head, tail, pw)
    return Login(user, dsn)


def normalise_user(user: str) -> str:
    """Oracle folds unquoted names to upper case; keep quoted names as typed."""
    u = user.strip()
    return u if u.startswith('"') else u.upper()
