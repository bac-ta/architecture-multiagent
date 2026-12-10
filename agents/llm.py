import os
from functools import lru_cache

from dotenv import load_dotenv
from langchain_ollama import ChatOllama

load_dotenv()

# Writing whole files needs a stronger model and a larger context than planning.
ROLE_DEFAULTS = {
    "coder": ("qwen2.5-coder:14b", 32768),
}
FALLBACK = ("qwen2.5-coder:7b", 16384)


@lru_cache(maxsize=None)
def get_llm(role: str = "default", temperature: float = 0.2) -> ChatOllama:
    """Return a chat model for an agent role.

    Resolution order (first set wins):
      <ROLE>_MODEL / <ROLE>_NUM_CTX   e.g. CODER_MODEL=qwen2.5-coder:32b
      OLLAMA_MODEL / OLLAMA_NUM_CTX   global override for every role
      ROLE_DEFAULTS[role], then FALLBACK
    """
    prefix = role.upper()
    default_model, default_ctx = ROLE_DEFAULTS.get(role, FALLBACK)
    model = os.getenv(f"{prefix}_MODEL") or os.getenv("OLLAMA_MODEL") or default_model
    # Ollama's default context is small and silently truncates long prompts,
    # so always set it explicitly.
    num_ctx = int(os.getenv(f"{prefix}_NUM_CTX") or os.getenv("OLLAMA_NUM_CTX") or default_ctx)

    return ChatOllama(
        model=model,
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        temperature=temperature,
        num_ctx=num_ctx,
    )
