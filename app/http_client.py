"""SSRF-guarded, robots-aware, retrying async HTTP client.

Rules:
- only http/https, ports 80/443 (or unset)
- hostnames resolved and checked against private/loopback/link-local/reserved ranges
- cloud-metadata addresses blocked
- redirect target re-checked (final host must be in caller's allowlist if given)
- response size limited, streamed
- robots.txt honoured per-host (cached); 404 robots == allow-all
- retries with exponential backoff on 429/5xx/timeouts
Test mode: pass transport= (httpx.MockTransport) -> SSRF DNS guard skipped,
because no real network is touched.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from .config import get_settings


class UnsafeURLError(ValueError):
    pass


def _unwrap(ip: str):
    """Unwrap IPv4 embedded in translation/tunnel IPv6 forms so the real
    IPv4 is what gets checked (e.g. NAT64 64:ff9b::/96 used by NIC hosts)."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped:
            return addr.ipv4_mapped
        if addr in ipaddress.ip_network("64:ff9b::/96"):
            return ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
        if addr in ipaddress.ip_network("64:ff9b:1::/48"):
            return ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
        if addr in ipaddress.ip_network("2002::/16"):  # 6to4
            return ipaddress.IPv4Address((int(addr) >> 80) & 0xFFFFFFFF)
    return addr


def _is_private_ip(ip: str) -> bool:
    addr = _unwrap(ip)
    if addr is None:
        return True
    return (addr.is_private or addr.is_loopback or addr.is_link_local
            or addr.is_reserved or addr.is_multicast or addr.is_unspecified)


async def assert_public_url(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise UnsafeURLError(f"Blocked non-http(s) scheme: {p.scheme!r}")
    if p.port not in (None, 80, 443):
        raise UnsafeURLError("Blocked non-standard port")
    host = (p.hostname or "").lower()
    if not host or host in ("localhost",) or host.endswith(".local") or host.endswith(".internal"):
        raise UnsafeURLError("Blocked local hostname")
    # literal IP?
    try:
        ipaddress.ip_address(host)
        if _is_private_ip(host):
            raise UnsafeURLError("Blocked private/metadata IP literal")
        return
    except ValueError:
        pass
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    if not infos:
        raise UnsafeURLError("DNS resolution returned no addresses")
    for info in infos:
        ip = info[4][0]
        if _is_private_ip(ip):
            raise UnsafeURLError("Blocked: hostname resolves to non-public address")


class SafeHttpClient:
    def __init__(self, transport=None, allowed_domains: set[str] | None = None, settings=None):
        self.settings = settings or get_settings()
        self.transport = transport
        self.allowed_domains = {d.lower() for d in allowed_domains} if allowed_domains else None
        self._robots_cache: dict[str, RobotFileParser | None] = {}
        self._last_request_at: dict[str, float] = {}
        self._lock = asyncio.Lock()

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self.transport, timeout=self.settings.http_timeout_seconds,
            follow_redirects=True, max_redirects=self.settings.max_redirects,
            headers={"User-Agent": self.settings.user_agent,
                     "Accept": "text/html,application/pdf,application/zip;q=0.9,*/*;q=0.5"},
        )

    def _check_allowlist(self, url: str):
        if self.allowed_domains is None:
            return
        host = (urlparse(url).hostname or "").lower()
        if host not in self.allowed_domains and not any(
            host == d or host.endswith("." + d) for d in self.allowed_domains):
            raise UnsafeURLError(f"Domain not in trusted registry: {host}")

    async def can_fetch(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        if self.transport is not None:
            return True  # mock tests
        if host not in self._robots_cache:
            rp = RobotFileParser()
            rp.set_url(f"{urlparse(url).scheme}://{host}/robots.txt")
            try:
                async with self._client() as c:
                    r = await c.get(rp.url, timeout=8)
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                    self._robots_cache[host] = rp
                else:
                    self._robots_cache[host] = None
            except Exception:
                self._robots_cache[host] = None
        rp = self._robots_cache.get(host)
        return True if rp is None else rp.can_fetch(self.settings.user_agent, url)

    async def _polite(self, url: str):
        host = (urlparse(url).hostname or "").lower()
        async with self._lock:
            now = time.monotonic()
            last = self._last_request_at.get(host, 0.0)
            wait = self.settings.crawl_delay_seconds - (now - last)
            self._last_request_at[host] = now + max(wait, 0)
        if wait > 0:
            await asyncio.sleep(min(wait, 2.0))

    async def get_bytes(self, url: str, max_bytes: int | None = None,
                        retries: int = 2) -> tuple[bytes, str, str, int]:
        """Return (body, content_type, final_url, status). Raises on failure after retries."""
        max_bytes = max_bytes or self.settings.max_html_bytes
        self._check_allowlist(url)
        if self.transport is None:
            await assert_public_url(url)
        await self._polite(url)
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                async with self._client() as client:
                    async with client.stream("GET", url) as resp:
                        final = str(resp.url)
                        self._check_allowlist(final)
                        if self.transport is None:
                            await assert_public_url(final)
                        if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                            retry_after = resp.headers.get("Retry-After", "")
                            delay = min(float(retry_after), 5.0) if retry_after.isdigit() else (2 ** attempt)
                            await asyncio.sleep(delay)
                            continue
                        body = bytearray()
                        async for chunk in resp.aiter_bytes():
                            body.extend(chunk)
                            if len(body) > max_bytes:
                                raise ValueError(f"Response exceeds size limit ({max_bytes} bytes)")
                        return bytes(body), resp.headers.get("Content-Type", ""), final, resp.status_code
            except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as e:
                last_exc = e
                if attempt < retries:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise
        raise last_exc or RuntimeError("request failed")

    async def read_prefix(self, url: str, n: int = 16) -> tuple[bytes, int]:
        """Read only the first n bytes (Range request, aborting the stream
        early if the server ignores Range). Lets callers validate large
        ZIP containers by magic bytes without downloading them whole."""
        self._check_allowlist(url)
        if self.transport is None:
            await assert_public_url(url)
        async with self._client() as client:
            async with client.stream("GET", url, headers={"Range": f"bytes=0-{n-1}"}) as resp:
                self._check_allowlist(str(resp.url))
                if resp.status_code >= 400:
                    return b"", resp.status_code
                buf = bytearray()
                async for chunk in resp.aiter_bytes():
                    buf.extend(chunk[: max(n - len(buf), 0)])
                    if len(buf) >= n:
                        break
                return bytes(buf[:n]), resp.status_code

    async def get_text(self, url: str, max_bytes: int | None = None) -> tuple[str, str, int]:
        body, _ct, final, status = await self.get_bytes(url, max_bytes)
        return body.decode("utf-8", errors="ignore"), final, status
