"""Who is calling, and what may they do.

People sign in with Google and must be on the user list. Programs use API tokens and can never approve.
The chat widget uses a short-lived token that the host site's own server asked for.
"""
import hashlib
import hmac
import os
import re
import secrets
import time
from dataclasses import dataclass
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import func, select

from ngont.control.db import TENANT, ApiToken, User, WidgetSite, aware, now, session

EVERYONE = {"read", "chat", "propose"}
ROLES = {
    "viewer": EVERYONE,
    "editor": EVERYONE | {"submit"},
    "approver": EVERYONE | {"approve"},
    "auditor": {"read", "audit"},
    "admin": EVERYONE | {"submit", "approve", "audit", "manage"},
}
COOKIE, HOURS = "ngont_session", 10
EMAIL = re.compile(r"^[^@\s:]+@[^@\s:]+\.[^@\s:]+$")              # no colon: "token:" and "widget:" name other callers
in_cloud = lambda: bool(os.environ.get("K_SERVICE"))
_dev_key = secrets.token_hex(32)


def key(purpose: str) -> str:
    root = os.environ.get("NGONT_SESSION_KEY", "")
    if not root:
        if in_cloud():
            raise RuntimeError("NGONT_SESSION_KEY is not set")
        root = _dev_key
    return hmac.new(root.encode(), purpose.encode(), hashlib.sha256).hexdigest()


@dataclass
class Who:
    email: str
    role: str
    via: str                     # session | token | widget
    channel: str = "control-plane"

    @property
    def actor(self) -> str:
        """The name on changes and in the audit log. A host site vouches for a widget user, so that is not proof of a second person."""
        return f"{self.channel}:{self.email}" if self.via == "widget" else self.email

    @property
    def can(self) -> set[str]:
        if self.via == "widget":
            return {"chat", "propose"} & ROLES[self.role]
        if self.via == "token":
            return ROLES[self.role] - {"approve", "manage"}        # a program never approves
        return ROLES[self.role]


def seed_admins() -> None:
    """NGONT_ADMIN_EMAILS only fills an empty user list, so it cannot bring back a removed admin."""
    with session() as s:
        if s.scalar(select(func.count(User.id)).where(User.tenant == TENANT)):
            return
        for e in filter(None, (x.strip().lower() for x in os.environ.get("NGONT_ADMIN_EMAILS", "").split(","))):
            s.add(User(email=e, role="admin"))


def google_email(credential: str) -> str:
    from google.auth.transport import requests
    from google.oauth2 import id_token

    try:
        claims = id_token.verify_oauth2_token(credential, requests.Request(), os.environ["GOOGLE_CLIENT_ID"])
    except ValueError:
        raise HTTPException(401, "Google sign-in was not valid. Try again.")
    if not claims.get("email_verified"):
        raise HTTPException(401, "This Google account has no verified email.")
    return claims["email"].lower()


def user_of(email: str) -> User | None:
    with session() as s:
        return s.scalar(select(User).where(User.tenant == TENANT, User.email == email, User.active))


def make_session(email: str) -> str:
    return jwt.encode({"sub": email, "ten": TENANT, "exp": int(time.time()) + HOURS * 3600}, key("session"), "HS256")


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def site_key(site: WidgetSite) -> str:
    """The host site's signing key. Derived, so it is not stored anywhere here."""
    return key(f"site:{site.id}:{site.key_version}")


def make_widget_token(email: str, site_id: int) -> str:
    return jwt.encode({"sub": email, "site": site_id, "ten": TENANT, "exp": int(time.time()) + 3600}, key("widget"), "HS256")


def who(request: Request) -> Who:
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if bearer.startswith("ngont_"):
        with session() as s:
            t = s.scalar(select(ApiToken).where(ApiToken.tenant == TENANT, ApiToken.digest == digest(bearer), ~ApiToken.revoked))
            if t and aware(t.expires_at) > now():
                return Who(f"token:{t.id}:{t.name}", t.role, "token", "api")
        raise HTTPException(401, "This API token is not valid.")
    if bearer:
        try:
            c = jwt.decode(bearer, key("widget"), ["HS256"], options={"require": ["exp", "sub"]})
        except jwt.PyJWTError:
            raise HTTPException(401, "The chat session ended. Reload the page.")
        with session() as s:
            site = s.get(WidgetSite, c["site"]) if c["site"] else None
        if c["ten"] != TENANT or (c["site"] and not (site and site.active)):
            raise HTTPException(401, "This site may no longer use the chat.")
        user = user_of(c["sub"])
        if not user:
            raise HTTPException(401, "This account has no access.")
        return Who(user.email, user.role, "widget", f"widget:{c['site']}")
    try:
        c = jwt.decode(request.cookies.get(COOKIE, ""), key("session"), ["HS256"], options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        raise HTTPException(401, "Sign in first.")
    if request.method not in ("GET", "HEAD") and request.headers.get("x-ngont") != "1":
        raise HTTPException(403, "This request did not come from the control plane.")       # blocks cross-site forms
    user = user_of(c["sub"]) if c["ten"] == TENANT else None
    if not user:
        raise HTTPException(401, "This account has no access.")
    return Who(user.email, user.role, "session")


def need(perm: str):
    def check(w: Who = Depends(who)) -> Who:
        if perm not in w.can:
            raise HTTPException(403, f"Your role ({w.role}) cannot do this.")
        return w
    return check


def verify_google_caller(request: Request) -> None:
    """Cloud Tasks and Cloud Scheduler sign their calls. Nobody else may start a job."""
    from google.auth.transport import requests
    from google.oauth2 import id_token

    try:
        c = id_token.verify_oauth2_token(request.headers.get("authorization", "").removeprefix("Bearer "), requests.Request(),
                                         os.environ["PUBLIC_URL"])
    except (ValueError, KeyError):
        raise HTTPException(401, "not a signed Google call")
    if not c.get("email_verified") or c.get("email") != os.environ.get("INVOKER_SA"):
        raise HTTPException(403, "wrong caller")


def new_token(name: str, role: str, days: int, by: str) -> tuple[ApiToken, str]:
    raw = "ngont_" + secrets.token_urlsafe(32)
    return ApiToken(name=name, role=role, digest=digest(raw), expires_at=now() + timedelta(days=days), created_by=by), raw
