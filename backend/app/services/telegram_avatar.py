"""Read the signed-in founder's current small Telegram photo. No disk or shared cache."""
import base64
from http.client import HTTPSConnection, HTTPException
from io import BytesIO
import json
import os
import re

from PIL import Image

_MAX_BYTES = 256 * 1024


def _request(path, payload=None):
    # The bot token is part of the path. Keep it out of HTTP client request logs,
    # never follow redirects, and never accept an origin from the caller.
    conn = HTTPSConnection("api.telegram.org", timeout=3)
    try:
        if payload is None:
            conn.request("GET", path)
        else:
            conn.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            return None
        data = response.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            return None
        if payload is None:
            return data
        obj = json.loads(data)
        return obj["result"] if obj.get("ok") is True else None
    finally:
        conn.close()


def read_avatar(user_id: str) -> str | None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not token or not re.fullmatch(r"[1-9][0-9]{1,19}", user_id):
        return None
    try:
        photos = _request(f"/bot{token}/getUserProfilePhotos", {"user_id": int(user_id), "limit": 1})
        if not photos or not photos.get("photos"):
            return None
        size = min(photos["photos"][0], key=lambda item: item["width"] * item["height"])
        if size.get("file_size", 0) > _MAX_BYTES:
            return None
        file = _request(f"/bot{token}/getFile", {"file_id": size["file_id"]})
        if not file or not re.fullmatch(r"photos/[A-Za-z0-9_-]+\.jpe?g", file["file_path"], re.I):
            return None
        data = _request(f"/file/bot{token}/{file['file_path']}")
        if not data:
            return None
        with Image.open(BytesIO(data), formats=["JPEG"]) as image:
            if max(image.size) > 1024:
                return None
            image.thumbnail((160, 160))
            output = BytesIO()
            image.convert("RGB").save(output, format="JPEG", quality=88)
        return base64.b64encode(output.getvalue()).decode("ascii")
    except (OSError, HTTPException, TypeError, ValueError, KeyError, IndexError,
            AttributeError, Image.DecompressionBombError, OverflowError):
        # Absent/private photos and Telegram failures never invalidate sign-in.
        return None
