"""Vertex Gemini chat model construction for DeepAgents."""

from __future__ import annotations

import ssl
from typing import TYPE_CHECKING, Any, cast

import httpx

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel

    from lightspeed_agent_core.providers.model_config import ModelParameters


class _GeminiProxyTransport(httpx.HTTPTransport, httpx.AsyncBaseTransport):
    """Google supplies the same transport to both clients; handle each mode separately."""

    def __init__(self, *, verify: ssl.SSLContext, proxy: httpx.Proxy) -> None:
        super().__init__(verify=verify, proxy=proxy)
        self._async = httpx.AsyncHTTPTransport(verify=verify, proxy=proxy)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._async.handle_async_request(request)

    async def aclose(self) -> None:
        await self._async.aclose()


def create_vertex_gemini_model(
    parameters: ModelParameters,
    reasoning_config: dict[str, Any] | None = None,
) -> BaseChatModel:
    """Construct a Vertex Gemini model with shared TLS and optional impersonation."""
    from langchain_google_genai import ChatGoogleGenerativeAI

    from lightspeed_agent_core.connectivity.tls import get_ssl_context
    from lightspeed_agent_core.providers.cloud_credentials import create_vertex_credentials
    from lightspeed_agent_core.providers.model_config import (
        VertexCredentialSource,
        VertexProviderParameters,
    )

    provider = cast(VertexProviderParameters, parameters.provider)
    credential_source = cast(VertexCredentialSource, parameters.credentials)
    context = get_ssl_context()
    client_args: dict[str, Any] = {"verify": context}
    if parameters.proxy_routing:
        proxy = parameters.proxy_routing.httpx_options().get("proxy")
        if proxy is not None:
            # An explicit transport keeps the Google async SDK on HTTPX, not aiohttp.
            client_args["transport"] = _GeminiProxyTransport(verify=context, proxy=proxy)
    kwargs: dict[str, Any] = {
        "model": parameters.model,
        "vertexai": True,
        "project": provider.project,
        "location": provider.region,
        "client_args": client_args,
    }
    if parameters.base_url is not None:
        kwargs["base_url"] = parameters.base_url
    kwargs["credentials"] = create_vertex_credentials(credential_source)
    if parameters.temperature is not None:
        kwargs["temperature"] = parameters.temperature
    if parameters.max_output_tokens is not None:
        kwargs["max_output_tokens"] = parameters.max_output_tokens
    if reasoning_config:
        kwargs["thinking_config"] = reasoning_config
    return ChatGoogleGenerativeAI(**kwargs)
