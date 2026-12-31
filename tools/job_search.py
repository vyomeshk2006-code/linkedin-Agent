import os
import requests
from dotenv import load_dotenv

load_dotenv()


def search_jobs(query, country="us"):

    api_key = os.getenv("JSEARCH_API_KEY")

    if not api_key:
        raise ValueError("JSearch API key is missing")

    url = "https://api.openwebninja.com/jsearch/search-v2"

    headers = {
        "x-api-key": api_key
    }

    params = {
        "query": query,
        "country": country,
        "num_pages": 1
    }

    response = requests.get(
        url,
        headers=headers,
        params=params,
        timeout=30
    )

    response.raise_for_status()

    data = response.json()

    jobs = data["data"]["jobs"]

    formatted_jobs = []

    for job in jobs[:5]:

        formatted_jobs.append({
            "job_id": job.get("job_id"),
            "title": job.get("job_title"),
            "company": job.get("employer_name"),
            "location": job.get("job_location"),
            "description": (job.get("job_description") or "")[:2500],
            "apply_link": job.get("job_apply_link"),
            "posted_at": job.get("job_posted_at_datetime_utc"),
            "is_remote": job.get("job_is_remote")
        })

    return formatted_jobs