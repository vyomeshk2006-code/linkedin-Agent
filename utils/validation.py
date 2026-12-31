from urllib.parse import quote, unquote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re

URL_ERROR = "Use a valid LinkedIn profile URL, such as https://www.linkedin.com/in/your-name"


def normalize_linkedin_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError("Invalid LinkedIn profile URL")
    value = value.strip()
    if "://" not in value:
        value = "https://" + value
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (parsed.scheme not in ("http", "https") or not host or parsed.username is not None
                or parsed.password is not None or parsed.port not in (None, 80, 443)
                or not (host == "linkedin.com" or host.endswith(".linkedin.com"))):
            raise ValueError(URL_ERROR)
        # Profile links may end with a language, for example /in/name/en or /in/name/pt-br.
        match = re.fullmatch(r"/in/([^/]+)(?:/[A-Za-z]{2}(?:[-_][A-Za-z]{2})?)?/?", parsed.path)
        slug = unquote(match.group(1)) if match else ""
        if not re.fullmatch(r"[^\s/?#%\\<>\"'\x00-\x1f\x7f\ufffd]+", slug) or not slug.strip("."):
            raise ValueError(URL_ERROR)
        return f"https://www.linkedin.com/in/{quote(slug, safe='')}/"
    except (TypeError, ValueError) as exc:
        raise ValueError(URL_ERROR) from exc


def validate_timezone(value):
    if not isinstance(value, str) or len(value) > 100:
        raise ValueError("Invalid timezone")
    try:
        ZoneInfo(value)
    # Some Python versions raise OSError for a directory name such as "America".
    except (ValueError, ZoneInfoNotFoundError, OSError) as exc:
        raise ValueError("Use a valid IANA timezone, such as America/New_York") from exc
    return value


def reject_nul(value):
    """PostgreSQL cannot store NUL characters."""
    if "\x00" in value:
        raise ValueError("Text contains an unsupported character")
    return value


def clean_external(value):
    """Remove characters PostgreSQL cannot store from provider data."""
    if isinstance(value, str):
        return value.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")
    if isinstance(value, list):
        return [clean_external(item) for item in value]
    if isinstance(value, dict):
        return {clean_external(key): clean_external(item) for key, item in value.items()}
    return value
