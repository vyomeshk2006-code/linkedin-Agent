import json
import re
from datetime import datetime
from urllib.parse import quote, unquote, urlsplit

def format_profile_for_claude(profile_data):
    return json.dumps(profile_data, indent=2)

def print_section(title):
    print("\n"+ "="*50)
    print(f" {title}")
    print("="*50)

def print_agent_response(response):
    print(f"\n🤖 Agent: {response}\n")

def print_user_message(message):
    print(f"\n👤 You: {message}\n")

def get_timestamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def truncate_text(text, max_length=500):
    if len(text) > max_length:
        return text[:max_length] + "..."
    return text

def validate_linkedin_url(url):
    return normalize_linkedin_url(url) is not None


def normalize_linkedin_url(url):
    if not isinstance(url, str) or not url.strip():
        return None

    url = url.strip()
    try:
        parsed = urlsplit(url if '://' in url else f'https://{url}')
        if parsed.scheme not in {'http', 'https'} or parsed.netloc != parsed.netloc.strip():
            return None
        host = parsed.netloc.lower()
        if not re.fullmatch(r'(?:www\.|[a-z]{2}\.)?linkedin\.com', host):
            return None
        match = re.fullmatch(r'/in/([^/]+)/?', parsed.path, flags=re.IGNORECASE)
        if not match:
            return None
        slug = unquote(match.group(1)).casefold()
        if not re.fullmatch(r'[\w-]+', slug):
            return None
        return f'https://www.linkedin.com/in/{quote(slug)}'
    except ValueError:
        return None

def extract_post_texts(posts):
    if not posts:
        return "No posts found in scraped data."
    texts = []
    for i, post in enumerate(posts, 1):
        if isinstance(post, dict):
            text = (post.get('text') or post.get('content') or post.get('postText') 
                    or post.get('description') or post.get('commentary') or post.get('body'))
            if text:
                texts.append(f"Post {i}: {text}")
            else:
                texts.append(f"Post {i} (raw data, no clear text field found): {post}")
        else:
            texts.append(f"Post {i}: {post}")
    return "\n\n".join(texts)
