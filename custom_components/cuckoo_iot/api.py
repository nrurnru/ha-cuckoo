"""Read-only client for the Cuckoo cloud."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC
from email.utils import parsedate_to_datetime
from time import time
from urllib.parse import quote

import aiohttp

from .const import COGNITO_CLIENT_ID, COGNITO_URL

BASE_URL = "https://api.cuckooiot.com"
MAX_COOLDOWN = 3600
# Renew a little before the token actually expires to avoid racing the clock.
RENEW_MARGIN = 120


class CloudError(Exception):
    """Temporary cloud failure or invalid response."""


class AuthError(Exception):
    """Credentials rejected or expired."""


@dataclass
class Cooldown:
    """Share rate limits across requests and setup retries."""

    until: float = 0

    def defer(self, header: str) -> None:
        try:
            deadline = time() + int(header)
        except (ValueError, OverflowError):
            try:
                date = parsedate_to_datetime(header)
                if date.tzinfo is None:
                    date = date.replace(tzinfo=UTC)
                deadline = date.timestamp()
            except (ValueError, TypeError, OverflowError, OSError):
                deadline = time() + 60
        self.until = max(self.until, min(deadline, time() + MAX_COOLDOWN))

    @property
    def remaining(self) -> float | None:
        return max(0, self.until - time()) or None


@dataclass(frozen=True)
class Session:
    token: str = field(repr=False)
    expires_at: float

    def headers(self) -> dict:
        if time() >= self.expires_at:
            raise AuthError
        return {"Authorization": f"Bearer {self.token}", "language": "kr"}


@dataclass(frozen=True)
class Cooker:
    id: str
    name: str
    model: str


def identifier(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or value in (".", ".."):
        raise CloudError
    return value


class Client:
    def __init__(
        self,
        http: aiohttp.ClientSession,
        cooldown: Cooldown,
        session: Session | None = None,
        refresh_token: str | None = None,
        on_refresh: Callable[[Session], None] | None = None,
    ):
        self.http = http
        self.cooldown = cooldown
        self.session = session
        self.refresh_token = refresh_token
        self.on_refresh = on_refresh

    async def refresh(self) -> Session:
        """Renew the access token with the stored Cognito refresh token."""
        if not self.refresh_token:
            raise AuthError
        start = time()
        try:
            async with self.http.post(
                COGNITO_URL,
                json={
                    "AuthFlow": "REFRESH_TOKEN_AUTH",
                    "ClientId": COGNITO_CLIENT_ID,
                    "AuthParameters": {"REFRESH_TOKEN": self.refresh_token},
                },
                headers={
                    "Content-Type": "application/x-amz-json-1.1",
                    "X-Amz-Target": "AWSCognitoIdentityProviderService.InitiateAuth",
                },
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                if response.status not in (200, 400):
                    raise CloudError
                result = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise CloudError from None
        if response.status == 400:
            # Cognito returns 400 for a dead refresh token (reauth) and also for
            # throttling and other transient errors (retry); the JSON __type
            # field is what tells them apart.
            kind = result.get("__type", "") if isinstance(result, dict) else ""
            raise AuthError if kind.endswith("NotAuthorizedException") else CloudError
        auth = result.get("AuthenticationResult") if isinstance(result, dict) else None
        if not isinstance(auth, dict):
            raise CloudError
        lifetime = auth.get("ExpiresIn")
        if type(lifetime) is not int or lifetime <= 0:
            raise CloudError
        self.session = Session(identifier(auth, "AccessToken"), start + lifetime)
        if self.on_refresh is not None:
            self.on_refresh(self.session)
        return self.session

    async def _request(self, path: str, *, login: dict | None = None) -> dict:
        if self.cooldown.remaining:
            raise CloudError
        headers = {}
        if login is None:
            if self.session is None:
                raise AuthError
            if self.refresh_token and time() >= self.session.expires_at - RENEW_MARGIN:
                try:
                    # One shared client renews for every coordinator; a double
                    # refresh is harmless only because the token is not rotated.
                    await self.refresh()
                except CloudError:
                    # Keep using the current token while it is still valid; the
                    # next request retries the renewal.
                    if time() >= self.session.expires_at:
                        raise
            headers = self.session.headers()
        try:
            async with self.http.request(
                "POST" if login is not None else "GET",
                BASE_URL + path,
                json=login,
                headers=headers,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                if response.status in (401, 403) or (
                    login is not None and response.status == 400
                ):
                    raise AuthError
                if response.status == 429:
                    self.cooldown.defer(response.headers.get("Retry-After", ""))
                if response.status != 200:
                    raise CloudError
                result = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            raise CloudError from None
        if not isinstance(result, dict):
            raise CloudError
        return result

    async def login(self, username: str, password: str) -> Session:
        start = time()
        result = await self._request(
            "/login", login={"username": username, "password": password}
        )
        lifetime = result.get("expiresIn")
        if type(lifetime) is not int or lifetime <= 0:
            raise CloudError
        self.session = Session(identifier(result, "accessToken"), start + lifetime)
        self.refresh_token = identifier(result, "refreshToken")
        return self.session

    async def account(self) -> str:
        key = (await self._request("/me")).get("userKey")
        if type(key) is not int:
            raise CloudError
        return str(key)

    async def _list(self, path: str) -> list[dict]:
        items = (await self._request(path)).get("list")
        if not isinstance(items, list) or not all(
            isinstance(item, dict) for item in items
        ):
            raise CloudError
        return items

    async def discover(self) -> list[Cooker]:
        cookers = {}
        for place in await self._list("/user-place/me"):
            place_id = quote(identifier(place, "placeId"), safe="")
            path = f"/devices/user/device/place/{place_id}"
            for item in await self._list(path):
                if item.get("deviceType") != "RICE_COOKER":
                    continue
                device = identifier(item, "deviceId")
                if device in cookers:
                    continue
                detail = await self._request(f"{path}/{quote(device, safe='')}")
                if (
                    detail.get("deviceId") != device
                    or detail.get("deviceType") != "RICE_COOKER"
                ):
                    raise CloudError
                model = identifier(detail, "modelCode")
                cookers[device] = Cooker(
                    device, detail.get("deviceNickname") or model, model
                )
        return list(cookers.values())

    async def status(self, device: str) -> dict:
        return await self._request(f"/devices/{quote(device, safe='')}/statuses")
