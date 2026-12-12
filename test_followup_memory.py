import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from streamlit.testing.v1 import AppTest

from main import get_user_info
from utils.helpers import normalize_linkedin_url
from utils.memory_manager import (
    get_feature_history,
    get_user_session,
    load_memory,
    open_profile_session,
    record_exchange,
    update_user_session,
)

APP_PATH = Path(__file__).with_name("streamlit_app.py")
ALPHA = "https://www.linkedin.com/in/alex-alpha"
BETA = "https://www.linkedin.com/in/alex-beta"
ANTHROPIC = "sk-ant-testing-only-123456789"
APIFY = "apify_api_testing_only_123456789"
GOALS = "Software and AI engineering"
LOCATION = "Tampa, FL"
ANALYSIS = "Profile audit: highlight the document ranking project."
FOLLOWUP = "Hybrid profile rating: 8/10 based on the document ranking project."
QUESTION = "What if my profile was a mix of software engineering and AI engineering?"


@pytest.fixture
def memory_file(tmp_path, monkeypatch):
    path = tmp_path / "user_sessions.json"
    monkeypatch.setattr("utils.memory_manager.MEMORY_FILE", path)
    return path


@pytest.fixture
def providers(monkeypatch, memory_file):
    client = Mock()
    anthropic = Mock(return_value=client)

    def scrape(url, **kwargs):
        return {
            "fullName": "Alex",
            "skills": ["Python", "PyTorch"] if url == ALPHA else ["Rust"],
            "projects": [{"title": "Document ranking project" if url == ALPHA else "Rust renderer"}],
            "education": [{"degree": "Computer Science"}],
            "experiences": [{"company": "Example Labs"}],
            "internalProviderMetadata": "exclude-from-followup",
        }

    profile = Mock(side_effect=scrape)
    posts = Mock(return_value=[{"text": "I built a vector search demo.", "providerId": "hidden-post-metadata"}])
    monkeypatch.setattr("tools.claude_client.Anthropic", anthropic)
    monkeypatch.setattr("agent.profile_analyzer.scrape_linkedin_profile", profile)
    monkeypatch.setattr("agent.profile_analyzer.scrape_linkedin_posts", posts)

    def reply(answer):
        client.messages.create.return_value = SimpleNamespace(content=[SimpleNamespace(text=answer)])

    reply(ANALYSIS)
    return SimpleNamespace(anthropic=anthropic, create=client.messages.create, profile=profile, posts=posts, reply=reply)


def _field(app, label):
    return next(field for field in app.text_input if field.label == label)


def _open(app, url=ALPHA, name="Alex Smith", code=""):
    _field(app, "Your Name").set_value(name)
    _field(app, "LinkedIn Profile URL").set_value(url)
    app.run()
    _field(app, "Memory recovery code").set_value(code)
    app.button(key="open_profile").click().run()
    assert not app.exception
    return app


def _new_app():
    return AppTest.from_file(str(APP_PATH), default_timeout=15).run()


def _analyze(app):
    _field(app, "Anthropic API Key").set_value(ANTHROPIC)
    _field(app, "Apify API Key").set_value(APIFY)
    _field(app, "Target Role/Goal").set_value(GOALS)
    _field(app, "Target Job Market / City-Country").set_value(LOCATION)
    app.run()
    app.button(key="analyze").click().run()
    assert not app.exception
    assert "Refresh LinkedIn Profile" in app.button(key="analyze").label


def _ask(app, feature, question):
    tab = next(tab for tab in app.tabs if any(f"_{feature}_" in w.key for w in tab.text_input if w.key))
    field = next(item for item in tab.text_input if item.label == "Ask a follow-up question")
    field.set_value(question)
    next(button for button in tab.button if button.label == "Ask").click().run()
    assert not app.exception


def _displayed(app):
    return "\n".join(item.value for item in app.markdown)


