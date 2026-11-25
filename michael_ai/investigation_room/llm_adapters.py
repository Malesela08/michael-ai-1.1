"""Pluggable LLM adapter framework for optional threat bulletin enrichment."""

import json
from abc import ABC, abstractmethod
from typing import Optional, Any, Dict
from datetime import datetime

from .threat_schemas import ThreatBulletin


class LLMAdapter(ABC):
    """Abstract base class for LLM adapters."""

    @abstractmethod
    def summarize(self, bulletin: ThreatBulletin) -> str:
        """
        Summarize threat bulletin using LLM.
        
        Args:
            bulletin: Parsed threat bulletin
            
        Returns:
            LLM-generated summary text
        """
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Check if LLM adapter is available/configured."""
        pass


class QwenLLMAdapter(LLMAdapter):
    """
    Qwen 1 LLM adapter for threat bulletin summarization.
    
    Requires: QWEN_API_KEY environment variable or initialization parameter.
    """

    def __init__(self, api_key: Optional[str] = None, endpoint: Optional[str] = None):
        """
        Initialize Qwen adapter.
        
        Args:
            api_key: Qwen API key (falls back to env var QWEN_API_KEY)
            endpoint: Qwen endpoint URL (default: https://dashscope.aliyuncs.com/api/v1)
        """
        import os
        self.api_key = api_key or os.getenv("QWEN_API_KEY")
        self.endpoint = endpoint or "https://dashscope.aliyuncs.com/api/v1"
        self._client = None

    def _get_client(self):
        """Lazy-load Qwen client."""
        if self._client is None and self.api_key:
            try:
                from dashscope import TextGeneration
                self._client = TextGeneration
            except ImportError:
                return None
        return self._client

    def is_available(self) -> bool:
        """Check if Qwen is configured."""
        return bool(self.api_key) and self._get_client() is not None

    def summarize(self, bulletin: ThreatBulletin) -> str:
        """Summarize using Qwen API."""
        if not self.is_available():
            return ""

        try:
            from dashscope import TextGeneration

            prompt = self._build_prompt(bulletin)
            
            response = TextGeneration.call(
                api_key=self.api_key,
                model="qwen-turbo",
                messages=[
                    {
                        "role": "user",
                        "content": prompt,
                    }
                ],
            )

            if response.status_code == 200:
                return response.output.text
            else:
                return f"Qwen API error: {response.message}"

        except Exception as e:
            return f"Qwen summarization failed: {str(e)}"

    def _build_prompt(self, bulletin: ThreatBulletin) -> str:
        """Build summarization prompt for Qwen."""
        return f"""You are a security threat intelligence analyst.
Analyze this threat bulletin and provide a concise summary highlighting:
1. Threat type and severity
2. Geographic location
3. Tactical methods
4. Time window
5. Recommended response

Bulletin:
Threat Type: {bulletin.threat_type.value}
Severity: {bulletin.severity.value}
Province: {bulletin.location.province}
Description: {bulletin.description}
Tactical Vectors: {', '.join([tv.method for tv in bulletin.tactical_vectors])}

Provide a 2-3 sentence summary suitable for emergency dispatch."""


class DeepSeekLLMAdapter(LLMAdapter):
    """
    DeepSeek LLM adapter for threat bulletin summarization.
    
    Requires: DEEPSEEK_API_KEY environment variable or initialization parameter.
    """

    def __init__(self, api_key: Optional[str] = None, endpoint: Optional[str] = None):
        """
        Initialize DeepSeek adapter.
        
        Args:
            api_key: DeepSeek API key (falls back to env var DEEPSEEK_API_KEY)
            endpoint: DeepSeek endpoint (default: https://api.deepseek.com)
        """
        import os
        self.api_key = api_key or os.getenv("DEEPSEEK_API_KEY")
        self.endpoint = endpoint or "https://api.deepseek.com"

    def is_available(self) -> bool:
        """Check if DeepSeek is configured."""
        return bool(self.api_key)

    def summarize(self, bulletin: ThreatBulletin) -> str:
        """Summarize using DeepSeek API."""
        if not self.is_available():
            return ""

        try:
            import openai

            client = openai.OpenAI(
                api_key=self.api_key,
                base_url=self.endpoint,
            )

            prompt = self._build_prompt(bulletin)
            
            response = client.chat.completions.create(
                model="deepseek-chat",
                messages=[
                    {
                        "role": "user",
                        "content": prompt,
                    }
                ],
                temperature=0.3,  # Low temperature for consistency
                max_tokens=200,
            )

            return response.choices[0].message.content

        except Exception as e:
            return f"DeepSeek summarization failed: {str(e)}"

    def _build_prompt(self, bulletin: ThreatBulletin) -> str:
        """Build summarization prompt for DeepSeek."""
        return f"""You are a security threat intelligence analyst.
Analyze this threat bulletin and provide a concise summary highlighting:
1. Threat type and severity
2. Geographic location
3. Tactical methods
4. Time window
5. Recommended response

Bulletin:
Threat Type: {bulletin.threat_type.value}
Severity: {bulletin.severity.value}
Province: {bulletin.location.province}
Description: {bulletin.description}
Tactical Vectors: {', '.join([tv.method for tv in bulletin.tactical_vectors])}

Provide a 2-3 sentence summary suitable for emergency dispatch."""


class QueenLLMAdapter(LLMAdapter):
    """
    Queen 1 LLM adapter for threat bulletin summarization.
    
    Custom adapter for Queen 1 LLM (proprietary/internal model).
    Requires: QUEEN_LLM_ENDPOINT environment variable or initialization parameter.
    """

    def __init__(self, endpoint: Optional[str] = None):
        """
        Initialize Queen 1 LLM adapter.
        
        Args:
            endpoint: Queen 1 LLM endpoint (falls back to env var QUEEN_LLM_ENDPOINT)
        """
        import os
        self.endpoint = endpoint or os.getenv("QUEEN_LLM_ENDPOINT", "http://localhost:8000")

    def is_available(self) -> bool:
        """Check if Queen 1 LLM is available."""
        if not self.endpoint:
            return False

        try:
            import requests
            response = requests.get(f"{self.endpoint}/health", timeout=2)
            return response.status_code == 200
        except Exception:
            return False

    def summarize(self, bulletin: ThreatBulletin) -> str:
        """Summarize using Queen 1 LLM API."""
        if not self.is_available():
            return ""

        try:
            import requests

            prompt = self._build_prompt(bulletin)
            
            response = requests.post(
                f"{self.endpoint}/completions",
                json={
                    "prompt": prompt,
                    "max_tokens": 200,
                    "temperature": 0.3,
                },
                timeout=10,
            )

            if response.status_code == 200:
                result = response.json()
                return result.get("text", "")
            else:
                return f"Queen LLM error: {response.status_code}"

        except Exception as e:
            return f"Queen 1 LLM summarization failed: {str(e)}"

    def _build_prompt(self, bulletin: ThreatBulletin) -> str:
        """Build summarization prompt for Queen 1 LLM."""
        return f"""You are a security threat intelligence analyst.
Analyze this threat bulletin and provide a concise summary highlighting:
1. Threat type and severity
2. Geographic location
3. Tactical methods
4. Time window
5. Recommended response

Bulletin:
Threat Type: {bulletin.threat_type.value}
Severity: {bulletin.severity.value}
Province: {bulletin.location.province}
Description: {bulletin.description}
Tactical Vectors: {', '.join([tv.method for tv in bulletin.tactical_vectors])}

Provide a 2-3 sentence summary suitable for emergency dispatch."""


class LLMAdapterRegistry:
    """Registry of available LLM adapters."""

    def __init__(self):
        self._adapters: Dict[str, LLMAdapter] = {}

    def register(self, name: str, adapter: LLMAdapter):
        """Register an LLM adapter."""
        self._adapters[name] = adapter

    def get(self, name: str) -> Optional[LLMAdapter]:
        """Get adapter by name."""
        return self._adapters.get(name)

    def get_available(self) -> Dict[str, LLMAdapter]:
        """Get all available adapters."""
        return {name: adapter for name, adapter in self._adapters.items() if adapter.is_available()}

    def summarize(
        self,
        bulletin: ThreatBulletin,
        adapter_name: Optional[str] = None,
    ) -> Optional[str]:
        """
        Summarize bulletin using specified adapter.
        Falls back to any available adapter if none specified.
        """
        if adapter_name:
            adapter = self.get(adapter_name)
            if adapter and adapter.is_available():
                return adapter.summarize(bulletin)
            return None

        # Try any available adapter
        for adapter in self.get_available().values():
            summary = adapter.summarize(bulletin)
            if summary:
                return summary

        return None


# Global registry instance
_global_registry = None


def get_registry() -> LLMAdapterRegistry:
    """Get or initialize global LLM adapter registry."""
    global _global_registry
    if _global_registry is None:
        _global_registry = LLMAdapterRegistry()
        # Register default adapters
        _global_registry.register("qwen", QwenLLMAdapter())
        _global_registry.register("deepseek", DeepSeekLLMAdapter())
        _global_registry.register("queen", QueenLLMAdapter())
    return _global_registry
