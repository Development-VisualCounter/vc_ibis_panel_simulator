"""Cliente HTTP. Un GET no lleva cuerpo. Un POST envía XML."""

from __future__ import annotations

import httpx

from ibis_bench.model import HttpResult


def _decode(content: bytes, content_type: str) -> str:
    charset = "utf-8"
    for part in content_type.split(";"):
        part = part.strip()
        if part.lower().startswith("charset="):
            charset = part.split("=", 1)[1].strip() or "utf-8"
    try:
        return content.decode(charset, errors="replace")
    except LookupError:
        return content.decode("utf-8", errors="replace")


def exchange(method: str, url: str, body: str, timeout: float) -> HttpResult:
    method = method.upper()
    headers = {}
    content = None
    if method != "GET":
        headers["Content-Type"] = "application/xml; charset=utf-8"
        content = body.encode("utf-8")
    try:
        response = httpx.request(
            method,
            url,
            content=content,
            headers=headers,
            timeout=timeout,
            follow_redirects=False,
        )
    except httpx.TimeoutException:
        return HttpResult(method, url, None, "", "", "tiempo de espera agotado")
    except httpx.ConnectError as exc:
        return HttpResult(method, url, None, "", "", f"conexión rechazada: {exc}")
    except httpx.RequestError as exc:
        return HttpResult(method, url, None, "", "", str(exc))
    content_type = response.headers.get("content-type", "")
    return HttpResult(
        method,
        url,
        response.status_code,
        _decode(response.content, content_type),
        content_type,
    )
