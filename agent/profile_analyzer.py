from tools.claude_client import ask_claude
from tools.apify_scraper import scrape_linkedin_profile, scrape_linkedin_posts
from utils.helpers import format_profile_for_claude, print_section
from agent.prompts import get_system_prompt

def analyze_profile(linkedin_url, user_goals, location):

    print_section("Scraping LinkedIn Profile")
    print("Fetching profile data, please wait...")

    try:
        profile_data = scrape_linkedin_profile(linkedin_url)
    except Exception as e:
        return None, f"⚠️ Failed to scrape LinkedIn profile.\n\n**Reason:** {str(e)}"

    if not profile_data:
        return None, "Failed to scrape LinkedIn profile. Apify did not return any data — please check your Apify account or try again later."

    print("Fetching your posts, please wait...")
    posts_data = scrape_linkedin_posts(linkedin_url)
    profile_data["posts"] = posts_data if posts_data else []

    formatted_profile = format_profile_for_claude(profile_data)
    formatted_posts = format_profile_for_claude(posts_data) if posts_data else "No posts found"

    system_prompt = get_system_prompt("profile_analysis")

    prompt = f"""
      Target Role: {user_goals}
      Target Market: {location}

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
    response = ask_claude(prompt, system_prompt=system_prompt)

    return profile_data, response