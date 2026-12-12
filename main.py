from getpass import getpass
from dotenv import load_dotenv
from utils.memory_manager import (
    has_legacy_session,
    open_profile_session,
    record_exchange,
    update_user_session,
    get_conversation_history
)
from utils.helpers import (
    print_section,
    print_agent_response,
    print_user_message,
    normalize_linkedin_url
)
from agent.profile_analyzer import analyze_profile
from agent.roadmap_generator import generate_roadmap
from agent.content_assistant import draft_linkedin_post
from agent.career_advisor import start_career_discovery, process_career_answer
from agent.internship_advisor import find_internships
from agent.job_fit_scorer import score_job_fit

load_dotenv()

def get_user_info():
    print_section("Welcome to LinkedIn Career Agent")
    print("Your AI-powered career coach\n")

    name = input("Enter your name: ").strip()
    linkedin_url = None
    while not linkedin_url:
        linkedin_url = normalize_linkedin_url(input("Enter your LinkedIn profile URL: "))
        if not linkedin_url:
            print("Enter a valid LinkedIn profile URL (linkedin.com/in/...).")

    recovery_code = getpass("Memory recovery code (leave blank the first time): ").strip()
    legacy_name = None
    if not recovery_code and has_legacy_session(name, linkedin_url):
        print("An older name-based record matches this URL. Review the local JSON before importing it.")
        if input("Have you verified that the old record belongs to you? (yes/no): ").strip().lower() == "yes":
            legacy_name = name

    user_id, session, new_code = open_profile_session(linkedin_url, recovery_code, legacy_name=legacy_name)
    if session is None:
        print("Unable to open saved memory. Check your profile URL and recovery code.")
        return None

    if new_code:
        print(f"Save this recovery code somewhere private: {new_code}")
        recovery_code = new_code

    goals = session.get("goals")
    location = session.get("location")
    if goals and location:
        print(f"Welcome back {name}! Your saved goal is {goals} in {location}.")
        if input("Keep these settings? (yes/no): ").strip().lower() == "yes":
            return user_id, session, recovery_code

    goals = input("What is your target role/goal? (e.g. AI engineering internship by 2027): ").strip()
    location = input("What is your target job market? (e.g. United States, Tampa FL): ").strip()
    update_user_session(
        user_id, {"goals": goals, "location": location, "name": name}, recovery_code=recovery_code,
    )
    _, session, _ = open_profile_session(linkedin_url, recovery_code)
    return user_id, session, recovery_code


def show_menu():
    print_section("What would you like to do?")
    print("1. Analyze my LinkedIn profile")
    print("2. Generate my career roadmap")
    print("3. Find internship opportunities")
    print("4. Score job fit")
    print("5. Draft a LinkedIn post")
    print("6. Career discovery (I don't know what I want)")
    print("7. Exit")
    return input("\nChoose an option (1-7): ").strip()


def run_agent():
    user_info = get_user_info()
    if user_info is None:
        return
    user_id, session, recovery_code = user_info

    def save(feature, kind, answer, *, question=None, updates=None):
        record_exchange(
            user_id, feature, kind, answer, question=question, updates=updates,
            recovery_code=recovery_code,
        )

    goals = session.get("goals")
    location = session.get("location", "United States")
    linkedin_url = session.get("linkedin_url")
    profile_data = session.get("profile_data")

    while True:
        choice = show_menu()
        conversation_history = get_conversation_history(user_id, recovery_code=recovery_code)

        if choice == "1":
            scraped, response = analyze_profile(linkedin_url, goals, location)
            if scraped:
                profile_data = scraped
                save("profile", "result", response, question="Analyze my LinkedIn profile",
                     updates={"profile_data": profile_data})
            print_agent_response(response)

        elif choice == "2":
            if not profile_data:
                print("\nPlease analyze your profile first (option 1)")
                continue
            response = generate_roadmap(profile_data, goals, location, conversation_history)
            save("roadmap", "result", response, question="Generate my career roadmap")
            print_agent_response(response)

        elif choice == "3":
            if not profile_data:
                print("\nPlease analyze your profile first (option 1)")
                continue
            response = find_internships(profile_data, goals, location, conversation_history)
            save("internship", "result", response, question="Find internship opportunities")
            print_agent_response(response)

        elif choice == "4":
            print("\nPaste the job description (empty line to finish):")
            lines = []
            while True:
                line = input()
                if not line:
                    break
                lines.append(line)
            job_description = "\n".join(lines)

            if not profile_data:
                print("\nPlease analyze your profile first (option 1)")
                continue
            response = score_job_fit(profile_data, job_description, goals, location, conversation_history)
            save("jobfit", "result", response, question=f"Score job fit for: {job_description[:100]}")
            print_agent_response(response)

        elif choice == "5":
            achievement = input("\nWhat did you achieve? (e.g. completed Google AI certification): ").strip()
            print("Post type: certification / project / milestone / learning")
            post_type = input("Enter post type: ").strip()
            profile_for_post = {"fullName": session.get("name", "Unknown"), **(profile_data or {}), "goals": goals}
            response = draft_linkedin_post(profile_for_post, achievement, post_type, conversation_history)
            save("post", "result", response, question=f"Draft LinkedIn post about: {achievement}")
            print_agent_response(response)

        elif choice == "6":
            print_section("Career Discovery Mode")
            response = start_career_discovery(conversation_history)
            print_agent_response(response)
            save("discovery", "start", response)

            while True:
                user_input = input("You: ").strip()
                if user_input.lower() in ["exit", "quit", "back"]:
                    break
                print_user_message(user_input)
                conversation_history = get_conversation_history(user_id, recovery_code=recovery_code)
                response = process_career_answer(user_input, conversation_history)
                print_agent_response(response)
                save("discovery", "answer", response, question=user_input)

        elif choice == "7":
            print("\nGoodbye! Keep building your profile.")
            break

        else:
            print("\nInvalid option. Please choose 1-7.")


if __name__ == "__main__":
    run_agent()