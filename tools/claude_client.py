import os
from anthropic import Anthropic, APIError, APITimeoutError
from dotenv import load_dotenv
from utils.errors import ConfigurationError, UpstreamError
from utils.validation import clean_external

load_dotenv()

TRUNCATED_NOTE = "\n\n[This answer reached the length limit. Ask a follow-up question to continue.]"


def ensure_claude_configured():
    """Fail before paying for other providers whose output Claude would process."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise ConfigurationError("Claude API is not configured")


def ask_claude(prompt, system_prompt=None, conversation_history=None, api_key=None, *, max_tokens=8192):
    key = api_key or os.getenv("ANTHROPIC_API_KEY")
    if not key:
        raise ConfigurationError("Claude API is not configured")
    client = Anthropic(api_key=key, timeout=180.0, max_retries=1)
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
    text = clean_external(text)
    if not text.strip() or response.stop_reason not in ("end_turn", "stop_sequence", "max_tokens"):
        raise UpstreamError("Claude")
    if response.stop_reason == "max_tokens":
        # The answer is already paid for and mostly useful, so keep it.
        text += TRUNCATED_NOTE
    return text

