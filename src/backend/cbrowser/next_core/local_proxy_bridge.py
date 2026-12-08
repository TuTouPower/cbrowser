"""Local loopback unauthenticated HTTP/CONNECT proxy bridge to authenticated upstream proxies.

macOS CloakBrowser 145 rejects inline credentials in ``--proxy-server`` with
``ERR_NO_SUPPORTED_PROXIES``. This bridge exposes a loopback listener
(``127.0.0.1:<port>``) without local credentials and forwards traffic to an
upstream HTTP, HTTPS, or SOCKS5 proxy (with optional authentication) in memory
without writing credentials to argv, disk, logs, or API snapshots.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import logging
import re
import ssl
import struct
import urllib.parse
from contextlib import suppress

from .proxy_url_parser import parse_proxy_url

logger = logging.getLogger(__name__)

_MAX_HTTP_HEAD_BYTES = 131072
_STATUS_CODE_RE = re.compile(rb"^HTTP/\S+\s+(\d{3})(?:\s|$)")


def _split_host_port(target: str, default_port: int = 443) -> tuple[str, int]:
    t = target.strip()
    if t.startswith("["):
        end = t.find("]")
        if end != -1:
            host = t[1:end]
            rest = t[end + 1 :]
            if rest.startswith(":") and rest[1:].isdigit():
                return host, int(rest[1:])
            return host, default_port
    if ":" in t:
        host, port_s = t.rsplit(":", 1)
        if port_s.isdigit():
            return host, int(port_s)
    return t, default_port


def _encode_socks5_addr(host: str, port: int) -> bytes:
    port_bytes = struct.pack("!H", port)
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        host_b = host.encode("idna")
        return bytes([3, len(host_b)]) + host_b + port_bytes
    if ip.version == 4:
        return b"\x01" + ip.packed + port_bytes
    return b"\x04" + ip.packed + port_bytes


async def _pipe_stream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                if writer.can_write_eof():
                    with suppress(Exception):
                        writer.write_eof()
                        await writer.drain()
                break
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError, asyncio.CancelledError):
        pass


async def _relay_bidirectional(
    a_r: asyncio.StreamReader,
    a_w: asyncio.StreamWriter,
    b_r: asyncio.StreamReader,
    b_w: asyncio.StreamWriter,
) -> None:
    t1 = asyncio.create_task(_pipe_stream(a_r, b_w))
    t2 = asyncio.create_task(_pipe_stream(b_r, a_w))
    try:
        await asyncio.gather(t1, t2)
    finally:
        for t in (t1, t2):
            if not t.done():
                t.cancel()
        for t in (t1, t2):
            with suppress(asyncio.CancelledError, Exception):
                await t


async def _read_http_head(
    reader: asyncio.StreamReader,
    timeout_sec: float,
    *,
    max_bytes: int = _MAX_HTTP_HEAD_BYTES,
    initial: bytes = b"",
) -> tuple[bytes, bytes] | None:
    buf = bytearray(initial)
    while b"\r\n\r\n" not in buf:
        chunk = await asyncio.wait_for(reader.read(8192), timeout=timeout_sec)
        if not chunk:
            return None
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise ValueError("http_header_too_large")
    sep_idx = buf.index(b"\r\n\r\n")
    return bytes(buf[:sep_idx]), bytes(buf[sep_idx + 4 :])


async def _read_final_http_response(
    reader: asyncio.StreamReader,
    timeout_sec: float,
    *,
    client: asyncio.StreamWriter | None = None,
) -> tuple[int, bytes, bytes]:
    trailing = b""
    async with asyncio.timeout(timeout_sec):
        while True:
            parsed = await _read_http_head(reader, timeout_sec, initial=trailing)
            if parsed is None:
                raise ConnectionError("upstream closed without a final HTTP response")
            head, trailing = parsed
            status_match = _STATUS_CODE_RE.match(head.split(b"\r\n", 1)[0])
            if status_match is None:
                raise ConnectionError("invalid upstream HTTP status")
            status = int(status_match.group(1))
            if status == 101 or status >= 200:
                return status, head, trailing
            if status < 100:
                raise ConnectionError("invalid upstream HTTP status")
            if client is not None:
                client.write(head + b"\r\n\r\n")
                await client.drain()


def _header_value(raw_headers: list[str], name: str) -> str | None:
    prefix = f"{name.lower()}:"
    for hdr in raw_headers:
        if hdr.lower().startswith(prefix):
            return hdr.split(":", 1)[1].strip()
    return None


def _parse_content_length(raw_headers: list[str]) -> int | None:
    val = _header_value(raw_headers, "content-length")
    if val is not None and val.isdigit():
        return int(val)
    return None


def _rewrite_response_head_close(head_bytes: bytes) -> tuple[list[str], bytes]:
    lines = head_bytes.split(b"\r\n")
    status_line = lines[0]
    raw_headers = [ln.decode("latin-1", "replace") for ln in lines[1:]]
    kept = [
        ln
        for ln in raw_headers
        if ln.split(":", 1)[0].strip().lower() not in {"connection", "proxy-connection", "keep-alive"}
    ]
    kept.append("Connection: close")
    wire = status_line + b"\r\n" + "\r\n".join(kept).encode("latin-1") + b"\r\n\r\n"
    return raw_headers, wire


async def _relay_chunked_body(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    trailing: bytes,
    timeout_sec: float,
) -> None:
    buf = bytearray(trailing)
    while True:
        while b"\r\n" not in buf:
            chunk = await asyncio.wait_for(reader.read(16384), timeout=timeout_sec)
            if not chunk:
                if buf:
                    writer.write(bytes(buf))
                    await writer.drain()
                return
            buf.extend(chunk)
        crlf = buf.index(b"\r\n")
        size_line = bytes(buf[: crlf + 2])
        chunk_size = int(buf[:crlf].split(b";", 1)[0].strip(), 16)
        del buf[: crlf + 2]
        writer.write(size_line)
        if chunk_size == 0:
            # Flush trailing headers + closing CRLF until empty line.
            while not buf.startswith(b"\r\n") and b"\r\n\r\n" not in buf:
                more = await asyncio.wait_for(reader.read(4096), timeout=timeout_sec)
                if not more:
                    raise ConnectionError("incomplete chunked trailers")
                buf.extend(more)
            trailer_end = 2 if buf.startswith(b"\r\n") else buf.find(b"\r\n\r\n") + 4
            writer.write(buf[:trailer_end])
            await writer.drain()
            return
        needed = chunk_size + 2
        while len(buf) < needed:
            more = await asyncio.wait_for(reader.read(min(65536, needed - len(buf))), timeout=timeout_sec)
            if not more:
                writer.write(bytes(buf))
                await writer.drain()
                return
            buf.extend(more)
        writer.write(bytes(buf[:needed]))
        await writer.drain()
        del buf[:needed]


async def _relay_single_body(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    trailing: bytes,
    raw_headers: list[str],
    *,
    timeout_sec: float,
    no_body: bool = False,
) -> None:
    if no_body:
        return
    te = (_header_value(raw_headers, "transfer-encoding") or "").lower()
    if "chunked" in te:
        await _relay_chunked_body(reader, writer, trailing, timeout_sec)
        return
    content_length = _parse_content_length(raw_headers)
    if content_length is not None:
        if trailing:
            chunk = trailing[:content_length]
            writer.write(chunk)
            await writer.drain()
            remaining = content_length - len(chunk)
        else:
            remaining = content_length
        while remaining > 0:
            more = await asyncio.wait_for(reader.read(min(65536, remaining)), timeout=timeout_sec)
            if not more:
                break
            writer.write(more)
            await writer.drain()
            remaining -= len(more)
        return
    if trailing:
        writer.write(trailing)
        await writer.drain()
    await _pipe_stream(reader, writer)


class LocalAuthProxyBridge:
    """In-memory loopback unauthenticated HTTP/CONNECT bridge to HTTP/HTTPS/SOCKS5 upstream."""

    def __init__(
        self,
        upstream_url: str,
        *,
        connect_timeout_sec: float = 15.0,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self._endpoint = parse_proxy_url(upstream_url)
        self._connect_timeout_sec = connect_timeout_sec
        self._server: asyncio.AbstractServer | None = None
        self._port: int = 0
        self._tasks: set[asyncio.Task[None]] = set()
        self._tls_ctx = (
            ssl_context
            if ssl_context is not None
            else (ssl.create_default_context() if self._endpoint.scheme == "https" else None)
        )

    @property
    def port(self) -> int:
        return self._port

    @property
    def local_proxy_url(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    def __repr__(self) -> str:
        return f"LocalAuthProxyBridge(local={self.local_proxy_url!r}, upstream={self._endpoint.redacted_url()!r})"

    async def start(self) -> int:
        if self._server is not None:
            return self._port
        self._server = await asyncio.start_server(self._handle_client_wrapper, "127.0.0.1", 0)
        sock = self._server.sockets[0]
        self._port = int(sock.getsockname()[1])
        return self._port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server.close_clients()
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError, Exception):
                await task
        if self._server is not None:
            await self._server.wait_closed()
            self._server = None

    def _basic_auth_header(self) -> str | None:
        if self._endpoint.username is None and self._endpoint.password is None:
            return None
        user = self._endpoint.username or ""
        pwd = self._endpoint.password or ""
        raw = f"{user}:{pwd}".encode("utf-8")
        return "Basic " + base64.b64encode(raw).decode("ascii")

    async def _open_upstream(self) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return await asyncio.wait_for(
            asyncio.open_connection(
                self._endpoint.host,
                self._endpoint.port,
                ssl=self._tls_ctx,
                server_hostname=self._endpoint.host if self._tls_ctx else None,
            ),
            timeout=self._connect_timeout_sec,
        )

    async def _socks5_authenticate(
        self,
        up_r: asyncio.StreamReader,
        up_w: asyncio.StreamWriter,
    ) -> None:
        has_auth = self._endpoint.username is not None or self._endpoint.password is not None
        methods = b"\x00\x02" if has_auth else b"\x00"
        up_w.write(bytes([5, len(methods)]) + methods)
        await up_w.drain()
        greeting = await asyncio.wait_for(up_r.readexactly(2), timeout=self._connect_timeout_sec)
        if greeting[0] != 5 or greeting[1] == 0xFF:
            raise ConnectionError("SOCKS5 server rejected authentication methods")
        if greeting[1] == 0x02:
            user_b = (self._endpoint.username or "").encode("utf-8")
            pass_b = (self._endpoint.password or "").encode("utf-8")
            if len(user_b) > 255 or len(pass_b) > 255:
                raise ValueError("SOCKS5 credentials exceed 255 bytes")
            up_w.write(bytes([1, len(user_b)]) + user_b + bytes([len(pass_b)]) + pass_b)
            await up_w.drain()
            auth_resp = await asyncio.wait_for(up_r.readexactly(2), timeout=self._connect_timeout_sec)
            if auth_resp[1] != 0:
                raise PermissionError("SOCKS5 authentication failed")
        elif greeting[1] != 0x00:
            raise ConnectionError(f"unsupported SOCKS5 auth method: {greeting[1]}")

    async def _socks5_consume_bind_addr(self, up_r: asyncio.StreamReader, atyp: int) -> None:
        if atyp == 1:
            await up_r.readexactly(6)
        elif atyp == 3:
            dlen = (await up_r.readexactly(1))[0]
            await up_r.readexactly(dlen + 2)
        elif atyp == 4:
            await up_r.readexactly(18)
        else:
            raise ConnectionError(f"unknown SOCKS5 ATYP {atyp}")

    async def _socks5_connect(
        self,
        dst_host: str,
        dst_port: int,
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        up_r, up_w = await asyncio.wait_for(
            asyncio.open_connection(self._endpoint.host, self._endpoint.port),
            timeout=self._connect_timeout_sec,
        )
        try:
            await self._socks5_authenticate(up_r, up_w)
            up_w.write(b"\x05\x01\x00" + _encode_socks5_addr(dst_host, dst_port))
            await up_w.drain()
            rep = await asyncio.wait_for(up_r.readexactly(4), timeout=self._connect_timeout_sec)
            if rep[1] != 0:
                raise ConnectionError(f"SOCKS5 CONNECT failed with code {rep[1]}")
            async with asyncio.timeout(self._connect_timeout_sec):
                await self._socks5_consume_bind_addr(up_r, rep[3])
            return up_r, up_w
        except BaseException:
            up_w.close()
            raise

    async def _handle_client_wrapper(
        self,
        client_r: asyncio.StreamReader,
        client_w: asyncio.StreamWriter,
    ) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._tasks.add(task)
        try:
            await self._handle_client(client_r, client_w)
        except (TimeoutError, OSError, asyncio.IncompleteReadError, asyncio.CancelledError):
            logger.debug("proxy bridge client closed/timed out", exc_info=True)
        finally:
            if task is not None:
                self._tasks.discard(task)
            with suppress(Exception):
                client_w.close()

    async def _handle_client(
        self,
        client_r: asyncio.StreamReader,
        client_w: asyncio.StreamWriter,
    ) -> None:
        try:
            parsed_head = await _read_http_head(client_r, self._connect_timeout_sec)
        except ValueError:
            client_w.write(b"HTTP/1.1 431 Request Header Fields Too Large\r\nConnection: close\r\n\r\n")
            await client_w.drain()
            return
        if parsed_head is None:
            return
        head_bytes, body_prefix = parsed_head
        lines = head_bytes.split(b"\r\n")
        parts = lines[0].decode("latin-1", "replace").split(" ", 2)
        if len(parts) < 3:
            client_w.write(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
            await client_w.drain()
            return
        method, target, version = parts[0], parts[1], parts[2]
        raw_headers = [line.decode("latin-1", "replace") for line in lines[1:]]

        if method.upper() == "CONNECT":
            await self._forward_connect(client_r, client_w, target, body_prefix)
            return
        await self._forward_http(client_r, client_w, method, target, version, raw_headers, body_prefix)

    async def _open_connect_upstream(self, target: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, bytes]:
        dst_host, dst_port = _split_host_port(target, 443)
        if self._endpoint.scheme == "socks5":
            up_r, up_w = await self._socks5_connect(dst_host, dst_port)
            return up_r, up_w, b""
        up_r, up_w = await self._open_upstream()
        try:
            hdrs = [f"CONNECT {target} HTTP/1.1", f"Host: {target}"]
            auth = self._basic_auth_header()
            if auth:
                hdrs.append(f"Proxy-Authorization: {auth}")
            up_w.write(("\r\n".join([*hdrs, "", ""])).encode("ascii"))
            await up_w.drain()
            status, _, trailing = await _read_final_http_response(up_r, self._connect_timeout_sec)
            if status != 200:
                raise ConnectionError("upstream proxy rejected CONNECT")
            return up_r, up_w, trailing
        except BaseException:
            with suppress(Exception):
                up_w.close()
            raise

    async def _forward_connect(
        self,
        client_r: asyncio.StreamReader,
        client_w: asyncio.StreamWriter,
        target: str,
        body_prefix: bytes,
    ) -> None:
        try:
            up_r, up_w, up_trailing = await self._open_connect_upstream(target)
        except Exception:
            client_w.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
            await client_w.drain()
            return

        try:
            client_w.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            if up_trailing:
                client_w.write(up_trailing)
            await client_w.drain()
            if body_prefix:
                up_w.write(body_prefix)
                await up_w.drain()
            await _relay_bidirectional(client_r, client_w, up_r, up_w)
        finally:
            up_w.close()

    @staticmethod
    def _resolve_http_target(
        target: str,
        raw_headers: list[str],
    ) -> tuple[urllib.parse.SplitResult, str, int]:
        parsed = urllib.parse.urlsplit(target)
        dst_host = parsed.hostname or ""
        dst_port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not dst_host:
            host_hdr = _header_value(raw_headers, "host")
            if host_hdr:
                dst_host, dst_port = _split_host_port(host_hdr, 80)
        return parsed, dst_host, dst_port

    def _build_http_request_head(
        self,
        method: str,
        target: str,
        version: str,
        raw_headers: list[str],
    ) -> tuple[str, int, str, bytes]:
        parsed, dst_host, dst_port = self._resolve_http_target(target, raw_headers)
        cleaned = [
            hdr
            for hdr in raw_headers
            if hdr.split(":", 1)[0].strip().lower()
            not in {"proxy-authorization", "proxy-connection", "connection", "keep-alive"}
        ]
        if _header_value(cleaned, "host") is None and dst_host:
            host_val = f"{dst_host}:{dst_port}" if dst_port not in (80, 443) else dst_host
            cleaned.insert(0, f"Host: {host_val}")
        cleaned.append("Connection: close")

        if self._endpoint.scheme == "socks5":
            rel_path = parsed.path or "/"
            if parsed.query:
                rel_path = f"{rel_path}?{parsed.query}"
            req_line = f"{method} {rel_path} {version}"
        else:
            auth = self._basic_auth_header()
            if auth:
                cleaned.append(f"Proxy-Authorization: {auth}")
            req_line = f"{method} {target} {version}"

        wire_head = ("\r\n".join([req_line, *cleaned, "", ""])).encode("latin-1")
        return dst_host, dst_port, version, wire_head

    async def _send_http_request_body(
        self,
        client_r: asyncio.StreamReader,
        up_w: asyncio.StreamWriter,
        raw_headers: list[str],
        body_prefix: bytes,
    ) -> None:
        te = (_header_value(raw_headers, "transfer-encoding") or "").lower()
        req_len = _parse_content_length(raw_headers)
        if "chunked" in te:
            await _relay_chunked_body(client_r, up_w, body_prefix, self._connect_timeout_sec)
        elif req_len is not None and req_len > 0:
            await _relay_single_body(
                client_r,
                up_w,
                body_prefix,
                raw_headers,
                timeout_sec=self._connect_timeout_sec,
            )

    async def _forward_http(
        self,
        client_r: asyncio.StreamReader,
        client_w: asyncio.StreamWriter,
        method: str,
        target: str,
        version: str,
        raw_headers: list[str],
        body_prefix: bytes,
    ) -> None:
        dst_host, dst_port, _, wire_head = self._build_http_request_head(
            method, target, version, raw_headers
        )
        up_w: asyncio.StreamWriter | None = None
        headers_sent = False
        try:
            if self._endpoint.scheme == "socks5":
                if not dst_host:
                    raise ValueError("missing target host for SOCKS5 HTTP request")
                up_r, up_w = await self._socks5_connect(dst_host, dst_port)
            else:
                up_r, up_w = await self._open_upstream()

            up_w.write(wire_head)
            await self._send_http_request_body(client_r, up_w, raw_headers, body_prefix)
            await up_w.drain()

            status_code, head_bytes, resp_trailing = await _read_final_http_response(
                up_r, self._connect_timeout_sec, client=client_w
            )
            resp_headers, wire_resp = _rewrite_response_head_close(head_bytes)
            headers_sent = True
            client_w.write(wire_resp)
            await client_w.drain()
            no_body = method.upper() == "HEAD" or status_code in {204, 304} or 100 <= status_code < 200
            await _relay_single_body(
                up_r,
                client_w,
                resp_trailing,
                resp_headers,
                timeout_sec=self._connect_timeout_sec,
                no_body=no_body,
            )
        except Exception:
            if not headers_sent:
                with suppress(Exception):
                    client_w.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
                    await client_w.drain()
        finally:
            if up_w is not None:
                with suppress(Exception):
                    up_w.close()
            with suppress(Exception):
                client_w.close()
