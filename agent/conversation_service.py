import json
from tools.job_search import search_jobs

from utils.context_manager import build_context
from utils.message_manager import add_message

from utils.profile_manager import (
    get_user_profile,
    save_scraped_profile
)

from utils.conversation_manager import create_conversation

from tools.claude_client import ask_claude

from agent.prompts import get_system_prompt
from agent.profile_analyzer import analyze_profile
from agent.job_fit_scorer import score_job_fit
from agent.roadmap_generator import generate_roadmap
from agent.internship_advisor import find_internships
from agent.content_assistant import draft_linkedin_post
from datetime import datetime, date
from zoneinfo import ZoneInfo

from agent.event_extractor import extract_career_event
from utils.event_manager import create_career_event


# --------------------------------------------------
# COMMON FOLLOW-UP SERVICE
# --------------------------------------------------

def handle_followup(user_id, conversation_id, user_message):

    context = build_context(user_id, conversation_id)

    if context is None:
        return None

    history = context.pop("conversation_history")

    feature = context["feature"]

    system_prompt = get_system_prompt(feature)

    prompt = f"""
    Relevant career context:

    {json.dumps(context, indent=4, default=str)}

    Current user question:

    {user_message}
    """

    message_id = add_message(
        user_id,
        conversation_id,
        "user",
        user_message
    )

    if message_id is None:
        return None

    response = ask_claude(
        prompt,
        system_prompt=system_prompt,
        conversation_history=history
    )

    assistant_message_id = add_message(
        user_id,
        conversation_id,
        "assistant",
        response
    )

    if assistant_message_id is None:
        raise RuntimeError("Failed to save assistant response")

    return response


# --------------------------------------------------
# 1. LINKEDIN PROFILE ANALYSIS
# --------------------------------------------------

def start_profile_analysis(user_id):

    profile = get_user_profile(user_id)

    if profile is None or not profile.get("linkedin_url"):
        raise ValueError("Please complete your career profile first")

    profile_data, response = analyze_profile(
        profile["linkedin_url"],
        profile["target_role"],
        profile["target_market"]
    )

    if not profile_data:
        return None, response

    if not save_scraped_profile(user_id, profile_data):
        raise RuntimeError("Failed to save scraped profile")

    conversation_id = create_conversation(
        user_id,
        "profile_analysis",
        "LinkedIn Profile Analysis",
        {
            "linkedin_url": profile["linkedin_url"],
            "target_role": profile["target_role"],
            "target_market": profile["target_market"]
        }
    )

    add_message(
        user_id,
        conversation_id,
        "user",
        "Analyze my LinkedIn profile."
    )

    add_message(
        user_id,
        conversation_id,
        "assistant",
        response
    )

    return conversation_id, response


# --------------------------------------------------
# 2. JOB FIT SCORER
# --------------------------------------------------

def start_job_fit(user_id, job_description):

    profile = get_user_profile(user_id)

    if profile is None or not profile.get("profile_data"):
        raise ValueError("Please analyze your LinkedIn profile first")

    conversation_id = create_conversation(
        user_id,
        "job_fit",
        "Job Fit Analysis",
        {
            "job_description": job_description
        }
    )

    context = build_context(user_id, conversation_id)

    response = score_job_fit(
        profile["profile_data"],
        job_description,
        profile["target_role"],
        profile["target_market"],
        context=context
    )

    add_message(
        user_id,
        conversation_id,
        "user",
        job_description
    )

    add_message(
        user_id,
        conversation_id,
        "assistant",
        response
    )

    return conversation_id, response

# --------------------------------------------------
# 3. CAREER ROADMAP GENERATOR
# --------------------------------------------------

