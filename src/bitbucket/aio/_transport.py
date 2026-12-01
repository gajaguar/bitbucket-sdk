from __future__ import annotations

from typing import TYPE_CHECKING

import httpx

from bitbucket._transport import JSONValue
from bitbucket._transport import _bytes_or_error
from bitbucket._transport import _json_or_error
from bitbucket._transport import _log
from bitbucket._transport import _resolved_params
from bitbucket._transport import _text_or_error
from bitbucket.aio._retry_transport import AsyncRetryTransport
from bitbucket.errors import TransportError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from collections.abc import Sequence

    from bitbucket._transport import MultipartPart
    from bitbucket.config import ClientConfig
    from bitbucket.retry import CqsKind


class AsyncTransport:
    def __init__(self, config: ClientConfig, auth: httpx.Auth) -> None:
        self._config = config
        self._client = httpx.AsyncClient(
            base_url=config.base_url,
            auth=auth,
            timeout=config.timeout,
            transport=AsyncRetryTransport(httpx.AsyncHTTPTransport(), policy=config.retry),
            headers={"User-Agent": config.user_agent},
            event_hooks=config.event_hooks or {},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    # Same scheme and host as the base URL, so the credential goes only where it already goes.
    def origin_url(self, path: str) -> str:
        return str(self._client.base_url.copy_with(raw_path=path.encode()))

    async def request(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        params: Mapping[str, str | float | bool | list[str] | None] | None = None,
        json: JSONValue = None,
        follow_redirects: bool = False,
    ) -> JSONValue:
        response = await self._send(
            method, path, kind=kind, params=params, json=json, follow_redirects=follow_redirects
        )
        return _json_or_error(response)

    async def request_with_response(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        json: JSONValue = None,
    ) -> tuple[JSONValue, httpx.Response]:
        response = await self._send(method, path, kind=kind, params=None, json=json, follow_redirects=False)
        return _json_or_error(response), response

    async def request_text(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        params: Mapping[str, str | float | bool | list[str] | None] | None = None,
        follow_redirects: bool = False,
    ) -> str:
        response = await self._send(
            method, path, kind=kind, params=params, json=None, follow_redirects=follow_redirects
        )
        return _text_or_error(response)

    async def request_bytes(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        headers: Mapping[str, str] | None = None,
        follow_redirects: bool = False,
    ) -> bytes:
        response = await self._send_raw(method, path, kind=kind, headers=headers, follow_redirects=follow_redirects)
        return _bytes_or_error(response)

    async def request_form(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        data: Mapping[str, list[str]],
    ) -> JSONValue:
        response = await self._send_form(method, path, kind=kind, data=data)
        return _json_or_error(response)

    async def request_multipart(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        files: Mapping[str, MultipartPart | bytes] | Sequence[tuple[str, MultipartPart]],
        data: Mapping[str, str] | None = None,
    ) -> JSONValue:
        response = await self._send_multipart(method, path, kind=kind, files=files, data=data)
        return _json_or_error(response)

    async def _send(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        params: Mapping[str, str | float | bool | list[str] | None] | None,
        json: JSONValue,
        follow_redirects: bool,
    ) -> httpx.Response:
        try:
            response = await self._client.request(
                method,
                path,
                params=_resolved_params(params),
                json=json,
                follow_redirects=follow_redirects,
                extensions={"bitbucket_cqs": kind},
            )
        except httpx.TransportError as error:
            raise TransportError(str(error)) from error
        _log(method, path, response)
        return response

    async def _send_raw(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        headers: Mapping[str, str] | None,
        follow_redirects: bool,
    ) -> httpx.Response:
        try:
            response = await self._client.request(
                method,
                path,
                headers=headers,
                follow_redirects=follow_redirects,
                extensions={"bitbucket_cqs": kind},
            )
        except httpx.TransportError as error:
            raise TransportError(str(error)) from error
        _log(method, path, response)
        return response

    async def _send_form(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        data: Mapping[str, list[str]],
    ) -> httpx.Response:
        try:
            response = await self._client.request(method, path, data=data, extensions={"bitbucket_cqs": kind})
        except httpx.TransportError as error:
            raise TransportError(str(error)) from error
        _log(method, path, response)
        return response

    async def _send_multipart(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        files: Mapping[str, MultipartPart | bytes] | Sequence[tuple[str, MultipartPart]],
        data: Mapping[str, str] | None,
    ) -> httpx.Response:
        try:
            response = await self._client.request(
                method,
                path,
                files=files,
                data=data,
                extensions={"bitbucket_cqs": kind},
            )
        except httpx.TransportError as error:
            raise TransportError(str(error)) from error
        _log(method, path, response)
        return response
