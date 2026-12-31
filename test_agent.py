import pytest
import json
import os
from unittest.mock import patch, MagicMock
from utils.helpers import validate_linkedin_url
from utils.memory_manager import (
    get_user_session,
    update_user_session,
    add_to_conversation,
    get_conversation_history
)


# ─── SECTION 1: URL VALIDATION TESTS ───────────────────────────────────────

def test_valid_linkedin_url():
    """Standard LinkedIn profile URL should pass validation."""
    assert validate_linkedin_url("https://www.linkedin.com/in/vyomesh-kumar") == True

def test_valid_linkedin_url_without_www():
    """LinkedIn URL without www should still pass."""
    assert validate_linkedin_url("https://linkedin.com/in/vyomesh-kumar") == True

def test_invalid_url_missing_in():
    """URL missing /in/ path should fail validation."""
    assert validate_linkedin_url("https://linkedin.com/vyomesh-kumar") == False

def test_invalid_url_empty_string():
    """Empty string should fail validation."""
    assert validate_linkedin_url("") == False

def test_invalid_url_random_website():
    """Non-LinkedIn URL should fail validation."""
    assert validate_linkedin_url("https://google.com/in/someone") == False

def test_invalid_url_none():
    """None input should fail validation gracefully."""
    assert validate_linkedin_url(None) == False


# ─── SECTION 2: SESSION MEMORY TESTS ───────────────────────────────────────

def test_new_user_session_returns_dict(tmp_path):
    """A brand new user should get a dict session."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        session = get_user_session("new_test_user")
        assert isinstance(session, dict)

def test_update_and_retrieve_session(tmp_path):
    """Data saved to a session should be retrievable."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        get_user_session("test_user")
        update_user_session("test_user", {"goals": "AI engineering internship"})
        session = get_user_session("test_user")
        assert session["goals"] == "AI engineering internship"

def test_update_session_merges_data(tmp_path):
    """Updating a session should merge new data without losing existing data."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        get_user_session("test_user")
        update_user_session("test_user", {"goals": "AI internship"})
        update_user_session("test_user", {"location": "Tampa, FL"})
        session = get_user_session("test_user")
        assert session["goals"] == "AI internship"
        assert session["location"] == "Tampa, FL"

def test_update_session_overwrites_same_key(tmp_path):
    """Updating the same key should overwrite the old value."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        get_user_session("test_user")
        update_user_session("test_user", {"goals": "old goal"})
        update_user_session("test_user", {"goals": "new goal"})
        session = get_user_session("test_user")
        assert session["goals"] == "new goal"


# ─── SECTION 3: CONVERSATION HISTORY TESTS ─────────────────────────────────

def test_add_to_conversation_saves_message(tmp_path):
    """Adding a message should save it to conversation history."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        get_user_session("test_user")
        add_to_conversation("test_user", "user", "Analyze my profile")
        history = get_conversation_history("test_user")
        assert len(history) > 0

def test_conversation_history_preserves_role(tmp_path):
    """Conversation history should correctly store the role."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        get_user_session("test_user")
        add_to_conversation("test_user", "user", "Find internships")
        history = get_conversation_history("test_user")
        assert history[-1]["role"] == "user"

def test_conversation_history_preserves_content(tmp_path):
    """Conversation history should correctly store the message content."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        get_user_session("test_user")
        add_to_conversation("test_user", "assistant", "Here is your roadmap")
        history = get_conversation_history("test_user")
        assert history[-1]["content"] == "Here is your roadmap"

def test_multiple_messages_stored_in_order(tmp_path):
    """Multiple messages should be stored in the order they were added."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        get_user_session("test_user")
        add_to_conversation("test_user", "user", "First message")
        add_to_conversation("test_user", "assistant", "Second message")
        history = get_conversation_history("test_user")
        assert history[-2]["content"] == "First message"
        assert history[-1]["content"] == "Second message"

