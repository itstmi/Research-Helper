"""Gmail for live reviews: sign-in with Google, send from the researcher's own mailbox,
and read replies only in the threads the agents started."""
import base64
import logging
import os
import time
from urllib.parse import urlencode

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from research_helper import web

log = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SCOPES = [SEND_SCOPE, READ_SCOPE]


class GmailError(RuntimeError):
    """A Gmail call failed. RuntimeError so the agents keep the email as a draft instead of crashing."""


class GmailRevoked(GmailError):
    """Google no longer accepts the stored token: the researcher removed access or it expired."""


class TokenBox:
    """Encrypts refresh tokens at rest with AES-GCM. The key lives only in backend/.env."""

    def __init__(self, key_b64):
        key = base64.b64decode(key_b64) if key_b64 else b""
        if len(key) != 32:
            raise ValueError("TOKEN_KEY must be 32 random bytes in base64")
        self.aead = AESGCM(key)

    def seal(self, text):
        nonce = os.urandom(12)
        return base64.b64encode(nonce + self.aead.encrypt(nonce, text.encode(), b"gmail")).decode()

    def open(self, sealed):
        try:
            raw = base64.b64decode(sealed)
            return self.aead.decrypt(raw[:12], raw[12:], b"gmail").decode()
        except (InvalidTag, ValueError) as error:
            # TOKEN_KEY changed or the row is damaged: treat it like a removed connection.
            raise GmailRevoked("The stored Gmail token cannot be read, connect Gmail again") from error


class Gmail:
    def __init__(self, client_id, client_secret, redirect_uri, token_key, timeout=20):
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        try:
            self.box = TokenBox(token_key)
        except ValueError:
            self.box = None
        self.http = web.client(timeout=timeout)
        self._access = {}  # researcher id -> (access token, expires at)

    @property
    def configured(self):
        return bool(self.client_id and self.client_secret and self.box)

    # Sign-in

    def auth_url(self, state, login_hint=None):
        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
        if login_hint:
            params["login_hint"] = login_hint
        return f"{AUTH_URL}?{urlencode(params)}"

    def _post(self, url, data):
        try:
            return self.http.post(url, data=data)
        except httpx.HTTPError as error:
            raise GmailError(f"Could not reach Google ({type(error).__name__})") from error

    @staticmethod
    def _json(response):
        try:
            return response.json()
        except ValueError:
            return {}

    def exchange(self, code):
        response = self._post(TOKEN_URL, {
            "code": code, "client_id": self.client_id, "client_secret": self.client_secret,
            "redirect_uri": self.redirect_uri, "grant_type": "authorization_code",
        })
        if response.status_code != 200:
            raise GmailError(f"Google did not accept the sign-in ({response.status_code})")
        return self._json(response)

    @staticmethod
    def has_all_scopes(tokens):
        granted = set(tokens.get("scope", "").split())
        return all(scope in granted for scope in SCOPES)

    def revoke(self, refresh_token):
        try:
            self._post(REVOKE_URL, {"token": refresh_token})
        except GmailError:
            log.warning("Could not reach Google to revoke a token, it was deleted here anyway")

    # Tokens

    def seal(self, refresh_token):
        return self.box.seal(refresh_token)

    def refresh_token(self, account):
        return self.box.open(account["refresh_token"])

    def access_token(self, account):
        cached = self._access.get(account["researcher_id"])
        if cached and cached[1] > time.time() + 60:
            return cached[0]
        response = self._post(TOKEN_URL, {
            "refresh_token": self.refresh_token(account), "client_id": self.client_id,
            "client_secret": self.client_secret, "grant_type": "refresh_token",
        })
        if response.status_code == 400 and self._json(response).get("error") == "invalid_grant":
            self._access.pop(account["researcher_id"], None)
            raise GmailRevoked("Google no longer accepts this Gmail connection")
        if response.status_code != 200:
            raise GmailError(f"Could not refresh the Gmail sign-in ({response.status_code})")
        data = self._json(response)
        if "access_token" not in data:
            raise GmailError("Google sent an empty token")
        self._access[account["researcher_id"]] = (data["access_token"], time.time() + data.get("expires_in", 3600))
        return data["access_token"]

    def forget(self, researcher_id):
        self._access.pop(researcher_id, None)

    # Gmail API

    def _call(self, method, path, access, **kwargs):
        try:
            response = self.http.request(method, f"{API}{path}", headers={"Authorization": f"Bearer {access}"}, **kwargs)
        except httpx.HTTPError as error:
            raise GmailError(f"Could not reach Gmail ({type(error).__name__})") from error
        if response.status_code == 401:
            raise GmailRevoked("Gmail refused the sign-in")
        if response.status_code >= 400:
            raise GmailError(f"Gmail answered {response.status_code} for {path.split('?')[0]}")
        return self._json(response)

    def profile_email(self, access):
        return self._call("GET", "/profile", access)["emailAddress"]

    def send(self, access, raw_message, thread_id=None):
        body = {"raw": base64.urlsafe_b64encode(raw_message).decode()}
        if thread_id:
            body["threadId"] = thread_id
        return self._call("POST", "/messages/send", access, json=body)

    def message_header(self, access, message_id, name):
        """Best effort. Returns None if Gmail cannot answer, so a sent email is never treated as unsent."""
        try:
            data = self._call("GET", f"/messages/{message_id}?format=metadata&metadataHeaders={name}", access)
        except GmailError:
            return None
        for header in data.get("payload", {}).get("headers", []):
            if header["name"].lower() == name.lower():
                return header["value"]
        return None

    def thread(self, access, thread_id):
        return self._call("GET", f"/threads/{thread_id}?format=full", access)

    def attachment(self, access, message_id, attachment_id):
        data = self._call("GET", f"/messages/{message_id}/attachments/{attachment_id}", access)
        return base64.urlsafe_b64decode(data["data"])


def read_message(message):
    """Pull sender, subject, plain text and attachment references out of a Gmail API message."""
    payload = message.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    texts, htmls, attachments = [], [], []

    def walk(part):
        mime = part.get("mimeType", "")
        body = part.get("body", {})
        if part.get("filename") and body.get("attachmentId"):
            attachments.append({"name": part["filename"], "id": body["attachmentId"]})
        elif mime in ("text/plain", "message/delivery-status") and body.get("data"):
            # A delivery report (RFC 3464) names the address that failed and whether it failed for good.
            texts.append(base64.urlsafe_b64decode(body["data"]).decode("utf-8", "replace"))
        elif mime == "text/html" and body.get("data"):
            htmls.append(base64.urlsafe_b64decode(body["data"]).decode("utf-8", "replace"))
        for child in part.get("parts", []) or []:
            walk(child)

    walk(payload)
    text = "\n".join(texts)
    if not text and htmls:
        import re
        text = re.sub(r"<[^>]+>", " ", "\n".join(htmls))
        text = re.sub(r"[ \t]+", " ", text)
    return {
        "from": headers.get("from", ""),
        "subject": headers.get("subject", ""),
        "text": text.strip()[:20000],
        "attachments": attachments,
    }
