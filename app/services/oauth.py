"""Најава преку Google (OAuth2 / OpenID Connect) со Authlib.

Се вклучува само ако во околината постојат GOOGLE_CLIENT_ID и GOOGLE_CLIENT_SECRET.
Без нив копчето „Најави се со Google“ не се прикажува, а најавата со лозинка работи како и досега.
"""
import os
from typing import Optional

from authlib.integrations.starlette_client import OAuth

GOOGLE_CONF_URL = "https://accounts.google.com/.well-known/openid-configuration"
_oauth: Optional[OAuth] = None


def enabled() -> bool:
    return bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))


def google():
    global _oauth
    if _oauth is None:
        _oauth = OAuth()
        _oauth.register(
            name="google",
            client_id=os.getenv("GOOGLE_CLIENT_ID"),
            client_secret=os.getenv("GOOGLE_CLIENT_SECRET"),
            server_metadata_url=GOOGLE_CONF_URL,
            client_kwargs={"scope": "openid email profile"},
        )
    return _oauth.google
