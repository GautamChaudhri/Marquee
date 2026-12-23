"""The outbound proxy as the Settings page saves it: the plain values in the settings store,
the password encrypted beside them and kept for one proxy address, and the test."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from marquee.db.models import AppSetting
from marquee.integrations import http_proxy
from marquee.library import app_settings, proxy_settings

PASSWORD = "proxy-pass-7781"
ON = {"proxy_enabled": True, "proxy_host": "proxy.example.com", "proxy_port": 3128}

pytestmark = pytest.mark.db


async def _stored(session: AsyncSession) -> Any:
    return await session.scalar(
        select(AppSetting.value).where(AppSetting.key == proxy_settings.PASSWORD_KEY)
    )


async def test_nothing_saved_means_no_proxy(db_session: AsyncSession) -> None:
    assert await proxy_settings.current(db_session) is None
    values = await app_settings.read_all(db_session)
    assert (values["proxy_enabled"], values["proxy_port"], values["proxy_bypass_local"]) == (
        False,
        8080,
        True,
    )
    assert await proxy_settings.password_state(db_session) == proxy_settings.PasswordState(
        False, ""
    )


async def test_the_proxy_on_needs_a_host(db_session: AsyncSession) -> None:
    with pytest.raises(app_settings.SettingError, match="^Address: Required$"):
        await proxy_settings.save(db_session, {"proxy_enabled": True})
    with pytest.raises(app_settings.SettingError, match="^Address: "):
        await proxy_settings.save(db_session, {"proxy_host": "http://proxy.example.com"})


async def test_a_saved_proxy_applies_with_its_ignored_list(db_session: AsyncSession) -> None:
    await proxy_settings.save(
        db_session,
        {**ON, "proxy_ignored": " *.Corp.Example, radarr.example.com", "proxy_username": "m"},
    )
    proxy = await proxy_settings.current(db_session)
    assert proxy is not None
    assert (proxy.url, proxy.username, proxy.password) == (
        "http://proxy.example.com:3128",
        "m",
        None,
    )
    assert proxy.ignored == ("*.corp.example", "radarr.example.com")
    assert proxy.bypass_local is True
    await proxy_settings.save(db_session, {"proxy_enabled": False})
    assert await proxy_settings.current(db_session) is None


async def test_the_password_is_kept_encrypted_with_its_end_and_its_address(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await proxy_settings.save(db_session, ON, PASSWORD)
    stored = await _stored(db_session)
    assert PASSWORD not in str(stored)
    assert stored["hint"] == "7781"
    assert stored["address"] == "http://proxy.example.com:3128"
    assert PASSWORD not in caplog.text
    proxy = await proxy_settings.current(db_session)
    assert proxy is not None and proxy.password == PASSWORD
    assert await proxy_settings.password_state(db_session) == proxy_settings.PasswordState(
        True, "7781"
    )


async def test_a_new_address_needs_the_password_again(db_session: AsyncSession) -> None:
    await proxy_settings.save(db_session, ON, PASSWORD)
    for moved in (
        {"proxy_host": "other.example.com"},
        {"proxy_port": 8080},
        {"proxy_kind": "https"},
    ):
        with pytest.raises(app_settings.SettingError, match="enter the password again"):
            await proxy_settings.save(db_session, moved)
        await db_session.rollback()
    # Other values change freely.
    await proxy_settings.save(db_session, {"proxy_username": "someone"})
    # A new password moves with the address; an empty one removes it.
    await proxy_settings.save(db_session, {"proxy_host": "other.example.com"}, "another-pass-1")
    proxy = await proxy_settings.current(db_session)
    assert proxy is not None and proxy.password == "another-pass-1"
    await proxy_settings.save(db_session, {"proxy_port": 9090}, "")
    assert await _stored(db_session) is None
    proxy = await proxy_settings.current(db_session)
    assert proxy is not None and (proxy.port, proxy.password) == (9090, None)


async def test_a_password_kept_for_another_address_is_never_sent(db_session: AsyncSession) -> None:
    await proxy_settings.save(db_session, ON, PASSWORD)
    stored = await _stored(db_session)
    await db_session.execute(
        update(AppSetting)
        .where(AppSetting.key == proxy_settings.PASSWORD_KEY)
        .values(value={**stored, "address": "http://elsewhere.example:3128"})
    )
    await db_session.commit()
    proxy = await proxy_settings.current(db_session)
    assert proxy is not None and proxy.password is None


async def test_an_unreadable_password_is_left_out(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    await proxy_settings.save(db_session, ON, PASSWORD)
    stored = await _stored(db_session)
    await db_session.execute(
        update(AppSetting)
        .where(AppSetting.key == proxy_settings.PASSWORD_KEY)
        .values(value={**stored, "secret": "not-a-token"})
    )
    await db_session.commit()
    proxy = await proxy_settings.current(db_session)
    assert proxy is not None and proxy.password is None
    assert "cannot be decrypted" in caplog.text


async def test_a_password_with_a_control_character_is_refused(db_session: AsyncSession) -> None:
    with pytest.raises(
        app_settings.SettingError, match="^Password: Control characters not allowed$"
    ):
        await proxy_settings.save(db_session, ON, "pass\nword")


async def test_the_test_uses_the_kept_password_only_at_its_address(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    tried: list[http_proxy.ProxySettings] = []

    async def fake(proxy: http_proxy.ProxySettings) -> str | None:
        tried.append(proxy)
        return None

    monkeypatch.setattr(http_proxy, "try_proxy", fake)
    await proxy_settings.save(db_session, {**ON, "proxy_ignored": "a.example"}, PASSWORD)
    typed = {"kind": "http", "host": "proxy.example.com", "port": 3128, "username": "m"}
    assert await proxy_settings.try_typed(db_session, typed) is None
    await proxy_settings.try_typed(db_session, {**typed, "port": 3129})
    await proxy_settings.try_typed(db_session, {**typed, "password": "typed-pass-1"})
    # Empty: the form removes the kept one, so the test goes without it.
    await proxy_settings.try_typed(db_session, {**typed, "password": ""})
    assert [proxy.password for proxy in tried] == [PASSWORD, None, "typed-pass-1", None]
    # The test asks through the proxy whatever the lists say.
    assert tried[0].ignored == () and tried[0].bypass_local is False
    with pytest.raises(app_settings.SettingError, match="^Address: "):
        await proxy_settings.try_typed(db_session, {**typed, "host": "a b"})
