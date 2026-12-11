from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

import httpx


@dataclass
class LLMResult:
    text: str
    provider: str  # "ollama" | "nvidia" | "gemini" | "openrouter" | "deterministic"


class LLMRouter:
    """3-Tier $0 LLM Router: Local Ollama -> Free Cloud API -> Zero-LLM deterministic fallback."""

    def __init__(self) -> None:
        self.ollama_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
        self.ollama_model = os.getenv("OLLAMA_MODEL", "llama3.1:8b")
        self.nvidia_key = os.getenv("NVIDIA_API_KEY", "").strip()
        self.gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        self.openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        self._ollama_available: Optional[bool] = None

    def check_ollama(self) -> bool:
        if os.getenv("SHORTLISTD_DISABLE_LLM", "").strip() == "1":
            return False
        if self._ollama_available is not None:
            return self._ollama_available
        try:
            resp = httpx.get(f"{self.ollama_url}/api/tags", timeout=1.2)
            self._ollama_available = resp.status_code == 200
        except Exception:
            self._ollama_available = False
        return self._ollama_available

    def active_provider(self) -> str:
        if os.getenv("SHORTLISTD_DISABLE_LLM", "").strip() == "1":
            return "deterministic"
        if self.check_ollama():
            return "ollama"
        if self.nvidia_key:
            return "nvidia"
        if self.gemini_key:
            return "gemini"
        if self.openrouter_key:
            return "openrouter"
        return "deterministic"

    def complete(self, prompt: str, system: str = "", temperature: float = 0.2) -> LLMResult:
        """Generate text with automatic graceful fallback; never raises if LLMs are unavailable."""
        if os.getenv("SHORTLISTD_DISABLE_LLM", "").strip() == "1":
            return LLMResult(text="", provider="deterministic")

        if self.check_ollama():
            txt = self._call_ollama(prompt, system, temperature)
            if txt:
                return LLMResult(text=txt, provider="ollama")

        if self.nvidia_key:
            txt = self._call_openai_compat(
                "https://integrate.api.nvidia.com/v1/chat/completions",
                self.nvidia_key,
                os.getenv("NVIDIA_MODEL", "meta/llama-3.1-70b-instruct"),
                prompt,
                system,
                temperature,
            )
            if txt:
                return LLMResult(text=txt, provider="nvidia")

        if self.gemini_key:
            txt = self._call_gemini(prompt, system, temperature)
            if txt:
                return LLMResult(text=txt, provider="gemini")

        if self.openrouter_key:
            txt = self._call_openai_compat(
                "https://openrouter.ai/api/v1/chat/completions",
                self.openrouter_key,
                os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.1-8b-instruct:free"),
                prompt,
                system,
                temperature,
            )
            if txt:
                return LLMResult(text=txt, provider="openrouter")

        return LLMResult(text="", provider="deterministic")

    def _call_ollama(self, prompt: str, system: str, temperature: float) -> str:
        try:
            msgs = []
            if system:
                msgs.append({"role": "system", "content": system})
            msgs.append({"role": "user", "content": prompt})
            r = httpx.post(
                f"{self.ollama_url}/api/chat",
                json={"model": self.ollama_model, "messages": msgs, "stream": False, "options": {"temperature": temperature}},
                timeout=30.0,
            )
            if r.status_code == 200:
                return (r.json().get("message") or {}).get("content", "").strip()
        except Exception:
            pass
        return ""

    def _call_openai_compat(
        self, url: str, api_key: str, model: str, prompt: str, system: str, temperature: float
    ) -> str:
        try:
            msgs = []
            if system:
                msgs.append({"role": "system", "content": system})
            msgs.append({"role": "user", "content": prompt})
            r = httpx.post(
                url,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": model, "messages": msgs, "temperature": temperature},
                timeout=30.0,
            )
            if r.status_code == 200:
                choices = r.json().get("choices") or []
                if choices:
                    return (choices[0].get("message") or {}).get("content", "").strip()
        except Exception:
            pass
        return ""

    def _call_gemini(self, prompt: str, system: str, temperature: float) -> str:
        primary = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        candidates = []
        for m in [primary, "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-latest"]:
            if m and m not in candidates:
                candidates.append(m)

        full_prompt = f"{system}\n\n{prompt}".strip() if system else prompt
        for model in candidates:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={self.gemini_key}"
                r = httpx.post(
                    url,
                    json={
                        "contents": [{"parts": [{"text": full_prompt}]}],
                        "generationConfig": {"temperature": temperature},
                    },
                    timeout=30.0,
                )
                if r.status_code == 200:
                    cands = r.json().get("candidates") or []
                    if cands:
                        parts = (cands[0].get("content") or {}).get("parts") or []
                        texts = [p.get("text", "") for p in parts if p.get("text") and not p.get("thought")]
                        if texts:
                            return "\n".join(texts).strip()
                elif r.status_code not in (404, 429, 500, 503):
                    break
            except Exception:
                continue
        return ""