def start_career_roadmap(user_id):

    profile = get_user_profile(user_id)

    if profile is None or not profile.get("profile_data"):
        raise ValueError("Please analyze your LinkedIn profile first")

    conversation_id = create_conversation(
        user_id,
        "career_roadmap",
        "Career Roadmap",
        {
            "target_role": profile["target_role"],
            "target_market": profile["target_market"]
        }
    )

    context = build_context(user_id, conversation_id)

    response = generate_roadmap(
        profile["profile_data"],
        profile["target_role"],
        profile["target_market"],
        context=context
    )

    add_message(
        user_id,
        conversation_id,
        "user",
        "Generate a personalized career roadmap for me."
    )

    add_message(
        user_id,
        conversation_id,
        "assistant",
        response
    )

    return conversation_id, response


# --------------------------------------------------
# 4. INTERNSHIP FINDER
# --------------------------------------------------

def start_internship_search(user_id, country="us"):

    profile = get_user_profile(user_id)

    if profile is None or not profile.get("profile_data"):
        raise ValueError("Please analyze your LinkedIn profile first")

    query = (
        f"{profile['target_role']} internships "
        f"in {profile['target_market']}"
    )

    job_listings = search_jobs(query, country)

    conversation_id = create_conversation(
        user_id,
        "internship_finder",
        "Internship Search",
        {
            "target_role": profile["target_role"],
            "target_market": profile["target_market"],
            "search_query": query,
            "job_listings": job_listings,
            "retrieved_at": datetime.now(
                ZoneInfo("UTC")
            ).isoformat()
        }
    )

    context = build_context(user_id, conversation_id)

    response = find_internships(
        profile["profile_data"],
        profile["target_role"],
        profile["target_market"],
        context=context
    )

    add_message(
        user_id,
        conversation_id,
        "user",
        "Find suitable internships based on my profile."
    )

    add_message(
        user_id,
        conversation_id,
        "assistant",
        response
    )

    return conversation_id, response

# --------------------------------------------------
# 5. LINKEDIN POST GENERATOR
# --------------------------------------------------

def start_linkedin_post(user_id, achievement, post_type):

    profile = get_user_profile(user_id)

    if profile is None or not profile.get("profile_data"):
        raise ValueError("Please analyze your LinkedIn profile first")

    profile_data = profile["profile_data"].copy()

    profile_data["goals"] = profile["target_role"]

    response = draft_linkedin_post(
        profile_data,
        achievement,
        post_type
    )

    conversation_id = create_conversation(
        user_id,
        "linkedin_post",
        "LinkedIn Post Draft",
        {
            "achievement": achievement,
            "post_type": post_type
        }
    )

    add_message(
        user_id,
        conversation_id,
        "user",
        f"Draft a {post_type} post about: {achievement}"
    )

    add_message(
        user_id,
        conversation_id,
        "assistant",
        response
    )

    return conversation_id, response


# --------------------------------------------------
# 6. CAREER DISCOVERY
# --------------------------------------------------

def begin_career_discovery(user_id):

    conversation_id = create_conversation(
        user_id,
        "career_discovery",
        "Career Discovery",
        {}
    )

    response = handle_followup(
        user_id,
        conversation_id,
        "Help me discover a suitable career path based on "
        "my existing skills, experience and interests. "
        "Ask me questions about any information you are missing."
    )

    return conversation_id, response

def suggest_career_event(user_id, user_message):

    profile = get_user_profile(user_id) or {}

    timezone = profile.get("timezone") or "UTC"

    current_date = datetime.now(
        ZoneInfo(timezone)
    ).date().isoformat()

    event = extract_career_event(
        user_message,
        current_date,
        timezone
    )

    return event


def confirm_career_event(user_id, event):

    allowed_types = [
        "interview",
        "application_deadline",
        "assessment",
        "career_event"
    ]

    if event["event_type"] not in allowed_types:
        raise ValueError("Invalid event type")

    event_date = date.fromisoformat(event["event_date"])

    event_id = create_career_event(
        user_id,
        event["title"],
        event["event_type"],
        event_date,
        event["description"]
    )

    return event_id