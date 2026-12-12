import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from time import time_ns

from utils.helpers import normalize_linkedin_url

if os.name == "nt":
    import msvcrt
else:
    import fcntl

MEMORY_FILE = "memory/user_sessions.json"
API_TOKEN = re.compile(r"(?i)(?:sk-ant-|apify_api_)[a-z0-9_-]{12,}")
LEGACY_FIELDS = {
    "name", "goals", "location", "profile_data", "conversation_history",
    "created_at", "last_updated", "last_recommendations",
}
LEGACY_FEATURES = {
    "Analyze my LinkedIn profile": "profile",
    "Generate my career roadmap": "roadmap",
    "Find internship opportunities": "internship",
    "Score job fit": "jobfit",
    "Draft LinkedIn post about:": "post",
}


@contextmanager
def _locked():
    path = Path(MEMORY_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield path
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _read(path):
    """Return the records and whether the original file needs to be preserved."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data, False
        return {}, True
    except FileNotFoundError:
        return {}, False
    except ValueError:
        return {}, True


def _write(path, data, preserve_original=False):
    if preserve_original:
        shutil.copyfile(path, path.with_suffix(f".corrupt-{time_ns()}.bak"))

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as temp:
            temp_path = Path(temp.name)
            json.dump(data, temp, indent=2, ensure_ascii=False)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def load_memory():
    with _locked() as path:
        return _read(path)[0]


def _new_session():
    return {
        "created_at": datetime.now().isoformat(),
        "conversation_history": [],
        "profile_data": None,
        "goals": None,
        "last_recommendations": None,
    }


def get_user_session(user_id):
    with _locked() as path:
        memory, damaged = _read(path)
        if not isinstance(memory.get(user_id), dict):
            memory[user_id] = _new_session()
            _write(path, memory, damaged)
        return memory[user_id]


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _code_matches(session, recovery_code):
    saved_digest = session.get("recovery_digest")
    return (
        isinstance(saved_digest, str) and bool(recovery_code)
        and hmac.compare_digest(saved_digest, _digest(recovery_code))
    )


def _history(session):
    history = session.get("conversation_history")
    return history if isinstance(history, list) else []


def _legacy_record(memory, name, profile_url):
    # A name match alone cannot establish that these records belong together.
    legacy_id = name.strip().lower().replace(" ", "_")
    record = memory.get(legacy_id)
    if not isinstance(record, dict) or normalize_linkedin_url(record.get("linkedin_url")) != profile_url:
        return None
    profile = record.get("profile_data")
    if isinstance(profile, dict):
        for field in ("linkedinUrl", "profileUrl", "linkedin_url", "profile_url"):
            own_url = normalize_linkedin_url(profile.get(field))
            if own_url and own_url != profile_url:
                return None
    return record


def has_legacy_session(name, profile_url):
    return _legacy_record(load_memory(), name, profile_url) is not None


def _legacy_results(history):
    results = {}
    for request, answer in zip(history, history[1:]):
        if not isinstance(request, dict) or not isinstance(answer, dict):
            continue
        prompt = request.get("content")
        if request.get("role") != "user" or not isinstance(prompt, str):
            continue
        if answer.get("role") != "assistant" or not isinstance(answer.get("content"), str):
            continue
        for prefix, feature in LEGACY_FEATURES.items():
            if prompt.startswith(prefix):
                results[feature] = answer["content"]
                break
    return results


def open_profile_session(profile_url, recovery_code="", *, legacy_name=None):
    """Open a protected record, or make a new one and return its recovery code."""
    profile_url = normalize_linkedin_url(profile_url)
    if profile_url is None:
        return None, None, None
    user_id = f"linkedin:{_digest(profile_url)}"
    with _locked() as path:
        memory, damaged = _read(path)
        session = memory.get(user_id)
        if isinstance(session, dict):
            if _code_matches(session, recovery_code):
                return user_id, session, None
            return user_id, None, None

        if recovery_code:
            return user_id, None, None

        legacy = _legacy_record(memory, legacy_name, profile_url) if legacy_name else None
        session = _new_session()
        if legacy:
            # Keep the original record intact. Only a trusted local operator can opt in.
            session.update(_redact({key: legacy[key] for key in LEGACY_FIELDS if key in legacy}))
            session["feature_results"] = _legacy_results(_history(session))
        recovery_code = secrets.token_urlsafe(24)
        session.update(linkedin_url=profile_url, recovery_digest=_digest(recovery_code))
        memory[user_id] = session
        _write(path, memory, damaged)
        return user_id, session, recovery_code


def _redact(value, secret_values=()):
    if isinstance(value, str):
        for secret in secret_values:
            if secret and len(secret) >= 8:
                value = value.replace(secret, "[redacted]")
        return API_TOKEN.sub("[redacted]", value)
    if isinstance(value, dict):
        return {_redact(key, secret_values): _redact(item, secret_values) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item, secret_values) for item in value]
    return value


def _update(user_id, updates, messages=(), *, feature=None, result=None, secret_values=(), recovery_code=None):
    secret_values = (recovery_code, *secret_values, os.getenv("ANTHROPIC_API_KEY"), os.getenv("APIFY_API_KEY"))
    updates = {key: _redact(value, secret_values) for key, value in updates.items()}
    messages = [{**message, "content": _redact(message["content"], secret_values)} for message in messages]

    with _locked() as path:
        memory, damaged = _read(path)
        session = memory.get(user_id)
        if not isinstance(session, dict):
            return
        if (recovery_code is not None or "recovery_digest" in session) and not _code_matches(session, recovery_code):
            return
        changed = any(session.get(key) != value for key, value in updates.items())
        if not (changed or messages or result is not None):
            return
        session.update(updates)
        if messages:
            if not isinstance(session.get("conversation_history"), list):
                session["conversation_history"] = []
            session["conversation_history"].extend(messages)
        if result is not None:
            if not isinstance(session.get("feature_results"), dict):
                session["feature_results"] = {}
            session["feature_results"][feature] = _redact(result, secret_values)
        session["last_updated"] = datetime.now().isoformat()
        _write(path, memory, damaged)


def update_user_session(user_id, updates, *, secret_values=(), recovery_code=None):
    _update(user_id, updates, secret_values=secret_values, recovery_code=recovery_code)


def add_to_conversation(user_id, role, content):
    _update(user_id, {}, [{"role": role, "content": content}])


def record_exchange(user_id, feature, kind, answer, *, question=None, updates=None, secret_values=(), recovery_code=None):
    messages = []
    if question is not None:
        messages.append({"role": "user", "content": question, "feature": feature, "kind": kind})
    messages.append({"role": "assistant", "content": answer, "feature": feature, "kind": kind})
    _update(
        user_id, updates or {}, messages, feature=feature,
        result=answer if kind == "result" else None, secret_values=secret_values, recovery_code=recovery_code,
    )


def get_feature_history(session, feature, kinds, *, since=None):
    history = []
    for message in _history(session):
        if not isinstance(message, dict) or message.get("feature") != feature:
            continue
        kind = message.get("kind")
        if since is not None and kind == since:
            history.clear()
        if kind in kinds and message.get("role") in {"user", "assistant"} and isinstance(message.get("content"), str):
            history.append({"role": message["role"], "content": message["content"]})
    return history


def get_conversation_history(user_id, *, recovery_code=None):
    session = get_user_session(user_id) if recovery_code is None else load_memory().get(user_id)
    if not isinstance(session, dict):
        return []
    if (recovery_code is not None or "recovery_digest" in session) and not _code_matches(session, recovery_code):
        return []
    return [
        {"role": message["role"], "content": message["content"]}
        for message in _history(session)
        if isinstance(message, dict) and message.get("role") in {"user", "assistant"}
        and isinstance(message.get("content"), str)
    ]
