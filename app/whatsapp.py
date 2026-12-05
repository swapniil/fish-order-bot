"""Thin client for the WhatsApp Cloud API (Graph API)."""
from __future__ import annotations
import logging

import httpx

from .config import settings

log = logging.getLogger(__name__)


class WhatsAppError(Exception):
    def __init__(self, status: int, body: dict | str):
        self.status, self.body = status, body
        code = body.get("error", {}).get("code") if isinstance(body, dict) else None
        self.code = code
        super().__init__(f"WhatsApp API {status}: {body}")


def _trim(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


class WhatsAppClient:
    def __init__(self):
        self.base = f"https://graph.facebook.com/{settings.WA_API_VERSION}/{settings.WA_PHONE_NUMBER_ID}"

    def _headers(self):
        return {"Authorization": f"Bearer {settings.WA_TOKEN}"}

    def _post(self, payload: dict) -> dict:
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", **payload}
        r = httpx.post(f"{self.base}/messages", json=payload, headers=self._headers(), timeout=30)
        try:
            body = r.json()
        except Exception:
            body = r.text
        if r.status_code >= 300:
            raise WhatsAppError(r.status_code, body)
        return body

    # ---- message types ----
    def text(self, to: str, body: str):
        return self._post({"to": to, "type": "text", "text": {"body": _trim(body, 4096)}})

    def buttons(self, to: str, body: str, buttons: list[tuple[str, str]], header: str = ""):
        """Up to 3 reply buttons: [(id, title<=20 chars)]."""
        inter = {
            "type": "button",
            "body": {"text": _trim(body, 1024)},
            "action": {"buttons": [
                {"type": "reply", "reply": {"id": bid, "title": _trim(title, 20)}}
                for bid, title in buttons[:3]
            ]},
        }
        if header:
            inter["header"] = {"type": "text", "text": _trim(header, 60)}
        return self._post({"to": to, "type": "interactive", "interactive": inter})

    def list(self, to: str, body: str, button: str, rows: list[tuple[str, str, str]], header: str = ""):
        """Up to 10 rows: [(id, title<=24, description<=72)]."""
        inter = {
            "type": "list",
            "body": {"text": _trim(body, 4096)},
            "action": {
                "button": _trim(button, 20),
                "sections": [{"title": "Options", "rows": [
                    {"id": rid, "title": _trim(t, 24), **({"description": _trim(d, 72)} if d else {})}
                    for rid, t, d in rows[:10]
                ]}],
            },
        }
        if header:
            inter["header"] = {"type": "text", "text": _trim(header, 60)}
        return self._post({"to": to, "type": "interactive", "interactive": inter})

    def upload_media(self, data: bytes, filename: str, mime: str = "application/pdf") -> str:
        r = httpx.post(
            f"{self.base}/media",
            headers=self._headers(),
            data={"messaging_product": "whatsapp", "type": mime},
            files={"file": (filename, data, mime)},
            timeout=60,
        )
        if r.status_code >= 300:
            raise WhatsAppError(r.status_code, r.json() if r.content else r.text)
        return r.json()["id"]

    def document(self, to: str, media_id: str, filename: str, caption: str = ""):
        return self._post({"to": to, "type": "document",
                           "document": {"id": media_id, "filename": filename, "caption": _trim(caption, 1024)}})

    def template(self, to: str, name: str, lang: str, components: list | None = None):
        tpl = {"name": name, "language": {"code": lang}}
        if components:
            tpl["components"] = components
        return self._post({"to": to, "type": "template", "template": tpl})


class FakeWhatsApp:
    """Records messages instead of sending. Used in tests and when WA_TOKEN is empty."""

    def __init__(self):
        self.sent: list[dict] = []

    def _rec(self, kind, to, **kw):
        self.sent.append({"kind": kind, "to": to, **kw})
        log.info("[fake-whatsapp] %s -> %s %s", kind, to, kw.get("body", kw.get("name", "")))
        return {"messages": [{"id": f"fake.{len(self.sent)}"}]}

    def text(self, to, body):
        return self._rec("text", to, body=body)

    def buttons(self, to, body, buttons, header=""):
        return self._rec("buttons", to, body=body, buttons=buttons)

    def list(self, to, body, button, rows, header=""):
        return self._rec("list", to, body=body, rows=rows)

    def upload_media(self, data, filename, mime="application/pdf"):
        self._rec("upload", "-", filename=filename, size=len(data))
        return "fake-media-id"

    def document(self, to, media_id, filename, caption=""):
        return self._rec("document", to, filename=filename, body=caption)

    def template(self, to, name, lang, components=None):
        return self._rec("template", to, name=name, components=components)


_client = None


def client():
    global _client
    if _client is None:
        _client = WhatsAppClient() if settings.WA_TOKEN else FakeWhatsApp()
    return _client


def set_client(c):
    global _client
    _client = c