def test_first_followup_sends_real_profile_goals_and_analysis(providers, memory_file):
    app = _open(_new_app())
    _analyze(app)
    providers.reply(FOLLOWUP)
    _ask(app, "profile", QUESTION)

    request = providers.create.call_args.kwargs
    messages = request["messages"]
    context = messages[0]["content"]
    for fact in (GOALS, LOCATION, "PyTorch", "Document ranking project", "Computer Science", "Example Labs",
                 "vector search demo", ANALYSIS):
        assert fact in context
    assert context.count(ANALYSIS) == 1
    for irrelevant in ("internalProviderMetadata", "hidden-post-metadata", "recovery_digest", ANTHROPIC, APIFY):
        assert irrelevant not in context
    assert messages[-1] == {"role": "user", "content": QUESTION}
    assert sum(message["content"] == QUESTION for message in messages) == 1
    assert FOLLOWUP in _displayed(app)
    record, = load_memory().values()
    assert record["feature_results"]["profile"] == ANALYSIS
    assert record["profile_data"]["skills"] == ["Python", "PyTorch"]
    assert get_feature_history(record, "profile", {"followup"}) == [
        {"role": "user", "content": QUESTION}, {"role": "assistant", "content": FOLLOWUP}
    ]
    providers.profile.assert_called_once_with(ALPHA, apify_key=APIFY)
    providers.posts.assert_called_once_with(ALPHA, apify_key=APIFY)
    providers.anthropic.assert_called_with(api_key=ANTHROPIC)


def test_consecutive_followups_survive_reruns_and_new_browser_session(providers):
    app = _open(_new_app())
    code = app.code[0].value
    _analyze(app)
    providers.reply(FOLLOWUP)
    _ask(app, "profile", QUESTION)
    app.run()

    second_question = "Which of my projects supports your recommendation?"
    second_answer = "Lead with your vector search demo."
    providers.reply(second_answer)
    _ask(app, "profile", second_question)
    assert providers.create.call_args.kwargs["messages"][1:] == [
        {"role": "user", "content": QUESTION},
        {"role": "assistant", "content": FOLLOWUP},
        {"role": "user", "content": second_question},
    ]

    reopened = _open(_new_app(), "HTTPS://linkedin.com/In/ALEX-ALPHA/?trk=returning", code=code)
    assert ANALYSIS in _displayed(reopened)
    assert FOLLOWUP in _displayed(reopened)
    assert second_answer in _displayed(reopened)
    assert _field(reopened, "Target Role/Goal").value == GOALS
    assert _field(reopened, "Target Job Market / City-Country").value == LOCATION
    providers.profile.assert_called_once()
    providers.posts.assert_called_once()


def test_returning_user_can_generate_roadmap_and_follow_up_without_apify(providers):
    app = _open(_new_app())
    code = app.code[0].value
    _analyze(app)
    reopened = _open(_new_app(), code=code)
    _field(reopened, "Anthropic API Key").set_value("returning-anthropic-key").run()
    providers.reply("Roadmap: deploy the ranking project.")
    reopened.button(key="roadmap").click().run()
    prompt = providers.create.call_args.kwargs["messages"][-1]["content"]
    assert "Document ranking project" in prompt
    assert GOALS in prompt
    providers.anthropic.assert_called_with(api_key="returning-anthropic-key")

    _ask(reopened, "roadmap", "How long will your plan take?")
    context = providers.create.call_args.kwargs["messages"][0]["content"]
    assert "Roadmap: deploy the ranking project." in context
    assert ANALYSIS in context
    assert "Document ranking project" in context
    providers.profile.assert_called_once()
    providers.posts.assert_called_once()


def test_followup_limits_context_to_recent_turns_for_the_selected_feature(providers):
    from agent.followup import answer_followup

    user_id, _, code = open_profile_session(ALPHA)
    record_exchange(user_id, "roadmap", "followup", "Unrelated feature answer",
                    question="Unrelated question", recovery_code=code)
    for index in range(6):
        record_exchange(user_id, "profile", "followup", "x" * 5000, question=f"Turn {index}", recovery_code=code)
    _, session, _ = open_profile_session(ALPHA, code)
    answer_followup(session, "profile", "What next?", api_key=ANTHROPIC)

    messages = providers.create.call_args.kwargs["messages"]
    assert [message["content"] for message in messages[1:-1:2]] == [f"Turn {index}" for index in range(2, 6)]
    assert all(len(message["content"]) <= 2003 for message in messages[1:-1])
    assert all("Unrelated" not in message["content"] for message in messages)


