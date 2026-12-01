from __future__ import annotations

from logging import NullHandler
from logging import getLogger
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

import httpx

from bitbucket._retry_transport import RetryTransport
from bitbucket.errors import TransportError
from bitbucket.errors import error_for_response

if TYPE_CHECKING:
    from collections.abc import Mapping
    from collections.abc import Sequence

    from bitbucket.config import ClientConfig
    from bitbucket.retry import CqsKind

LOGGER: Final = getLogger("bitbucket")
LOGGER.addHandler(NullHandler())

_NO_CONTENT: Final = 204

type JSONValue = (  # pylint: disable=gajaguar-module-const-naming
    bool | int | float | str | list[JSONValue] | dict[str, JSONValue] | None
)

# (filename, content, content type). A part with no filename is a plain form
# field, which is how a multipart body carries a field when no file goes with it.
type MultipartPart = tuple[str | None, bytes | str, str | None]  # pylint: disable=gajaguar-module-const-naming


def _elapsed_ms(response: httpx.Response) -> float:
    try:
        return response.elapsed.total_seconds() * 1000
    except RuntimeError:
        # Timing is unavailable when the response never went through a real network
        # transport (mocked transports in tests). Logging must not fail because of it.
        return 0.0


def _resolved_params(
    params: Mapping[str, str | float | bool | list[str] | None] | None,
) -> Mapping[str, str | float | bool | list[str]] | None:
    if params is None:
        return None
    return {key: value for key, value in params.items() if value is not None} or None


def _log(method: str, path: str, response: httpx.Response) -> None:
    # Only primitives are logged; headers and the config object are never logged so the
    # Basic or Bearer Authorization credentials cannot leak into a caller's log sink.
    elapsed_ms = _elapsed_ms(response)
    LOGGER.debug("%s %s -> %s (%.1fms)", method, path, response.status_code, elapsed_ms)


def _decode_json(response: httpx.Response) -> JSONValue:
    if not response.content:
        return {}
    try:
        return cast("JSONValue", response.json())
    except ValueError as error:
        message = f"Invalid JSON in response from {response.url}"
        raise TransportError(message, response=response, cause=error) from error


def _json_or_error(response: httpx.Response) -> JSONValue:
    if response.status_code == _NO_CONTENT:
        return None
    if not response.is_success:
        raise error_for_response(response)
    return _decode_json(response)


def _text_or_error(response: httpx.Response) -> str:
    if not response.is_success:
        raise error_for_response(response)
    return response.text


def _bytes_or_error(response: httpx.Response) -> bytes:
    if not response.is_success:
        raise error_for_response(response)
    return response.content


class Transport:
    def __init__(self, config: ClientConfig, auth: httpx.Auth) -> None:
        self._config = config
        self._client = httpx.Client(
            base_url=config.base_url,
            auth=auth,
            timeout=config.timeout,
            transport=RetryTransport(httpx.HTTPTransport(), policy=config.retry),
            headers={"User-Agent": config.user_agent},
            event_hooks=config.event_hooks or {},
        )

    def close(self) -> None:
        self._client.close()

    # Same scheme and host as the base URL, so the credential goes only where it already goes.
    def origin_url(self, path: str) -> str:
        return str(self._client.base_url.copy_with(raw_path=path.encode()))

    def request(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        params: Mapping[str, str | float | bool | list[str] | None] | None = None,
        json: JSONValue = None,
        follow_redirects: bool = False,
    ) -> JSONValue:
        response = self._send(method, path, kind=kind, params=params, json=json, follow_redirects=follow_redirects)
        return _json_or_error(response)

    def request_with_response(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        json: JSONValue = None,
    ) -> tuple[JSONValue, httpx.Response]:
        response = self._send(method, path, kind=kind, params=None, json=json, follow_redirects=False)
        return _json_or_error(response), response

    def request_text(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        params: Mapping[str, str | float | bool | list[str] | None] | None = None,
        follow_redirects: bool = False,
    ) -> str:
        response = self._send(method, path, kind=kind, params=params, json=None, follow_redirects=follow_redirects)
        return _text_or_error(response)

    def request_bytes(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        headers: Mapping[str, str] | None = None,
        follow_redirects: bool = False,
    ) -> bytes:
        response = self._send_raw(method, path, kind=kind, headers=headers, follow_redirects=follow_redirects)
        return _bytes_or_error(response)

    def request_form(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        data: Mapping[str, list[str]],
    ) -> JSONValue:
        response = self._send_form(method, path, kind=kind, data=data)
        return _json_or_error(response)

    def request_multipart(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        files: Mapping[str, MultipartPart | bytes] | Sequence[tuple[str, MultipartPart]],
        data: Mapping[str, str] | None = None,
    ) -> JSONValue:
        response = self._send_multipart(method, path, kind=kind, files=files, data=data)
        return _json_or_error(response)

    def _send(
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
            response = self._client.request(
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

    def _send_raw(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        headers: Mapping[str, str] | None,
        follow_redirects: bool,
    ) -> httpx.Response:
        try:
            response = self._client.request(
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

    def _send_form(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        data: Mapping[str, list[str]],
    ) -> httpx.Response:
        try:
            response = self._client.request(method, path, data=data, extensions={"bitbucket_cqs": kind})
        except httpx.TransportError as error:
            raise TransportError(str(error)) from error
        _log(method, path, response)
        return response

    def _send_multipart(
        self,
        method: str,
        path: str,
        *,
        kind: CqsKind,
        files: Mapping[str, MultipartPart | bytes] | Sequence[tuple[str, MultipartPart]],
        data: Mapping[str, str] | None,
    ) -> httpx.Response:
        try:
            response = self._client.request(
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
