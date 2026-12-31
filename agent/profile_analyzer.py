from tools.claude_client import ask_claude
from tools.apify_scraper import scrape_linkedin_profile, scrape_linkedin_posts
from utils.helpers import format_profile_for_claude, print_section
from utils.errors import UpstreamError
from agent.prompts import get_system_prompt

def fetch_profile(linkedin_url):
    """Scrape the profile and recent posts. Posts are optional; the profile is not."""
    print_section("Scraping LinkedIn Profile")
    profile_data = scrape_linkedin_profile(linkedin_url)
    if not profile_data:
        return None

    try:
        profile_data["posts"] = scrape_linkedin_posts(linkedin_url) or []
    except UpstreamError:
        profile_data["posts"] = []
        profile_data["posts_unavailable"] = True
    return profile_data


def evaluate_profile(profile_data, user_goals, location):
    formatted_profile = format_profile_for_claude({k: v for k, v in profile_data.items() if k != "posts"})
    if profile_data.get("posts"):
        formatted_posts = format_profile_for_claude(profile_data["posts"])
    elif profile_data.get("posts_unavailable"):
        formatted_posts = "Posts could not be retrieved. Do not assume the user has none."
    else:
        formatted_posts = "No posts found"

    system_prompt = get_system_prompt("profile_analysis")

    prompt = f"""
      Target Role: {user_goals}
      Target Market: {location or "Not specified"}

      LinkedIn Profile:
      {formatted_profile}

      Recent Posts:
      {formatted_posts}
      
      Provide the following analysis:

      1. Overall profile rating out of 10, with justification
      if sufficient information is available.
      
      2. Current profile leaning and alignment with the target role.
      
      3. Section-by-section improvements:
      - Headline and About section, including suggested rewrites.
      - Experience, education, skills and certifications.
      - Projects, featured section and external links.
      - Posts, networking and recommendations.
      - Profile appearance and job preferences, if available.
      
      4. Top three critical gaps affecting the user's candidacy.
      
      5. Three quick improvements the user can make today.
      
      6. Practical career development recommendations beyond LinkedIn.
      
      Base assessments on available evidence.
      Mark unavailable information as unavailable rather than missing.
      Prioritize existing projects before suggesting new ones.
      Do not invent achievements or unverified opportunities.
      """

    print_section("Analyzing Your Profile")
    return ask_claude(prompt, system_prompt=system_prompt)


def analyze_profile(linkedin_url, user_goals, location):
    profile_data = fetch_profile(linkedin_url)
    if not profile_data:
        return None, "Failed to scrape LinkedIn profile. Apify did not return any data — please check your Apify account or try again later."
    return profile_data, evaluate_profile(profile_data, user_goals, location)
