"""
LLM provider abstraction.

Selects the model backend for ask_database.py:

    LLM_PROVIDER=ollama     -> local Ollama (default, e.g. qwen3.5:4b)
    LLM_PROVIDER=anthropic  -> Anthropic API (default model claude-haiku-5-5)

Environment variables:
    LLM_PROVIDER        ollama | anthropic   (default: ollama)
    ANTHROPIC_API_KEY   required when LLM_PROVIDER=anthropic
    ANTHROPIC_MODEL     optional override of the Anthropic model ID
    OLLAMA_MODEL        optional override of the Ollama model tag
"""

import os

import requests


# ==================================================
# OLLAMA (local)
# ==================================================

OLLAMA_URL = "http://localhost:11434/api/chat"
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3.5:4b")


class OllamaProvider:
    name = "ollama"

    def __init__(self, model=OLLAMA_MODEL, url=OLLAMA_URL):
        self.model = model
        self.url = url

    def chat(self, system_prompt, user_prompt, max_tokens):
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "think": False,
            "stream": False,
            "options": {
                "num_predict": max_tokens
            }
        }

        response = requests.post(
            self.url,
            json=payload,
            timeout=(10, 300)
        )

        response.raise_for_status()

        return response.json()["message"]["content"].strip()


# ==================================================
# ANTHROPIC (API)
# ==================================================

ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model=ANTHROPIC_MODEL):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise ValueError(
                "ANTHROPIC_API_KEY is not set. "
                "Export it before using LLM_PROVIDER=anthropic."
            )

        # Imported lazily so Ollama-only use does not need the package.
        import anthropic

        self.model = model
        self.client = anthropic.Anthropic(timeout=300.0)

    def chat(self, system_prompt, user_prompt, max_tokens):
        response = self.client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system_prompt,
            messages=[
                {"role": "user", "content": user_prompt}
            ],
        )

        return "".join(
            block.text
            for block in response.content
            if block.type == "text"
        ).strip()


# ==================================================
# FACTORY
# ==================================================

PROVIDERS = {
    "ollama": OllamaProvider,
    "anthropic": AnthropicProvider,
}


def get_provider(name=None):
    name = (name or os.environ.get("LLM_PROVIDER", "ollama")).strip().lower()

    if name not in PROVIDERS:
        raise ValueError(
            f"Unknown LLM_PROVIDER '{name}'. "
            f"Choose one of: {', '.join(PROVIDERS)}."
        )

    return PROVIDERS[name]()
