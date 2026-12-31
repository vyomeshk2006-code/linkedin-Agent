from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re


def normalize_linkedin_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError("Invalid LinkedIn profile URL")
    try:
        parsed = urlsplit(value.strip())
        host = parsed.hostname
        if (parsed.scheme != "https" or not host or parsed.username is not None
                or parsed.password is not None or parsed.port not in (None, 443)
                or not (host == "linkedin.com" or host.endswith(".linkedin.com"))
                or not re.fullmatch(r"/in/[A-Za-z0-9_%.-]+/?", parsed.path)):
            raise ValueError("Use a valid HTTPS LinkedIn /in/ profile URL")
        return urlunsplit(("https", "www.linkedin.com", parsed.path.rstrip("/") + "/", "", ""))
    except (TypeError, ValueError) as exc:
        raise ValueError("Use a valid HTTPS LinkedIn /in/ profile URL") from exc


def validate_timezone(value):
    if not isinstance(value, str) or len(value) > 100:
        raise ValueError("Invalid timezone")
    try:
        ZoneInfo(value)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Use a valid IANA timezone, such as America/New_York") from exc
    return value
