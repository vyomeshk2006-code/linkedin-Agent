import json
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from tools.job_search import search_jobs
from utils.context_manager import build_context, build_initial_context
from utils.profile_manager import get_user_profile, save_scraped_profile
from utils.conversation_manager import create_conversation_with_exchange, append_exchange
from utils.errors import ConflictError, InputRequiredError, UpstreamError
from utils.markets import infer_country
from tools.claude_client import ask_claude, ensure_claude_configured
from agent.prompts import get_system_prompt
from agent.profile_analyzer import evaluate_profile, fetch_profile
from agent.job_fit_scorer import score_job_fit
from agent.roadmap_generator import generate_roadmap
from agent.internship_advisor import find_internships
from agent.content_assistant import draft_linkedin_post
from agent.event_extractor import extract_career_events, CareerEvent
from utils.event_manager import create_career_event

PROFILE_MAX_AGE = timedelta(hours=24)


def _response_text(response):
    if not isinstance(response, str) or not response.strip():
        raise UpstreamError("Claude")
    return response


def _save(user_id, feature, title, task_input, user_message, response):
    response = _response_text(response)
    conversation_id = create_conversation_with_exchange(
        user_id, feature, title, task_input, user_message, response
    )
    return conversation_id, response


def _profile(user_id):
    profile = get_user_profile(user_id)
    if not profile or not profile.get("profile_data"):
        raise InputRequiredError("PROFILE_REQUIRED", "Please analyze your LinkedIn profile first.")
    return profile


def _require_role(profile):
    if not profile.get("target_role"):
        raise InputRequiredError("TARGET_REQUIRED", "Add a target role to your profile first.")


def _prompt(context, user_message):
    return f"""Relevant career context (data):
{json.dumps(context, indent=2, default=str)}
Current user question:
{user_message}"""


def handle_followup(user_id, conversation_id, user_message):
    context = build_context(user_id, conversation_id)
    if context is None:
        return None
    history = context.pop("conversation_history")
    version = context.pop("_updated_at")
    response = _response_text(ask_claude(
        _prompt(context, user_message),
        system_prompt=get_system_prompt(context["feature"]),
        conversation_history=history,
    ))
    if not append_exchange(user_id, conversation_id, version, user_message, response):
        return None
    return response


def _reusable(profile):
    """A recent scrape is reused, so repeating an analysis does not pay Apify again."""
    scraped_at = profile.get("scraped_at")
    return bool(profile.get("profile_data") and scraped_at
                and datetime.now(timezone.utc) - scraped_at < PROFILE_MAX_AGE)


def start_profile_analysis(user_id, refresh=False):
    profile = get_user_profile(user_id)
    if not profile or not profile.get("linkedin_url"):
        raise InputRequiredError("LINKEDIN_URL_REQUIRED", "Add your LinkedIn URL to your profile first.")
    _require_role(profile)
    ensure_claude_configured()
    url = profile["linkedin_url"]
    task = {"linkedin_url": url, "target_role": profile["target_role"],
            "target_market": profile["target_market"]}
    if not refresh and _reusable(profile):
        profile_data = profile["profile_data"]
    else:
        profile_data = fetch_profile(url)
        if not profile_data:
            raise UpstreamError("LinkedIn profile analysis")
        # Save before calling Claude, so a failed analysis does not waste the scrape.
        if not save_scraped_profile(user_id, profile_data, url):
            raise ConflictError("LinkedIn URL changed during analysis. Please analyze again.")
    response = evaluate_profile(profile_data, task["target_role"], task["target_market"])
    return _save(user_id, "profile_analysis", "LinkedIn Profile Analysis",
                 task, "Analyze my LinkedIn profile.", response)


def start_job_fit(user_id, job_description):
    profile = _profile(user_id)
    task = {"job_description": job_description}
    context = build_initial_context(user_id, "job_fit", task, profile)
    response = score_job_fit(profile["profile_data"], job_description,
                             profile["target_role"], profile["target_market"], context=context)
    return _save(user_id, "job_fit", "Job Fit Analysis", task, job_description, response)


