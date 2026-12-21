"""The outbound proxy as the Settings page saved it: the one place every reader gets it.

Its seven plain values live in the settings store (:mod:`marquee.library.app_settings`). Its
password lives beside them, in the ``app_settings`` row ``proxy_password``, encrypted with
the data folder's key (:mod:`marquee.fs.secrets`), with its last four characters and the
proxy address it was entered for. It is sent only to that address: a save that moves the
proxy elsewhere without a new password is refused, and a password stored for another
address is never used. No answer carries it.

Every reader asks when it needs the proxy (:func:`current`), so a save applies to the next
request without a restart.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.config import remember_secret
from marquee.db.models import AppSetting
from marquee.fs.secrets import SecretCipher, SecretUnreadableError, hint_of
from marquee.integrations import http_proxy
from marquee.integrations.http_proxy import ProxySettings
from marquee.library import app_settings

logger = logging.getLogger(__name__)

PASSWORD_KEY = "proxy_password"
PASSWORD_MAX = 512
KEYS = (
    "proxy_enabled",
    "proxy_kind",
    "proxy_host",
    "proxy_port",
    "proxy_username",
    "proxy_ignored",
    "proxy_bypass_local",
)
ADDRESS_KEYS = ("proxy_kind", "proxy_host", "proxy_port")
ADDRESS_CHANGED = "Proxy address changed: enter the password again, or remove it"


@dataclass(frozen=True)
class PasswordState:
    """What the page may know of the stored password."""

    set: bool
    hint: str


def address_of(values: Mapping[str, Any]) -> str:
    """The proxy address the values name, as a password is bound to it."""
    host = str(values["proxy_host"])
    host = f"[{host}]" if ":" in host else host
    return f"{values['proxy_kind']}://{host}:{values['proxy_port']}"


async def _password_row(session: AsyncSession) -> dict[str, Any] | None:
    value = await session.scalar(select(AppSetting.value).where(AppSetting.key == PASSWORD_KEY))
    if not isinstance(value, dict) or not isinstance(value.get("secret"), str):
        return None
    return value


async def password_state(session: AsyncSession) -> PasswordState:
    row = await _password_row(session)
    if row is None:
        return PasswordState(False, "")
    return PasswordState(True, str(row.get("hint") or ""))


def _check_password(password: str) -> str:
    if len(password) > PASSWORD_MAX:
        raise app_settings.SettingError(PASSWORD_KEY, f"proxy_password: at most {PASSWORD_MAX}")
    if any(ord(char) < 32 or ord(char) == 127 for char in password):
        raise app_settings.SettingError(PASSWORD_KEY, "proxy_password: no control character")
    return password


async def _stored_password_for(session: AsyncSession, address: str) -> str | None:
    """The stored password, when it was entered for ``address`` and can be read."""
    row = await _password_row(session)
    if row is None or row.get("address") != address:
        return None
    try:
        password = SecretCipher.from_key_file().decrypt(row["secret"].encode("ascii"))
    except (SecretUnreadableError, UnicodeEncodeError):
        logger.warning("PROXY | the stored password cannot be decrypted; it is not used")
        return None
    remember_secret(password)
    return password


def settings_from(values: Mapping[str, Any], password: str | None) -> ProxySettings:
    return ProxySettings(
        kind=values["proxy_kind"],
        host=values["proxy_host"],
        port=int(values["proxy_port"]),
        username=values["proxy_username"] or None,
        password=password,
        ignored=http_proxy.ignored_list(values["proxy_ignored"]),
        bypass_local=bool(values["proxy_bypass_local"]),
    )


async def current(session: AsyncSession) -> ProxySettings | None:
    """The proxy every outbound request uses now; None while it is off."""
    values = await app_settings.read_all(session)
    if not values["proxy_enabled"] or not values["proxy_host"]:
        return None
    return settings_from(values, await _stored_password_for(session, address_of(values)))


async def save(
    session: AsyncSession, changes: Mapping[str, Any], password: str | None = None
) -> dict[str, Any]:
    """Save ``changes`` like :func:`marquee.library.app_settings.save`, with the proxy's
    rules, and returns the effective values. ``password`` None keeps the stored one, ``""``
    removes it, anything else replaces it (for the address the values will name).

    Refused (:class:`~marquee.library.app_settings.SettingError`): the proxy on with no host,
    and an address changed while a password is stored and no new one is given.
    """
    checked = {key: app_settings.validate(key, value) for key, value in changes.items()}
    if password:
        _check_password(password)
    if not checked and password is None:
        return await app_settings.save(session, checked)
    await session.execute(select(func.pg_advisory_xact_lock(app_settings.SAVE_LOCK)))
    before = await app_settings.read_all(session)
    after = {**before, **checked}
    if after["proxy_enabled"] and not after["proxy_host"]:
        raise app_settings.SettingError("proxy_host", "proxy_host: needed while the proxy is on")
    moved = address_of(after) != address_of(before)
    stored = await _password_row(session)
    if password is None and stored is not None and moved:
        raise app_settings.SettingError(PASSWORD_KEY, ADDRESS_CHANGED)
    if password == "":
        if stored is not None:
            await session.execute(delete(AppSetting).where(AppSetting.key == PASSWORD_KEY))
            logger.info("SETTINGS | removed the proxy password")
    elif password is not None:
        remember_secret(password)
        value = {
            "secret": SecretCipher.from_key_file().encrypt(password).decode("ascii"),
            "hint": hint_of(password),
            "address": address_of(after),
        }
        await session.execute(
            insert(AppSetting)
            .values(key=PASSWORD_KEY, value=value)
            .on_conflict_do_update(
                index_elements=[AppSetting.key], set_={"value": value, "updated_at": func.now()}
            )
        )
        logger.info("SETTINGS | saved the proxy password")
    values = await app_settings.save(session, checked)
    # The store commits only when a value changed; a password alone is committed here.
    await session.commit()
    return values


async def try_typed(session: AsyncSession, typed: Mapping[str, Any]) -> str | None:
    """Test the proxy the page's form holds (``kind``, ``host``, ``port``, ``username``,
    ``password``): None when TMDB answered through it, else what failed. A ``password`` of
    None uses the stored one, but only for the address it was entered for; an empty one
    tests without a password (the form removes the stored one)."""
    values = {
        "proxy_kind": app_settings.validate("proxy_kind", typed["kind"]),
        "proxy_host": app_settings.validate("proxy_host", typed["host"]),
        "proxy_port": app_settings.validate("proxy_port", typed["port"]),
        "proxy_username": app_settings.validate("proxy_username", typed.get("username") or ""),
        "proxy_ignored": "",
        "proxy_bypass_local": False,
    }
    if not values["proxy_host"]:
        raise app_settings.SettingError("proxy_host", "proxy_host: enter the proxy's host")
    password = typed.get("password")
    if password is None:
        password = await _stored_password_for(session, address_of(values))
    elif password:
        _check_password(password)
        remember_secret(password)
    else:
        password = None
    await session.commit()
    return await http_proxy.try_proxy(settings_from(values, password))


async def resolve_with_own_engine() -> ProxySettings | None:
    """:func:`current` with an engine of its own, for a command (the doctor)."""
    from marquee.db.engine import create_engine, create_session_factory

    engine = create_engine()
    try:
        async with create_session_factory(engine)() as session:
            found = await current(session)
            await session.commit()
            return found
    finally:
        await engine.dispose()
