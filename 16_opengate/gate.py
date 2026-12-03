"""
The gate's question, and who is allowed to see what.

A camera reads a plate and the gate asks: is this a paying member? The answer has to come back before the
driver notices, so it is two small queries over three indexes and no scan of the tables.

Locally a signed token says who is asking. It is a stand-in made by hand: one shared key, with no key
rotation, no audience and no way to withdraw a token. On Azure the token comes from Microsoft Entra ID,
which has all of those, and the rule for what each role may see stays the same.
"""

import base64
import hashlib
import hmac
import json


FIND_MEMBER = "SELECT m.member_id, m.cancelled FROM plates p JOIN members m USING (member_id) WHERE p.plate = ?"
PAID_BY_MONTH = """SELECT MAX(status = 'approved') FROM membership_charges WHERE member_id = ?
                   GROUP BY strftime('%Y-%m', charge_date) ORDER BY strftime('%Y-%m', charge_date) DESC"""


def months_unpaid(db, member_id):
    """How many of the member's latest billed months in a row went unpaid. 0 if the latest month was paid.
    A month counts as paid if any attempt to charge the card went through."""
    return unpaid_run(paid for (paid,) in db.execute(PAID_BY_MONTH, (member_id,)))


def unpaid_run(months):
    """Count the unpaid months at the front of a list that has the newest month first."""
    count = 0
    for paid in months:
        if paid:
            break
        count += 1
    return count


def decide(db, plate):
    """What the gate should do for this plate: open, ask the driver to pay, or send them to the attendant."""
    return verdict(db.execute(FIND_MEMBER, (plate,)).fetchone(), lambda member_id: months_unpaid(db, member_id))


def verdict(member, unpaid_months):
    """The gate's rule, apart from any database. `member` is (member_id, cancelled) or None when the plate is
    unknown. `unpaid_months(member_id)` is asked only for a live member. pg_store.py uses this same rule."""
    if member is None:
        return {"answer": "pay", "reason": "not a member", "member_id": None}
    member_id, cancelled = member
    if cancelled is not None:  # any date counts: the made-up data has no cancellation set for a future day
        return {"answer": "pay", "reason": "membership cancelled", "member_id": member_id}
    unpaid = unpaid_months(member_id)
    if unpaid >= 2:  # the same line project 14's unpaid member check draws
        return {"answer": "attendant", "reason": f"card has failed {unpaid} months running", "member_id": member_id}
    return {"answer": "open", "reason": "member in good standing", "member_id": member_id}


# --- Who may see what ---------------------------------------------------------------

def sites_allowed(db, who):
    """The sites a person may see. A site manager sees one site, a regional manager a region, head office all."""
    role = who.get("role")
    if role == "head_office":
        return {site for (site,) in db.execute("SELECT site_id FROM sites")}
    if role == "regional":
        return {site for (site,) in db.execute("SELECT site_id FROM sites WHERE region = ?", (who.get("region"),))}
    if role == "site_manager" and who.get("site_id") is not None:
        return {who["site_id"]}
    return set()


def alerts_for(db, who, site_id=None):
    """The alerts this person may see, newest first. Asking for a site outside their own is refused,
    and the filter is part of the query, so a missing check cannot leak another site's rows."""
    allowed = sites_allowed(db, who)
    if site_id is not None:
        if site_id not in allowed:
            raise PermissionError(f"{who.get('role')} may not see site {site_id}")
        allowed = {site_id}
    if not allowed:
        return []
    marks = ", ".join("?" * len(allowed))
    rows = db.execute(f"""SELECT check_name, key, site_id, raised_at FROM alerts WHERE site_id IN ({marks})
                          ORDER BY raised_at DESC, check_name, key""", sorted(allowed))
    return [{"check": check, "key": key, "site_id": site, "raised_at": raised} for check, key, site, raised in rows]


# --- A local stand-in for a sign-in token -------------------------------------------

def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign(who, secret, expires):
    """A token saying who someone is, signed so it cannot be edited. `expires` is a Unix time."""
    body = _b64(json.dumps({**who, "exp": expires}, sort_keys=True).encode())
    return body + "." + _b64(hmac.new(secret, body.encode(), hashlib.sha256).digest())


def verify(token, secret, now):
    """Who the token says is asking. Raises PermissionError if it was edited, signed with another key, or is out of date."""
    try:
        body, signature = token.split(".")
        expected = _b64(hmac.new(secret, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("bad signature")
        who = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, TypeError) as problem:
        raise PermissionError("token is not valid") from problem
    if who.pop("exp", 0) <= now:
        raise PermissionError("token has expired")
    return who
