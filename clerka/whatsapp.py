"""Meta WhatsApp Cloud API client with persistent HTTP connection pooling."""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger("clerka.whatsapp")


def verify_webhook_signature(
    raw_body: bytes, signature_header: Optional[str], app_secret: Optional[str]
) -> bool:
    """Validate Meta's X-Hub-Signature-256 header when WHATSAPP_APP_SECRET is configured."""
    if not app_secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    provided = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(expected, provided)


class WhatsAppClient:
    """Async client for Meta WhatsApp Cloud API (reuses pooled TCP/TLS connections for speed)."""

    def __init__(
        self,
        access_token: Optional[str] = None,
        phone_number_id: Optional[str] = None,
        api_version: Optional[str] = None,
    ) -> None:
        self.access_token = access_token or os.getenv("WHATSAPP_ACCESS_TOKEN", "")
        self.phone_number_id = phone_number_id or os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
        self.api_version = api_version or os.getenv("WHATSAPP_API_VERSION", "v22.0")
        self.base_url = f"https://graph.facebook.com/{self.api_version}"
        self._http: Optional[httpx.AsyncClient] = None

    @property
    def is_configured(self) -> bool:
        return bool(
            self.access_token
            and self.phone_number_id
            and "your_" not in self.access_token
            and "your_" not in self.phone_number_id
        )

    def _client(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(
                timeout=30.0,
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
            )
        return self._http

    async def close(self) -> None:
        if self._http is not None and not self._http.is_closed:
            await self._http.aclose()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    async def download_media(self, media_id: str) -> tuple[bytes, str]:
        """Fetch media download URL from Meta and return (audio_bytes, mime_type)."""
        if not self.is_configured:
            raise RuntimeError(
                "WhatsApp credentials missing. Set WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID in .env."
            )

        client = self._client()
        auth_header = {"Authorization": f"Bearer {self.access_token}"}

        last_err: Optional[Exception] = None
        for attempt in range(2):
            try:
                meta_resp = await client.get(
                    f"{self.base_url}/{media_id}", headers=auth_header, timeout=12.0
                )
                meta_resp.raise_for_status()
                meta_json = meta_resp.json()
                media_url = meta_json["url"]
                mime_type = meta_json.get("mime_type", "audio/ogg")

                file_resp = await client.get(media_url, headers=auth_header, timeout=15.0)
                file_resp.raise_for_status()
                return file_resp.content, mime_type
            except httpx.TimeoutException as exc:
                last_err = exc
                logger.warning("Meta media download timed out (attempt %d/2)", attempt + 1)
                if attempt == 1:
                    raise
        raise RuntimeError(f"Failed downloading media {media_id}: {last_err}")

    async def send_text_message(
        self,
        to: str,
        body: str,
        reply_to_message_id: Optional[str] = None,
    ) -> dict:
        """Send a single WhatsApp text reply to a trader."""
        if not self.is_configured:
            raise RuntimeError(
                "WhatsApp credentials missing. Set WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID in .env."
            )

        payload: dict = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "text",
            "text": {
                "preview_url": False,
                "body": body,
            },
        }
        if reply_to_message_id:
            payload["context"] = {"message_id": reply_to_message_id}

        resp = await self._client().post(
            f"{self.base_url}/{self.phone_number_id}/messages",
            headers=self._headers(),
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()

    async def send_cta_url_message(
        self,
        to: str,
        body: str,
        button_text: str,
        url: str,
        footer: Optional[str] = None,
        reply_to_message_id: Optional[str] = None,
    ) -> dict:
        """Send a clean WhatsApp message with a native clickable CTA button (hides raw URLs)."""
        if not self.is_configured:
            raise RuntimeError(
                "WhatsApp credentials missing. Set WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID in .env."
            )

        interactive: dict = {
            "type": "cta_url",
            "body": {"text": body},
            "action": {
                "name": "cta_url",
                "parameters": {
                    "display_text": button_text[:20],
                    "url": url,
                },
            },
        }
        if footer:
            interactive["footer"] = {"text": footer[:60]}

        payload: dict = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to,
            "type": "interactive",
            "interactive": interactive,
        }
        if reply_to_message_id:
            payload["context"] = {"message_id": reply_to_message_id}

        resp = await self._client().post(
            f"{self.base_url}/{self.phone_number_id}/messages",
            headers=self._headers(),
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()

    async def send_template_message(
        self,
        to: str,
        template_name: str = "hello_world",
        language_code: str = "en_US",
    ) -> dict:
        """Send a pre-approved Meta template (e.g., hello_world) to open a chat with a new shop."""
        if not self.is_configured:
            raise RuntimeError(
                "WhatsApp credentials missing. Set WHATSAPP_ACCESS_TOKEN and WHATSAPP_PHONE_NUMBER_ID."
            )

        payload = {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language_code},
            },
        }
        resp = await self._client().post(
            f"{self.base_url}/{self.phone_number_id}/messages",
            headers=self._headers(),
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()

    async def mark_as_read(self, message_id: str) -> None:
        """Send blue read-receipt ticks + native WhatsApp 'typing...' indicator immediately."""
        if not self.is_configured:
            return
        payload = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
            "typing_indicator": {"type": "text"},
        }
        try:
            await self._client().post(
                f"{self.base_url}/{self.phone_number_id}/messages",
                headers=self._headers(),
                json=payload,
            )
        except Exception as exc:
            logger.debug("Could not mark message %s as read: %s", message_id, exc)
