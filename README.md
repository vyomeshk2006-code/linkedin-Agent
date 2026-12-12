# LinkedIn Career Agent

An AI-powered LinkedIn career agent that analyzes your profile, identifies gaps, builds a personalized roadmap, and helps you land your target role.

**[Try the live app →](https://linkedin-agent-07.streamlit.app)**

## What it does

This isn't a static profile scorer — it's a conversational AI agent that scrapes real LinkedIn data (profile fields and posts) and uses Claude to give specific, evidence-based feedback instead of generic advice.

- **Profile Analysis** — Full section-by-section audit of your headline, about, experience, skills, projects, and posts, with a rating and specific rewrite suggestions
- **Career Roadmap** — Personalized plan with specific certifications, projects, and a month-by-month timeline based on your actual background and target role
- **Job Fit Scorer** — Paste any job description and get an honest fit score, gap analysis, and positioning advice based on what you've actually built
- **Internship Finder** — Realistic assessment of which internships you're eligible for now versus which need more work
- **Draft LinkedIn Post** — Turns a project or achievement into a well-written post
- **Career Discovery** — A guided conversation for users who aren't sure what career path to pursue
- **Follow-up questions** — Every feature supports a back-and-forth conversation, not just a one-shot response
- **Persistent memory** — Reopens your saved profile, results, and conversations with a recovery code

## Tech stack

- **Python**
- **Claude API (Anthropic)** — powers all analysis, reasoning, and conversation
- **Apify** — scrapes public LinkedIn profile and post data
- **Streamlit** — web interface and deployment
- **pytest** — Unit and Streamlit integration tests

## How it works

1. Enter your name and LinkedIn profile URL. The first time you continue, save the recovery code somewhere private and enter your career goal and target market.
2. Enter your Anthropic and Apify API keys to analyze your LinkedIn profile and recent posts.
3. Follow-up questions give Claude excerpts from your profile, your saved analysis, the current feature result, and recent turns from that feature.
4. In a new browser session, use the same LinkedIn URL and your recovery code to open your saved work. You can generate answers with only an Anthropic key. Use **Refresh LinkedIn Profile** with an Apify key when you want to fetch updated information.

## Saved memory

`memory/user_sessions.json` is a file on the server. Each new record uses a hash of the normalized LinkedIn profile URL and stores the URL, name, career goal, market, scraped profile and posts, latest result for each generated feature, conversation history, discovery status, timestamps, and a hash of the recovery code. The API keys and the recovery code itself stay out of the JSON. The app removes known session credentials if they appear in saved text. The recovery code grants access to the record. Keep it private, because the app has no account sign-in or code reset.

A local installation keeps the file across browser sessions and application restarts for as long as the file remains in the same working directory. The app has no expiration timer. Streamlit Community Cloud can discard local files, so saved memory on the hosted demo is temporary. [Streamlit storage documentation](https://docs.streamlit.io/develop/concepts/connections/connecting-to-data#basic-usage)

If you have a name-based record from an earlier version, run `python main.py` from the same working directory before creating the new record. Enter the original name and LinkedIn URL, leave the recovery code blank, and confirm the import only after verifying the old record belongs to you. The CLI copies the matching profile and history into a protected record and shows the recovery code. It leaves the old record on disk.

## Testing

Install pytest in the project's virtual environment and run the full suite. The tests mock Claude and Apify, so they use no API credits.

```bash
python -m pip install pytest
python -m pytest -q
```

## Running it locally

```bash
git clone https://github.com/vyomeshk2006-code/linkedin-Agent.git
cd linkedin-Agent
python -m venv venv
venv\Scripts\activate     # Windows
pip install -r requirements.txt
```

Create a `.env` file in the root with your own keys:

```
ANTHROPIC_API_KEY=your_key_here
APIFY_API_KEY=your_key_here
```

Run the CLI version:

```bash
python main.py
```

Or run the web version locally:

```bash
streamlit run streamlit_app.py
```

## Why bring-your-own-API-keys?

The web app passes the sidebar keys directly to their respective providers for the current request. An Anthropic key is required for generated answers, and an Apify key is required when analyzing or refreshing the profile.

## Project structure

```
linkedin-agent/
├── agent/              # Core agent logic — one file per feature
├── tools/               # Claude API and Apify scraper connections
├── utils/               # Memory manager and shared helper functions
├── memory/              # Local session storage (gitignored)
├── main.py               # CLI version
├── streamlit_app.py      # Web app version
└── requirements.txt
```

## Built by

Vyomesh Kumar — CS sophomore at the University of South Florida

[LinkedIn](https://www.linkedin.com/in/vyomesh-kumar-730103380/) · [GitHub](https://github.com/vyomeshk2006-code)

## License

MIT
