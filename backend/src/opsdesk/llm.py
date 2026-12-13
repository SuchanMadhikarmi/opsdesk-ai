import os

from agents import ModelSettings, OpenAIChatCompletionsModel, set_tracing_disabled
from openai import AsyncOpenAI

from .config import MODEL_TEMPERATURE, OLLAMA_BASE_URL, OLLAMA_MODEL

# Ollama exposes an OpenAI-compatible API. The key is required by the client but ignored.
client = AsyncOpenAI(base_url=OLLAMA_BASE_URL, api_key=os.getenv("OLLAMA_API_KEY", "ollama"))


def make_model(name: str | None = None) -> OpenAIChatCompletionsModel:
    """Return a model object the Agents SDK can use against local Ollama."""
    return OpenAIChatCompletionsModel(model=name or OLLAMA_MODEL, openai_client=client)


def make_model_settings() -> ModelSettings:
    return ModelSettings(temperature=MODEL_TEMPERATURE)


def disable_cloud_tracing() -> None:
    """Avoid sending traces to OpenAI (we run locally)."""
    set_tracing_disabled(True)
