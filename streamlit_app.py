import streamlit as st

from agent.career_advisor import process_career_answer, start_career_discovery
from agent.content_assistant import draft_linkedin_post
from agent.followup import answer_followup
from agent.internship_advisor import find_internships
from agent.job_fit_scorer import score_job_fit
from agent.profile_analyzer import analyze_profile
from agent.roadmap_generator import generate_roadmap
from utils.helpers import normalize_linkedin_url
from utils.memory_manager import (
    get_feature_history,
    open_profile_session,
    record_exchange,
    update_user_session,
)

st.set_page_config(
    page_title="LinkedIn Career Agent",
    page_icon="💼",
    layout="wide"
)


def setup_sidebar():
    st.sidebar.title("⚙️ Configuration")
    st.sidebar.markdown("---")
    st.sidebar.subheader("🔑 API Keys")
    st.sidebar.markdown("Get your free API keys:")
    st.sidebar.markdown("- [Anthropic API Key](https://console.anthropic.com)")
    st.sidebar.markdown("- [Apify API Key](https://console.apify.com)")

    anthropic_key = st.sidebar.text_input("Anthropic API Key", type="password", placeholder="sk-ant-...")
    apify_key = st.sidebar.text_input("Apify API Key", type="password", placeholder="apify_api_...")

    st.sidebar.markdown("---")
    st.sidebar.markdown("Built by Vyomesh Kumar")
    st.sidebar.markdown("[GitHub](https://github.com/vyomeshk2006-code)")

    return anthropic_key.strip(), apify_key.strip()


def setup_user_info():
    st.subheader("👤 Your Profile")
    col1, col2 = st.columns(2)
    name = col1.text_input("Your Name").strip()
    linkedin_url = col2.text_input("LinkedIn Profile URL")
    return name, normalize_linkedin_url(linkedin_url)


def restore_profile_session(profile_url):
    state = st.session_state
    if state.get("active_profile_url") != profile_url:
        state.pop("active_profile_url", None)
        state.pop("active_recovery_code", None)
        state.pop("show_recovery_code", None)
        state.pop("profile_session", None)
    if not profile_url:
        st.info("Enter your name and a valid LinkedIn profile URL to continue.")
        st.stop()

    recovery_code = state.get("active_recovery_code")
    if recovery_code:
        user_id, session, _ = open_profile_session(profile_url, recovery_code)
        if session is not None:
            state.profile_session = session
            return user_id, recovery_code
        state.pop("active_recovery_code", None)
        state.pop("show_recovery_code", None)
        state.pop("profile_session", None)

    recovery_input = st.text_input(
        "Memory recovery code", type="password", key=f"recovery_{profile_url}",
        help="Enter the code you saved previously. Leave this blank the first time.",
    )
    if st.button("Continue", key="open_profile"):
        user_id, session, new_code = open_profile_session(profile_url, recovery_input.strip())
        if session is None:
            st.error("Unable to open saved memory. Check the profile URL and recovery code.")
            st.stop()
        state.active_profile_url = profile_url
        state.active_recovery_code = new_code or recovery_input.strip()
        state.show_recovery_code = new_code is not None
        st.rerun()
    st.stop()


def render_conversation(messages):
    for message in messages:
        speaker = "You" if message["role"] == "user" else "Agent"
        st.markdown(f"**{speaker}:** {message['content']}")


def render_followup(feature, user_id, session, api_key, save):
    result = (session.get("feature_results") or {}).get(feature)
    if not result:
        return

    st.markdown(result)
    st.markdown("---")
    st.markdown("**💬 Have a follow-up question about this?**")

    messages = get_feature_history(session, feature, {"followup"})
    widget_id = f"{user_id}_{feature}_{len(messages)}"
    followup = st.text_input("Ask a follow-up question", key=f"followup_input_{widget_id}").strip()
    if st.button("Ask", key=f"followup_btn_{widget_id}") and followup:
        if not api_key:
            st.warning("Enter your Anthropic API key to ask a question.")
        else:
            with st.spinner("Thinking..."):
                response = answer_followup(session, feature, followup, api_key=api_key)
            save(feature, "followup", response, question=followup)
            st.rerun()

    render_conversation(messages)