def test_refresh_reuses_history_and_keeps_existing_profile_on_failure(providers):
    app = _open(_new_app())
    _analyze(app)
    providers.reply(FOLLOWUP)
    _ask(app, "profile", QUESTION)
    providers.profile.side_effect = RuntimeError("temporary provider failure")
    app.button(key="analyze").click().run()
    assert "temporary provider failure" in app.error[0].value
    assert ANALYSIS in _displayed(app)

    providers.profile.side_effect = None
    providers.profile.return_value = {"fullName": "Alex", "projects": ["New ranking model"]}
    providers.reply("Updated audit")
    app.button(key="analyze").click().run()
    assert "Updated audit" in _displayed(app)
    assert FOLLOWUP in _displayed(app)
    record, = load_memory().values()
    assert record["profile_data"]["projects"] == ["New ranking model"]
    assert any(message["content"] == ANALYSIS for message in record["conversation_history"])
    assert providers.profile.call_count == 3
    assert providers.posts.call_count == 2


@pytest.mark.parametrize("other_name", ["Different Person", "Alex Smith"])
def test_switching_profiles_in_same_browser_is_isolated(providers, other_name):
    app = _open(_new_app())
    code = app.code[0].value
    _analyze(app)
    providers.reply(FOLLOWUP)
    _ask(app, "profile", QUESTION)

    _open(app, BETA, name=other_name)
    assert ANALYSIS not in _displayed(app)
    assert FOLLOWUP not in _displayed(app)
    assert _field(app, "Target Role/Goal").value == ""
    providers.reply("Beta audit")
    _analyze(app)
    _ask(app, "profile", "What are my skills?")
    request = json.dumps(providers.create.call_args.kwargs)
    assert "Rust renderer" in request
    assert "Document ranking project" not in request
    assert FOLLOWUP not in request

    _open(app, ALPHA, code=code)
    assert ANALYSIS in _displayed(app)
    assert "Beta audit" not in _displayed(app)
    assert len(load_memory()) == 2


@pytest.mark.parametrize("bad_code", ["", "incorrect-code"])
def test_public_url_and_name_do_not_unlock_private_results(providers, bad_code):
    app = _open(_new_app())
    _analyze(app)
    stranger = _open(_new_app(), code=bad_code)
    assert "Unable to open saved memory" in stranger.error[0].value
    assert ANALYSIS not in _displayed(stranger)
    assert not stranger.tabs
    providers.profile.assert_called_once()


@pytest.mark.parametrize("original", [None, b"", b"{broken", b"[]", b"\xff"])
def test_missing_empty_or_corrupt_memory_initializes_safely(memory_file, original):
    if original is not None:
        memory_file.write_bytes(original)
    user_id, session, code = open_profile_session(ALPHA)
    assert session["profile_data"] is None
    assert open_profile_session(ALPHA, code)[:2] == (user_id, session)
    backups = list(memory_file.parent.glob("*.bak"))
    if original is None:
        assert not backups
    else:
        backup, = backups
        assert backup.read_bytes() == original


def test_legacy_cli_import_preserves_original_and_restores_profile(memory_file, monkeypatch):
    get_user_session("alex_smith")
    legacy = {
        "linkedin_url": ALPHA + "/?trk=previous", "profile_data": {"fullName": "Alex"},
        "goals": GOALS, "location": LOCATION,
        "conversation_history": [
            {"role": "user", "content": "Analyze my LinkedIn profile"},
            {"role": "assistant", "content": ANALYSIS},
        ],
    }
    update_user_session("alex_smith", legacy)
    original = load_memory()["alex_smith"]
    inputs = iter(["Alex Smith", ALPHA, "yes", "yes"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))
    monkeypatch.setattr("main.getpass", lambda _: "")
    user_id, session, code = get_user_info()
    assert session["profile_data"] == legacy["profile_data"]
    assert session["feature_results"]["profile"] == ANALYSIS
    assert session["conversation_history"] == legacy["conversation_history"]
    assert load_memory()["alex_smith"] == original
    assert open_profile_session(ALPHA, code)[0] == user_id


@pytest.mark.parametrize("legacy_url, scraped_url", [(BETA, BETA), (ALPHA, BETA)])
def test_legacy_migration_rejects_mismatched_identity(memory_file, legacy_url, scraped_url):
    get_user_session("alex_smith")
    update_user_session("alex_smith", {"linkedin_url": legacy_url, "profile_data": {"linkedinUrl": scraped_url}})
    _, session, _ = open_profile_session(ALPHA, legacy_name="Alex Smith")
    assert session["profile_data"] is None
    assert load_memory()["alex_smith"]["profile_data"]["linkedinUrl"] == BETA


