import os
import requests
from dotenv import load_dotenv
from utils.errors import ConfigurationError, UpstreamError
from utils.validation import clean_external

load_dotenv()


def _web_link(value):
    return value if isinstance(value, str) and value.lower().startswith(("https://", "http://")) else None


def search_jobs(query, country="us"):
    api_key = os.getenv("JSEARCH_API_KEY")
    if not api_key:
        raise ConfigurationError("JSearch API is not configured")
    try:
        response = requests.get(
            "https://api.openwebninja.com/jsearch/search-v2",
            headers={"x-api-key": api_key},
            params={"query": query, "country": country},
            timeout=60,
        )
        response.raise_for_status()
        data = response.json()
        jobs = clean_external(data["data"]["jobs"])
        if not isinstance(jobs, list) or any(not isinstance(job, dict) for job in jobs):
            raise ValueError("Invalid job result")
        if data.get("status") not in (None, "OK", "ok", "success"):
            raise ValueError("Unsuccessful job search")
    except requests.Timeout as exc:
        raise UpstreamError("JSearch", timeout=True) from exc
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        raise UpstreamError("JSearch") from exc
    return [
        {
            "job_id": job.get("job_id"),
            "title": job.get("job_title"),
            "company": job.get("employer_name"),
            "location": job.get("job_location") or ", ".join(
                str(job[k]) for k in ("job_city", "job_state", "job_country") if job.get(k)
            ),
            "description": str(job.get("job_description") or "")[:2500],
            "apply_link": _web_link(job.get("job_apply_link")),
            "posted_at": job.get("job_posted_at_datetime_utc"),
            "is_remote": job.get("job_is_remote"),
        }
        for job in jobs[:5]
    ]