def main():
    anthropic_key, apify_key = setup_sidebar()

    st.title("💼 LinkedIn Career Agent")
    st.markdown("*Your AI-powered career coach — analyze your profile, build your roadmap, and land your target role*")
    st.markdown("---")

    name, linkedin_url = setup_user_info()
    user_id, recovery_code = restore_profile_session(linkedin_url if name else None)
    session = st.session_state.profile_session

    if st.session_state.get("show_recovery_code"):
        st.info("Save this recovery code somewhere private. You will need it to open saved memory in a new browser session.")
        st.code(recovery_code)

    col1, col2 = st.columns(2)
    goals = col1.text_input("Target Role/Goal", value=session.get("goals") or "", key=f"goals_{user_id}").strip()
    location = col2.text_input(
        "Target Job Market / City-Country", value=session.get("location") or "", key=f"location_{user_id}",
    ).strip()
    if not goals or not location:
        st.info("Enter your target role or goal and target job market to continue.")
        st.stop()

    secret_values = (anthropic_key, apify_key)
    profile_details = {"name": name, "goals": goals, "location": location}
    if any(session.get(key) != value for key, value in profile_details.items()):
        update_user_session(
            user_id, profile_details,
            recovery_code=recovery_code, secret_values=secret_values,
        )
        _, session, _ = open_profile_session(linkedin_url, recovery_code)
        if session is None:
            st.rerun()
        st.session_state.profile_session = session

    profile_data = session.get("profile_data")

    def save(feature, kind, response, *, question=None, updates=None):
        record_exchange(
            user_id, feature, kind, response, question=question, updates=updates,
            recovery_code=recovery_code, secret_values=secret_values,
        )

    def can_generate(*, needs_profile=True):
        if needs_profile and not profile_data:
            st.warning("Please analyze your profile first in the Profile Analysis tab.")
            return False
        if not anthropic_key:
            st.warning("Enter your Anthropic API key in the sidebar to generate a response.")
            return False
        return True

    st.markdown("---")
    st.subheader("🚀 What would you like to do?")
    if profile_data:
        st.success("Your saved LinkedIn profile is ready to use.")
    else:
        st.info("Start with Profile Analysis to use your LinkedIn data in the career features.")

    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
        "📊 Profile Analysis", "🗺️ Career Roadmap",
        "💼 Internships", "✅ Job Fit Score", "✍️ Draft Post", "🧭 Career Discovery"
    ])

    with tab1:
        st.subheader("📊 LinkedIn Profile Analysis")
        st.markdown("Get a comprehensive audit of your LinkedIn profile with specific recommendations for every section.")

        label = "🔄 Refresh LinkedIn Profile" if profile_data else "🔍 Analyze My Profile"
        if st.button(label, type="primary", key="analyze") and can_generate(needs_profile=False):
            if not apify_key:
                st.warning("Enter your Apify API key in the sidebar to fetch your LinkedIn profile.")
            else:
                with st.spinner("Scraping your LinkedIn profile... (this can take a few minutes)"):
                    scraped, response = analyze_profile(
                        linkedin_url, goals, location, api_key=anthropic_key, apify_key=apify_key,
                    )
                if scraped:
                    if not scraped.get("posts") and profile_data and profile_data.get("posts"):
                        scraped["posts"] = profile_data["posts"]
                    save("profile", "result", response, question="Analyze my LinkedIn profile",
                         updates={"profile_data": scraped})
                    st.rerun()
                else:
                    st.error(response)

        render_followup("profile", user_id, session, anthropic_key, save)

    with tab2:
        st.subheader("🗺️ Career Roadmap")
        st.markdown("Get a personalized action plan with specific certifications, projects, and timeline.")

        if st.button("🗺️ Generate My Roadmap", type="primary", key="roadmap") and can_generate():
            with st.spinner("Building your personalized roadmap..."):
                response = generate_roadmap(profile_data, goals, location, api_key=anthropic_key)
            save("roadmap", "result", response, question="Generate my career roadmap")
            st.rerun()

        render_followup("roadmap", user_id, session, anthropic_key, save)

    with tab3:
        st.subheader("💼 Internship Opportunities")
        st.markdown("Find internships you're eligible for right now and what you need for your dream companies.")

        if st.button("💼 Find Internships", type="primary", key="internships") and can_generate():
            with st.spinner("Finding internship opportunities..."):
                response = find_internships(profile_data, goals, location, api_key=anthropic_key)
            save("internship", "result", response, question="Find internship opportunities")
            st.rerun()

        render_followup("internship", user_id, session, anthropic_key, save)

    with tab4:
        st.subheader("✅ Job Fit Scorer")
        st.markdown("Paste a job description and find out exactly how well you match it — plus what to fix before you apply.")

        job_description = st.text_area("Paste Job Description Here", height=200, key=f"job_description_{user_id}")
        if st.button("✅ Score My Fit", type="primary", key="jobfit") and can_generate():
            if not job_description.strip():
                st.warning("Please paste a job description.")
            else:
                with st.spinner("Scoring your job fit..."):
                    response = score_job_fit(profile_data, job_description, goals, location, api_key=anthropic_key)
                save("jobfit", "result", response, question="Score job fit")
                st.rerun()

        render_followup("jobfit", user_id, session, anthropic_key, save)

    with tab5:
        st.subheader("✍️ Draft LinkedIn Post")
        st.markdown("Tell us what you achieved and we'll write a LinkedIn post that gets engagement.")

        achievement = st.text_area(
            "What did you achieve? Be specific — what you built, learned, or accomplished, and details that matter (tech used, challenges, results).",
            height=120, key=f"achievement_{user_id}",
        )
        post_type = st.selectbox(
            "Post Type", ["certification", "project", "milestone", "learning"], key=f"post_type_{user_id}",
        )

        if st.button("✍️ Draft My Post", type="primary", key="post") and can_generate(needs_profile=False):
            if not achievement.strip():
                st.warning("Please describe your achievement with some detail.")
            else:
                profile_for_post = {"fullName": name, **(profile_data or {}), "goals": goals}
                with st.spinner("Drafting your LinkedIn post..."):
                    response = draft_linkedin_post(profile_for_post, achievement, post_type, api_key=anthropic_key)
                save("post", "result", response, question=f"Draft LinkedIn post about: {achievement}")
                st.rerun()

        render_followup("post", user_id, session, anthropic_key, save)

    with tab6:
        st.subheader("🧭 Career Discovery")
        st.markdown("Not sure what career path to pursue? Let our AI career counselor guide you through a conversation.")

        if not session.get("discovery_active"):
            if st.button("🧭 Start Career Discovery", type="primary", key="career") and can_generate(needs_profile=False):
                with st.spinner("Starting career discovery..."):
                    response = start_career_discovery(api_key=anthropic_key)
                save("discovery", "start", response, updates={"discovery_active": True})
                st.rerun()
        else:
            messages = get_feature_history(session, "discovery", {"start", "answer"}, since="start")
            conversation = st.container()
            widget_id = f"{user_id}_{len(messages)}"
            user_input = st.text_input("Your answer:", key=f"career_input_{widget_id}").strip()
            col1, col2 = st.columns([1, 4])
            if col1.button("Send", key=f"send_career_{widget_id}") and user_input and can_generate(needs_profile=False):
                with st.spinner("Thinking..."):
                    response = process_career_answer(user_input, messages, api_key=anthropic_key)
                save("discovery", "answer", response, question=user_input)
                st.rerun()
            if col2.button("End Discovery", key="end_career"):
                update_user_session(user_id, {"discovery_active": False}, recovery_code=recovery_code)
                st.rerun()
            with conversation:
                render_conversation(messages)


if __name__ == "__main__":
    main()