def test_new_browser_session_never_imports_legacy_data_by_public_url(memory_file):
    get_user_session("alex_smith")
    update_user_session("alex_smith", {"linkedin_url": ALPHA, "profile_data": {"fullName": "Legacy Private"}})
    app = _open(_new_app())
    assert "Legacy Private" not in _displayed(app)
    assert len(load_memory()) == 2
    assert next(record for key, record in load_memory().items() if key.startswith("linkedin:"))["profile_data"] is None


def test_api_credentials_and_raw_recovery_code_are_redacted(providers, memory_file):
    app = _open(_new_app())
    code = app.code[0].value
    providers.reply(f"Unexpected echo {ANTHROPIC} {APIFY}")
    _analyze(app)
    providers.reply(f"Unexpected echo {code}")
    _ask(app, "profile", f"Question with accidentally pasted credentials {ANTHROPIC} {APIFY} {code}")
    saved = memory_file.read_text(encoding="utf-8")
    for credential in (ANTHROPIC, APIFY, code):
        assert credential not in saved
    assert "[redacted]" in saved
    assert len(next(iter(load_memory().values()))["recovery_digest"]) == 64


def test_all_other_streamlit_feature_actions_still_work(providers):
    app = _open(_new_app())
    _analyze(app)

    for key, result in [("roadmap", "Roadmap result"), ("internships", "Internship result"),
                        ("jobfit", "Job fit result"), ("post", "Post result")]:
        if key == "jobfit":
            app.text_area[0].set_value("Python and vector search experience needed").run()
        if key == "post":
            app.text_area[1].set_value("Built a rankings benchmark").run()
        providers.reply(result)
        app.button(key=key).click().run()
        assert not app.exception
        assert result in _displayed(app)

    providers.reply("Discovery asks about your interests")
    app.button(key="career").click().run()
    _field(app, "Your answer:").set_value("I like building tools.")
    providers.reply("Discovery asks what you enjoy about tools")
    next(button for button in app.button if button.label == "Send").click().run()
    assert not app.exception
    assert "Discovery asks what you enjoy about tools" in _displayed(app)
    last_request = providers.create.call_args.kwargs["messages"]
    assert last_request[0]["content"] == "Discovery asks about your interests"
    assert sum("I like building tools." in msg["content"] for msg in last_request) == 1
    app.button(key="end_career").click().run()
    assert app.button(key="career")
    assert "Discovery asks what you enjoy about tools" not in _displayed(app)
    assert any("Discovery asks what you enjoy about tools" in message["content"]
               for message in next(iter(load_memory().values()))["conversation_history"])
    providers.profile.assert_called_once()


def test_concurrent_writes_keep_both_users_and_complete_exchanges(memory_file):
    users = [(ALPHA, open_profile_session(ALPHA)), (BETA, open_profile_session(BETA))]

    def save(index):
        _, (user_id, _, code) = users[index % 2]
        record_exchange(user_id, "profile", "followup", f"Answer {index}",
                        question=f"Question {index}", recovery_code=code)

    with ThreadPoolExecutor(max_workers=6) as workers:
        list(workers.map(save, range(20)))
    records = load_memory()
    for offset, (_, (user_id, _, _)) in enumerate(users):
        history = records[user_id]["conversation_history"]
        assert {message["content"] for message in history[::2]} == {
            f"Question {index}" for index in range(offset, 20, 2)
        }
        for question, answer in zip(history[::2], history[1::2]):
            assert question["content"].split()[-1] == answer["content"].split()[-1]


@pytest.mark.parametrize("url", [
    "https://evil.example/linkedin.com/in/alex",
    "https://linkedin.com.evil.example/in/alex",
    "https://www.linkedin.com@evil.example/in/alex",
    "https://linkedin.com/in/alex/details/",
    "https://linkedin.com/in/alex%2Fother",
])
def test_url_normalization_rejects_non_profile_urls(url):
    assert normalize_linkedin_url(url) is None


def test_apify_sends_credential_as_header_instead_of_url():
    from tools.apify_scraper import scrape_linkedin_profile

    with patch("tools.apify_scraper.requests.post") as post, patch("tools.apify_scraper.requests.get") as get, \
         patch("tools.apify_scraper.time.sleep"):
        post.return_value.json.return_value = {"data": {"id": "fake-run"}}
        get.return_value.json.return_value = [{"headline": "Engineer"}]
        assert scrape_linkedin_profile(ALPHA, apify_key=APIFY) == {"headline": "Engineer"}
        for call in (post.call_args, get.call_args):
            assert call.kwargs["headers"] == {"Authorization": f"Bearer {APIFY}"}
            assert APIFY not in call.args[0]
