"""Isolated session and Telegram file boundary tests."""
import asyncio
import base64
from io import BytesIO
import os

import httpx
from PIL import Image

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/test_db")
os.environ.setdefault("SECRET_KEY", "test-secret-key")

from app import main
from app.core import auth_rate_limit
from app.core.auth_session import create_session_token
from app.services import discipline, telegram_avatar as avatar


def test_avatar_is_session_scoped_and_private(monkeypatch):
    calls = []

    async def limit(uid, policy):
        calls.append((uid, policy.name))

    monkeypatch.setattr(auth_rate_limit, "check_user", limit)
    monkeypatch.setattr(avatar, "read_avatar", lambda uid: calls.append(uid) or None)
    monkeypatch.setenv(discipline.ENV_FLAG, "900000101")

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as c:
            path = "/auth/me/avatar?user_id=900000102"
            assert (await c.get(path)).status_code == 401
            for uid, status in [("900000102", 404), ("900000101", 200)]:
                headers = {"Authorization": f"Bearer {create_session_token(uid)}"}
                result = await c.get(path, headers=headers)
                assert result.status_code == status
                assert result.headers["cache-control"] == "private, no-store"
            assert result.json() == {"jpeg": None}
            monkeypatch.setenv(discipline.ENV_FLAG, "all")
            assert (await c.get(path, headers=headers)).status_code == 404
    asyncio.run(run())
    assert calls == [("900000101", "founder_avatar"), "900000101"]


def test_only_small_current_photo_and_fixed_download_path(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "synthetic")
    out = BytesIO()
    Image.new("RGB", (300, 300)).save(out, "JPEG")
    path = "photos/file_1.jpg"

    def request(url, payload=None):
        if url.endswith("getUserProfilePhotos"):
            assert payload == {"user_id": 123, "limit": 1}
            return {"photos": [[{"width": n, "height": n, "file_id": str(n)} for n in (640, 160)]]}
        if url.endswith("getFile"):
            assert payload == {"file_id": "160"}
            return {"file_path": path}
        assert url == "/file/botsynthetic/photos/file_1.jpg"
        return out.getvalue()

    monkeypatch.setattr(avatar, "_request", request)
    assert Image.open(BytesIO(base64.b64decode(avatar.read_avatar("123")))).size == (160, 160)
    for path in ("https://invalid.example/a.jpg", "photos/../x.jpg", "photos/file.svg"):
        assert avatar.read_avatar("123") is None
    monkeypatch.setattr(avatar, "_request", lambda *a: {"photos": []})
    assert avatar.read_avatar("123") is None

    def failure(*args):
        raise TimeoutError()

    monkeypatch.setattr(avatar, "_request", failure)
    assert avatar.read_avatar("123") is None
