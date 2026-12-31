import os
import time
import requests
from dotenv import load_dotenv
from utils.errors import ConfigurationError, UpstreamError
from utils.validation import clean_external, normalize_linkedin_url

load_dotenv()
BASE = "https://api.apify.com/v2"


def _json_request(method, url, headers, **kwargs):
    try:
        response = requests.request(method, url, headers=headers, timeout=30, **kwargs)
        response.raise_for_status()
        return response.json()
    except requests.Timeout as exc:
        raise UpstreamError("Apify", timeout=True) from exc
    except (requests.RequestException, ValueError) as exc:
        raise UpstreamError("Apify") from exc


def _get_with_retry(url, headers, **kwargs):
    """Reads are free to repeat, and one network blip should not lose a paid run."""
    for attempt in range(3):
        try:
            return _json_request("GET", url, headers, **kwargs)
        except UpstreamError:
            if attempt == 2:
                raise
            time.sleep(2)


def _abort_run(run_id, headers):
    """Best effort: avoid leaving a paid run going when its result is no longer wanted."""
    try:
        _json_request("POST", f"{BASE}/actor-runs/{run_id}/abort", headers)
    except UpstreamError:
        pass


def _run_actor(actor, payload, key):
    if not key:
        raise ConfigurationError("Apify API is not configured")
    headers = {"Authorization": f"Bearer {key}"}
    result = _json_request("POST", f"{BASE}/acts/{actor}/runs", headers, json=payload)
    run = result.get("data") if isinstance(result, dict) else None
    if not isinstance(run, dict) or not isinstance(run.get("id"), str):
        raise UpstreamError("Apify")
    run_id = run["id"]
    deadline = time.monotonic() + 240
    while True:
        status = run.get("status")
        if status == "SUCCEEDED":
            dataset_id = run.get("defaultDatasetId")
            if not isinstance(dataset_id, str):
                raise UpstreamError("Apify")
            items = _get_with_retry(f"{BASE}/datasets/{dataset_id}/items", headers,
                                    params={"limit": 20})
            if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                raise UpstreamError("Apify")
            return clean_external(items)
        if status in {"FAILED", "ABORTED", "TIMED-OUT"}:
            raise UpstreamError("Apify")
        if time.monotonic() >= deadline:
            _abort_run(run_id, headers)
            raise UpstreamError("Apify", timeout=True)
        time.sleep(5)
        try:
            result = _get_with_retry(f"{BASE}/actor-runs/{run_id}", headers)
        except UpstreamError:
            _abort_run(run_id, headers)
            raise
        run = result.get("data") if isinstance(result, dict) else None
        if not isinstance(run, dict):
            raise UpstreamError("Apify")


def scrape_linkedin_profile(linkedin_url, apify_key=None):
    url = normalize_linkedin_url(linkedin_url)
    items = _run_actor("anchor~linkedin-profile-enrichment",
                       {"startUrls": [{"url": url, "id": "1"}]},
                       apify_key or os.getenv("APIFY_API_KEY"))
    return items[0] if items and items[0] and not items[0].get("error") else None


def scrape_linkedin_posts(linkedin_url, apify_key=None):
    url = normalize_linkedin_url(linkedin_url)
    return _run_actor("harvestapi~linkedin-profile-posts", {
        "targetUrls": [url], "maxPosts": 5, "includeQuotePosts": True,
        "includeReposts": False, "scrapeReactions": False, "scrapeComments": False,
    }, apify_key or os.getenv("APIFY_API_KEY"))[:5]
