"""Security settings, checked once when the application starts."""
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from utils.errors import ConfigurationError

LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
DEV_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"


@dataclass(frozen=True)
class SecuritySettings:
    production: bool
    origins: tuple
    cookie_secure: bool
    cookie_samesite: str
    ai_max_concurrency: int


def _boolean(env, name, default):
    value = env.get(name, "").strip().lower()
    if value not in ("", "true", "false"):
        raise ConfigurationError(f"{name} must be true or false")
    return value == "true" if value else default


def _url(name, value, *, origin):
    """Return (scheme, host), rejecting anything that is not a plain http(s) address."""
    try:
        parsed = urlsplit(value)
        parsed.port  # raises ValueError when invalid
    except ValueError as exc:
        raise ConfigurationError(f"{name} contains an invalid address") from exc
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or "*" in value
            or parsed.username is not None or parsed.query or parsed.fragment
            or (origin and parsed.path)):
        raise ConfigurationError(f"{name} needs full addresses such as https://app.example.com")
    return parsed.scheme, parsed.hostname


def load_security_settings(env=None):
    env = os.environ if env is None else env

    app_env = env.get("APP_ENV", "").strip().lower() or "development"
    if app_env not in ("development", "production"):
        raise ConfigurationError("APP_ENV must be development or production")
    production = app_env == "production"

    raw_origins = env.get("CORS_ORIGINS", "" if production else DEV_ORIGINS)
    origins = tuple(origin.strip().rstrip("/") for origin in raw_origins.split(",") if origin.strip())
    frontend = env.get("FRONTEND_URL", "").strip()

    addresses = [_url("CORS_ORIGINS", origin, origin=True) for origin in origins]
    if frontend:
        addresses.append(_url("FRONTEND_URL", frontend.rstrip("/"), origin=False))

    if production:
        if not origins or not frontend:
            raise ConfigurationError("Production needs CORS_ORIGINS and FRONTEND_URL")
        if any(scheme != "https" or host in LOCAL_HOSTS for scheme, host in addresses):
            raise ConfigurationError("Production CORS_ORIGINS and FRONTEND_URL must be public HTTPS addresses")
    elif any(host not in LOCAL_HOSTS for _, host in addresses):
        # Without this, forgetting APP_ENV on a real server would silently allow insecure cookies.
        raise ConfigurationError("Set APP_ENV=production to use a frontend that is not on localhost")

    cookie_secure = _boolean(env, "SESSION_COOKIE_SECURE", production)
    if production and not cookie_secure:
        raise ConfigurationError("Production requires SESSION_COOKIE_SECURE=true")

    samesite = env.get("SESSION_COOKIE_SAMESITE", "").strip().lower() or "lax"
    if samesite not in ("lax", "strict", "none") or (samesite == "none" and not cookie_secure):
        raise ConfigurationError("SESSION_COOKIE_SAMESITE must be lax or strict, or none with secure cookies")

    try:
        ai_max_concurrency = int(env.get("AI_MAX_CONCURRENCY", "").strip() or "20")
    except ValueError as exc:
        raise ConfigurationError("AI_MAX_CONCURRENCY must be a whole number") from exc
    if ai_max_concurrency < 1:
        raise ConfigurationError("AI_MAX_CONCURRENCY must be at least 1")

    return SecuritySettings(production, origins, cookie_secure, samesite, ai_max_concurrency)
