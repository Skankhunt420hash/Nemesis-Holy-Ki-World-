"""Neural Brain: provider-independent AI runtime.

Adapters speak to real inference servers over HTTP (OpenAI-compatible or
Ollama). There is NO fallback that fabricates intelligence: if no working
provider is configured, reasoning operations fail with ``no_ai_provider``.
"""
