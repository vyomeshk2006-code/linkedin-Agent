from datetime import date
from tools.claude_client import ask_claude
from utils.helpers import print_section, extract_post_texts
from agent.prompts import get_system_prompt

def score_job_fit(profile_data, job_description, user_goals, location, conversation_history=None, context=None):
    
    if context is None:
        context = {}
    today = context.get("current_date") or date.today().isoformat()
    timezone = context.get("timezone", "Not specified")
    upcoming_events = context.get("upcoming_events", [])

    clean_posts = extract_post_texts(profile_data.get("posts", []))
    profile_without_posts = {k: v for k, v in profile_data.items() if k != "posts"}
    
    system_prompt = get_system_prompt("job_fit")
    
    
    prompt = f"""
    Today's date: {today}
    User Timezone: {timezone}
    
    Recorded Upcoming Career Events:
    {upcoming_events}
    Target Role: {user_goals or "Not specified"}
    Target Market: {location or "Not specified"}

    Candidate Profile:
    {profile_without_posts}

    Technical Work and LinkedIn Posts:
    {clean_posts}

    Job Description:
    {job_description}

    Provide the following analysis:

    1. PROJECTS AND TECHNICAL WORK
        Identify relevant projects and technical accomplishments
        from the candidate's profile, experience and posts.

    2. FIT SCORE
        Provide a justified overall score out of 10 if sufficient
        information is available.

    3. REQUIREMENT ANALYSIS
        Separate required and preferred qualifications.
        Identify which requirements are met, unmet or unverified.
        Reference specific evidence from the candidate's profile.

    4. SKILL GAPS
        Identify important gaps and suggest realistic preparation
        timelines where possible.

    5. APPLICATION DECISION
        Recommend whether to apply now, improve qualifications
        first, or prioritize other opportunities.
        Consider application deadlines if provided.

    6. APPLICATION TAILORING
        Suggest relevant keywords, projects to highlight,
        experience improvements and cover letter guidance.

    Trust explicitly stated academic status and graduation dates.
    Do not assume that unmentioned skills are absent.
    Do not recommend fabricating experience or qualifications.
    Do not guarantee interview selection or hiring outcomes.
"""
    
    print_section("Scoring Job Fit")
    response = ask_claude(prompt, system_prompt=system_prompt, conversation_history=conversation_history)
    
    return response