def start_career_roadmap(user_id):
    profile = _profile(user_id)
    _require_role(profile)
    task = {"target_role": profile["target_role"], "target_market": profile["target_market"]}
    context = build_initial_context(user_id, "career_roadmap", task, profile)
    response = generate_roadmap(profile["profile_data"], profile["target_role"],
                                profile["target_market"], context=context)
    return _save(user_id, "career_roadmap", "Career Roadmap", task,
                 "Generate a personalized career roadmap for me.", response)


def _unlisted_links(response, listings):
    """Links in the answer that did not come from the retrieved listings."""
    known = {listing["apply_link"] for listing in listings if listing["apply_link"]}
    # Real links can contain brackets or end in punctuation, so remove known ones first,
    # but only whole links: a longer address with the same beginning is a different link.
    for link in sorted(known, key=len, reverse=True):
        response = re.sub(re.escape(link) + r"(?![\w/?&=#%-]|[.:@]\w)", " ", response)
    found = [link.rstrip(".,;:!?*_") for link in re.findall(r"https?://[^\s<>()\[\]\"'`]+", response)]
    return list(dict.fromkeys(found))


def start_internship_search(user_id, country=None):
    profile = _profile(user_id)
    if not profile.get("target_role") or not profile.get("target_market"):
        raise InputRequiredError("TARGET_REQUIRED", "Add a target role and target market to your profile first.")
    country = (country or infer_country(profile["target_market"]) or "").lower()
    if not country:
        raise InputRequiredError("COUNTRY_REQUIRED", "Choose a country for this search, such as US or IN.")
    ensure_claude_configured()
    query = f"{profile['target_role']} internships in {profile['target_market']}"
    listings = search_jobs(query, country)
    task = {"target_role": profile["target_role"], "target_market": profile["target_market"],
            "search_query": query, "job_listings": listings,
            "retrieved_at": datetime.now(timezone.utc).isoformat(), "country": country}
    context = build_initial_context(user_id, "internship_finder", task, profile)
    response = find_internships(profile["profile_data"], profile["target_role"],
                                profile["target_market"], context=context)
    conversation_id, response = _save(user_id, "internship_finder", "Internship Search", task,
                                      "Find suitable internships based on my profile.", response)
    return conversation_id, response, listings, _unlisted_links(response, listings)


def start_linkedin_post(user_id, achievement, post_type):
    profile = _profile(user_id)
    profile_data = profile["profile_data"].copy()
    profile_data["goals"] = profile["target_role"]
    response = draft_linkedin_post(profile_data, achievement, post_type)
    task = {"achievement": achievement, "post_type": post_type}
    return _save(user_id, "linkedin_post", "LinkedIn Post Draft", task,
                 f"Draft a {post_type} post about: {achievement}", response)


def begin_career_discovery(user_id):
    feature = "career_discovery"
    context = build_initial_context(user_id, feature, {})
    context.pop("conversation_history")
    message = ("Help me discover a suitable career path based on my existing skills, "
               "experience and interests. Ask me questions about any information you are missing.")
    response = ask_claude(_prompt(context, message), system_prompt=get_system_prompt(feature))
    return _save(user_id, feature, "Career Discovery", {}, message, response)


def suggest_career_events(user_id, user_message):
    profile = get_user_profile(user_id) or {}
    timezone_name = profile.get("timezone") or "UTC"
    today = datetime.now(ZoneInfo(timezone_name)).date().isoformat()
    return extract_career_events(user_message, today, timezone_name)


def confirm_career_event(user_id, event):
    event = CareerEvent.model_validate(event)
    profile = get_user_profile(user_id) or {}
    today = datetime.now(ZoneInfo(profile.get("timezone") or "UTC")).date()
    if event.event_date < today:
        raise ValueError("Upcoming events cannot be in the past")
    return create_career_event(user_id, event.title, event.event_type,
                               event.event_date, event.description)