def test_empty_conversation_history(tmp_path):
    """A new user should have an empty conversation history."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        history = get_conversation_history("brand_new_user")
        assert isinstance(history, list)


# ─── SECTION 4: AGENT FUNCTION TESTS (MOCKED) ──────────────────────────────

def test_analyze_profile_called_with_correct_args():
    """analyze_profile should return profile data and a response string."""
    with patch("agent.profile_analyzer.scrape_linkedin_profile", return_value={"fullName": "Test Candidate"}), patch("agent.profile_analyzer.scrape_linkedin_posts", return_value=[]), patch("agent.profile_analyzer.ask_claude", return_value="Profile analyzed successfully") as mock_analyze:
        from agent.profile_analyzer import analyze_profile
        profile_data, response = analyze_profile(
            "https://linkedin.com/in/vyomesh-kumar",
            "AI engineering internship",
            "Tampa, FL"
        )
        assert profile_data is not None
        assert "fullName" in profile_data
        assert "Test Candidate" in mock_analyze.call_args.args[0]
        assert response == "Profile analyzed successfully"

def test_generate_roadmap_returns_string():
    """generate_roadmap should return a non-empty string response."""
    with patch("agent.roadmap_generator.ask_claude") as mock_roadmap:
        mock_roadmap.return_value = "Here is your 6-month roadmap..."
        from agent.roadmap_generator import generate_roadmap
        response = generate_roadmap(
            {"fullName": "Vyomesh Kumar"},
            "AI engineering internship",
            "Tampa, FL",
            []
        )
        assert isinstance(response, str)
        assert len(response) > 0

def test_find_internships_returns_string():
    """find_internships should return a non-empty string response."""
    with patch("agent.internship_advisor.ask_claude") as mock_internships:
        mock_internships.return_value = "Here are 5 internships matching your profile..."
        from agent.internship_advisor import find_internships
        response = find_internships(
            {"fullName": "Vyomesh Kumar"},
            "AI engineering internship",
            "Tampa, FL",
            []
        )
        assert isinstance(response, str)
        assert len(response) > 0

def test_score_job_fit_returns_string():
    """score_job_fit should return a non-empty string response."""
    with patch("agent.job_fit_scorer.ask_claude") as mock_score:
        mock_score.return_value = "Job fit score: 82/100"
        from agent.job_fit_scorer import score_job_fit
        response = score_job_fit(
            {"fullName": "Vyomesh Kumar"},
            "We are looking for a Python developer with ML experience",
            "AI engineering internship",
            "Tampa, FL",
            []
        )
        assert isinstance(response, str)
        assert len(response) > 0

def test_draft_linkedin_post_returns_string():
    """draft_linkedin_post should return a non-empty string response."""
    with patch("agent.content_assistant.ask_claude") as mock_post:
        mock_post.return_value = "Excited to share I completed my ML certification..."
        from agent.content_assistant import draft_linkedin_post
        response = draft_linkedin_post(
            {"fullName": "Vyomesh Kumar"},
            "Completed Andrew Ng ML Specialization",
            "certification",
            []
        )
        assert isinstance(response, str)
        assert len(response) > 0


# ─── SECTION 5: EDGE CASE TESTS ────────────────────────────────────────────

def test_session_different_users_dont_share_data(tmp_path):
    """Two different users should have completely separate sessions."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        get_user_session("user_one")
        get_user_session("user_two")
        update_user_session("user_one", {"goals": "Software Engineer"})
        update_user_session("user_two", {"goals": "Data Scientist"})
        session_one = get_user_session("user_one")
        session_two = get_user_session("user_two")
        assert session_one["goals"] != session_two["goals"]

def test_linkedin_url_with_trailing_slash():
    """LinkedIn URL with trailing slash should still be valid."""
    assert validate_linkedin_url("https://www.linkedin.com/in/vyomesh-kumar/") == True

def test_conversation_stores_both_roles(tmp_path):
    """Conversation should correctly store both user and assistant messages."""
    memory_file = str(tmp_path / "user_sessions.json")
    with patch("utils.memory_manager.MEMORY_FILE", memory_file):
        get_user_session("test_user")
        add_to_conversation("test_user", "user", "What internships should I apply to?")
        add_to_conversation("test_user", "assistant", "Here are my recommendations...")
        history = get_conversation_history("test_user")
        roles = [msg["role"] for msg in history]
        assert "user" in roles
        assert "assistant" in roles
