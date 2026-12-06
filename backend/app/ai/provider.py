import json
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.config import Settings


class AIProvider(ABC):
    name = "base"

    @abstractmethod
    async def complete_json(self, system: str, prompt: str) -> dict[str, Any]:
        raise NotImplementedError


class MockAIProvider(AIProvider):
    name = "mock"

    async def complete_json(self, system: str, prompt: str) -> dict[str, Any]:
        return {"mock": True, "prompt": prompt[:500]}


class OpenAIProvider(AIProvider):
    name = "openai"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def complete_json(self, system: str, prompt: str) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.settings.ai_api_key}"}
        payload = {
            "model": self.settings.ai_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }
        async with httpx.AsyncClient(timeout=self.settings.ai_timeout_seconds) as client:
            response = await client.post(f"{self.settings.openai_base_url}/chat/completions", json=payload, headers=headers)
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return json.loads(content)


class AnthropicProvider(AIProvider):
    name = "anthropic"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def complete_json(self, system: str, prompt: str) -> dict[str, Any]:
        headers = {"x-api-key": self.settings.ai_api_key or "", "anthropic-version": "2023-06-01"}
        payload = {
            "model": self.settings.anthropic_model,
            "system": system + " Return only valid JSON.",
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 1600,
            "temperature": 0.2,
        }
        async with httpx.AsyncClient(timeout=self.settings.ai_timeout_seconds) as client:
            response = await client.post("https://api.anthropic.com/v1/messages", json=payload, headers=headers)
            response.raise_for_status()
            content = response.json()["content"][0]["text"]
            return json.loads(content)


def create_ai_provider(settings: Settings) -> AIProvider:
    provider = settings.ai_provider.lower()
    if not settings.ai_api_key:
        return MockAIProvider()
    if provider == "openai":
        return OpenAIProvider(settings)
    if provider == "anthropic":
        return AnthropicProvider(settings)
    return MockAIProvider()
