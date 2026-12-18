# Lightspeed Agent Base

Shared, multi-provider DeepAgents execution core for OpenShift Lightspeed. The
core is being extracted from the
[Lightspeed Agentic Sandbox](https://github.com/openshift/lightspeed-agentic-sandbox)
so chat and batch hosts can use the same execution engine.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the design and
[AGENTS.md](AGENTS.md) for development guidance.

## Scope

- **Chat:** Stream text, reasoning, and tool events through a Python interface.
  Chat does not accept a final-output schema.
- **Batch:** Collect a terminal result, with optional JSON-schema shaping and
  validation. Hosts can observe intermediate events for logging and audit.
- **Shared execution:** Model routing, token accounting, tool-result inspection
  and redaction, and execution telemetry.

The host owns authentication, transport (such as HTTP streaming), and storage.
The sandbox also owns Kubernetes startup, MCP discovery and admission, and
Result CR publishing. Those responsibilities are outside this library.

## Provider support

The source implementation uses DeepAgents for Anthropic (including AWS Bedrock),
Vertex Gemini, and OpenAI integrations. OpenAI routes include native OpenAI,
Azure OpenAI, compatible endpoints such as vLLM, and AWS Bedrock Mantle.
Mantle uses the OpenAI Responses API with AWS IAM credentials rather than an
OpenAI API key. A LiteLLM proxy can also route requests to OpenAI and Gemini
through its OpenAI-compatible API, or to Anthropic through its native Messages API.

### Sampling temperature

Base callers can set `ResolvedModelFamily.temperature` to request a specific
sampling temperature, including `0.0`. It applies to main-agent generation in
chat and batch modes, not to summarization, tool-result inspection, or
structured-output formatting. If unset, Base does not override the provider
integration's default. Temperature is
separate from reasoning and never changes API selection.

Choose a value supported by your backend and model. Some provider integrations
may warn and omit temperature for fixed-sampling models. A backend may also
ignore the value or reject the request; rejections propagate as provider errors.
