import os
from anthropic import Anthropic, APIError, APITimeoutError
from dotenv import load_dotenv
from utils.errors import ConfigurationError, UpstreamError

load_dotenv()


def ask_claude(prompt, system_prompt=None, conversation_history=None, api_key=None, *, max_tokens=4096):
    key = api_key or os.getenv("ANTHROPIC_API_KEY")
    if not key:
        raise ConfigurationError("Claude API is not configured")
    client = Anthropic(api_key=key, timeout=90.0, max_retries=1)
    messages = list(conversation_history or [])
    messages.append({"role": "user", "content": prompt})
    kwargs = {
        "model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-6"),
        "max_tokens": max_tokens,
        "messages": messages,
    }
    if system_prompt:
        kwargs["system"] = system_prompt
    try:
        response = client.messages.create(**kwargs)
    except APITimeoutError as exc:
        raise UpstreamError("Claude", timeout=True) from exc
    except APIError as exc:
        raise UpstreamError("Claude") from exc
    text = "\n".join(block.text for block in response.content
                     if getattr(block, "type", None) == "text" and getattr(block, "text", None))
    if not text.strip() or response.stop_reason not in ("end_turn", "stop_sequence"):
        raise UpstreamError("Claude")
    return text
