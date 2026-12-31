from datetime import date
from tools.claude_client import ask_claude
from utils.helpers import print_section
from agent.prompts import get_system_prompt


def generate_roadmap(profile_data, user_goals, location,
                     conversation_history=None, context=None):

    if context is None:
        context = {}

    today = context.get("current_date") or date.today().isoformat()
    timezone = context.get("timezone", "Not specified")
    upcoming_events = context.get("upcoming_events", [])

    system_prompt = get_system_prompt("career_roadmap")

    prompt = f"""
    Today's date: {today}
    User Timezone: {timezone}

    Recorded Upcoming Career Events:
    {upcoming_events}

    Target Role: {user_goals or "Not specified"}
    Target Market: {location or "Not specified"}

    Current Profile:
    {profile_data}

    Create a personalized career development roadmap containing:

    1. CURRENT LEVEL ASSESSMENT
       - Identify existing skills, projects and experience.
       - Assess readiness for the target role.
       - Identify the most important skill gaps.

    2. SKILL DEVELOPMENT
       - Prioritize relevant technical and professional skills.
       - Recommend specific learning resources.
       - Include realistic learning time estimates and outcomes.

    3. PROJECT DEVELOPMENT
       - Evaluate the user's existing projects.
       - Suggest improvements to strengthen those projects.
       - Recommend new projects only when necessary.
       - Explain what each improvement demonstrates to employers.

    4. CERTIFICATIONS AND RESOURCES
       - Recommend certifications only when relevant.
       - Prioritize free or affordable learning resources.
       - Explain the practical value of each recommendation.

    5. PERSONALIZED TIMELINE
       - Adapt the roadmap to the user's goals and deadlines.
       - Respect available study time and other commitments.
       - Prioritize upcoming interviews and application deadlines.
       - Create daily, weekly or monthly milestones as appropriate.
       - If preparation time is unknown, ask for clarification
         or clearly state any planning assumptions.

    6. IMMEDIATE ACTION PLAN
       - Identify the most important tasks to start with.
       - Include measurable learning and project milestones.
       - Recommend practical ways to assess progress.

    Prioritize depth of understanding over accumulating technologies.
    Avoid unnecessary projects and certifications.
    Do not assume a fixed six-month preparation period.
    Do not recommend completing unrealistic workloads.
    Use known dates and clearly stated user deadlines.
    Do not assume the user has no deadlines simply because
    no career events have been recorded.
    """

    print_section("Generating Your Roadmap")

    response = ask_claude(
        prompt,
        system_prompt=system_prompt,
        conversation_history=conversation_history
    )

    return response