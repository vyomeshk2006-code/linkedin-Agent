from tools.claude_client import ask_claude
from utils.helpers import print_section
from agent.prompts import get_system_prompt

def draft_linkedin_post(user_profile_data, achievement, post_type, conversation_history=None):
    
    system_prompt = get_system_prompt("linkedin_post")
    
    prompt = f"""
Write a personalized LinkedIn post based on the following information:

Name: {user_profile_data.get('fullName', 'Unknown')}
Headline: {user_profile_data.get('headline', 'Not provided')}
Target Role: {user_profile_data.get('goals', 'Not provided')}

Achievement or Update:
{achievement}

Post Type:
{post_type}

Follow these guidelines:

- Start with an engaging but genuine hook.
- Explain the achievement and its significance.
- Highlight relevant skills, lessons and accomplishments.
- Connect the achievement to the user's professional goals
  where appropriate.
- Use natural, personal and professional language.
- Use short paragraphs and readable formatting.
- Include a closing thought or question when appropriate.
- Avoid excessive emojis, hashtags and unnecessary jargon.

Adapt the content to the post type:

- Certification: Learning journey and acquired skills.
- Project: Problem solved, technologies used and outcomes.
- Milestone: Achievement, reflection and next steps.
- Learning: Key insights and practical takeaways.

Also provide:
- Three to five relevant hashtags.
- One alternative opening hook.

Do not invent project outcomes, metrics, personal experiences
or achievements.

Do not claim a guaranteed best posting time or engagement level
without supporting audience data.
"""
    
    print_section("Drafting Your LinkedIn Post")
    response = ask_claude(prompt, system_prompt=system_prompt, conversation_history=conversation_history)
    
    return response