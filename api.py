from fastapi import (
    FastAPI,
    HTTPException,
    Response,
    Cookie,
    Depends,
    BackgroundTasks,
    Request
)

from fastapi.middleware.cors import CORSMiddleware

from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from pydantic import BaseModel, EmailStr, Field
from datetime import date
from typing import Literal

from utils.profile_manager import (
    get_user_profile,
    save_user_profile
)

from utils.session_manager import (
    create_session,
    get_session_user,
    delete_session
)

from agent.conversation_service import (
    start_profile_analysis,
    start_job_fit,
    start_career_roadmap,
    start_internship_search,
    start_linkedin_post,
    begin_career_discovery,
    handle_followup,
    suggest_career_event,
    confirm_career_event
)

from utils.event_manager import (
    get_upcoming_events,
    update_event_status
)

from utils.auth import (
    register_user,
    login_user,
    verify_email,
    reset_password,
    is_email_verified
)

from utils.account_service import (
    request_email_verification,
    request_password_reset
)

from utils.conversation_manager import (
    get_user_conversations,
    get_conversation
)

from utils.message_manager import get_conversation_history


# --------------------------------------------------
# APPLICATION SETUP
# --------------------------------------------------

app = FastAPI(title="Linkedin Career Agent")


# --------------------------------------------------
# CORS CONFIGURATION
# --------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH"],
    allow_headers=["Content-Type"]
)


# --------------------------------------------------
# RATE LIMITING
# --------------------------------------------------

limiter = Limiter(
    key_func=get_remote_address,
    key_style="endpoint"
)

app.state.limiter = limiter

app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler
)


def get_user_rate_limit_key(request: Request):
    return f"user:{request.state.user_id}"


@app.get("/")
def home():
    return {"message": "Career Agent API is running"}


# --------------------------------------------------
# REGISTRATION
# --------------------------------------------------

class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=100)
    username: str = Field(min_length=3, max_length=50)
    email: EmailStr
    password: str = Field(min_length=15, max_length=128)


@app.post("/register", status_code=201)
@limiter.limit("5/hour")
def register(
    request: Request,
    data: RegisterRequest,
    background_tasks: BackgroundTasks
):

    user_id = register_user(
        data.full_name,
        data.username,
        data.email,
        data.password
    )

    if user_id is None:
        raise HTTPException(
            status_code=409,
            detail="Username or email already exists"
        )

    background_tasks.add_task(
        request_email_verification,
        user_id
    )

    return {
        "message": "Registration successful. Please verify your email.",
        "user_id": user_id
    }


# --------------------------------------------------
# LOGIN
# --------------------------------------------------

class LoginRequest(BaseModel):
    username: str
    password: str


@app.post("/login")
@limiter.limit("5/minute")
def login(
    request: Request,
    data: LoginRequest,
    response: Response
):

    user_id = login_user(
        data.username,
        data.password
    )

    if user_id is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid username or password"
        )

    token = create_session(user_id)

    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=86400
    )

    return {
        "message": "Login successful",
        "user_id": user_id
    }


# --------------------------------------------------
# AUTHENTICATION AND AUTHORIZATION
# --------------------------------------------------

def get_current_user(
    request: Request,
    session_token: str | None = Cookie(default=None)
):

    user_id = get_session_user(session_token)

    if user_id is None:
        raise HTTPException(
            status_code=401,
            detail="Not logged in"
        )

    request.state.user_id = user_id

    return user_id


def get_verified_user(
    user_id: int = Depends(get_current_user)
):

    if not is_email_verified(user_id):
        raise HTTPException(
            status_code=403,
            detail="Please verify your email first"
        )

    return user_id


@app.get("/me")
def me(
    user_id: int = Depends(get_current_user)
):

    return {
        "user_id": user_id,
        "email_verified": is_email_verified(user_id)
    }


# --------------------------------------------------
# LOGOUT
# --------------------------------------------------

@app.post("/logout")
def logout(
    response: Response,
    session_token: str | None = Cookie(default=None)
):

    delete_session(session_token)

    response.delete_cookie(key="session_token")

    return {"message": "Logout successful"}


# --------------------------------------------------
# USER PROFILE
# --------------------------------------------------

@app.get("/profile")
def profile(
    user_id: int = Depends(get_verified_user)
):

    profile_data = get_user_profile(user_id)

    return {"profile": profile_data}


class ProfileRequest(BaseModel):
    linkedin_url: str | None = None
    target_role: str | None = None
    target_market: str | None = None
    timezone: str = "UTC"


@app.put("/profile")
def update_profile(
    data: ProfileRequest,
    user_id: int = Depends(get_verified_user)
):

    save_user_profile(
        user_id,
        data.linkedin_url,
        data.target_role,
        data.target_market,
        data.timezone
    )

    return {"message": "Profile saved successfully"}


# --------------------------------------------------
# CONVERSATIONS
# --------------------------------------------------

@app.get("/conversations")
def conversations(
    user_id: int = Depends(get_verified_user)
):

    result = get_user_conversations(user_id)

    return {"conversations": result}


@app.get("/conversations/{conversation_id}")
def conversation_details(
    conversation_id: int,
    user_id: int = Depends(get_verified_user)
):

    conversation = get_conversation(
        user_id,
        conversation_id
    )

    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found"
        )

    messages = get_conversation_history(
        user_id,
        conversation_id
    )

    return {
        "conversation": conversation,
        "messages": messages
    }


# --------------------------------------------------
# 1. LINKEDIN PROFILE ANALYSIS
# --------------------------------------------------

@app.post("/profile/analyze")
@limiter.limit("3/hour", key_func=get_user_rate_limit_key)
def analyze_profile(
    request: Request,
    user_id: int = Depends(get_verified_user)
):

    try:
        conversation_id, response = start_profile_analysis(
            user_id
        )

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Profile analysis input is invalid or incomplete"
        )

    if conversation_id is None:
        raise HTTPException(
            status_code=502,
            detail="Profile analysis failed"
        )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# 2. JOB FIT ANALYSIS
# --------------------------------------------------

class JobFitRequest(BaseModel):
    job_description: str = Field(min_length=1)


@app.post("/job-fit")
@limiter.limit("10/hour", key_func=get_user_rate_limit_key)
def job_fit(
    request: Request,
    data: JobFitRequest,
    user_id: int = Depends(get_verified_user)
):

    try:
        conversation_id, response = start_job_fit(
            user_id,
            data.job_description
        )

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Job fit input is invalid or incomplete"
        )

    if conversation_id is None:
        raise HTTPException(
            status_code=502,
            detail="Job fit analysis failed"
        )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# 3. CAREER ROADMAP GENERATOR
# --------------------------------------------------

@app.post("/career-roadmap")
@limiter.limit("5/hour", key_func=get_user_rate_limit_key)
def career_roadmap(
    request: Request,
    user_id: int = Depends(get_verified_user)
):

    try:
        conversation_id, response = start_career_roadmap(
            user_id
        )

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Career profile is invalid or incomplete"
        )

    if conversation_id is None:
        raise HTTPException(
            status_code=502,
            detail="Career roadmap generation failed"
        )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# 4. INTERNSHIP SEARCH
# --------------------------------------------------

@app.post("/internships/search")
@limiter.limit("5/hour", key_func=get_user_rate_limit_key)
def internships(
    request: Request,
    country: str = "us",
    user_id: int = Depends(get_verified_user)
):

    try:
        conversation_id, response = start_internship_search(
            user_id,
            country
        )

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Internship search input is invalid or incomplete"
        )

    if conversation_id is None:
        raise HTTPException(
            status_code=502,
            detail="Internship search failed"
        )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# 5. LINKEDIN POST GENERATOR
# --------------------------------------------------

class LinkedInPostRequest(BaseModel):
    achievement: str = Field(min_length=1)
    post_type: str = Field(min_length=1)


@app.post("/linkedin/post")
@limiter.limit("10/hour", key_func=get_user_rate_limit_key)
def linkedin_post(
    request: Request,
    data: LinkedInPostRequest,
    user_id: int = Depends(get_verified_user)
):

    try:
        conversation_id, response = start_linkedin_post(
            user_id,
            data.achievement,
            data.post_type
        )

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid or incomplete post information"
        )

    if conversation_id is None:
        raise HTTPException(
            status_code=502,
            detail="Post generation failed"
        )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# 6. CAREER DISCOVERY
# --------------------------------------------------

@app.post("/career-discovery")
@limiter.limit("5/hour", key_func=get_user_rate_limit_key)
def career_discovery(
    request: Request,
    user_id: int = Depends(get_verified_user)
):

    try:
        conversation_id, response = begin_career_discovery(
            user_id
        )

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Unable to start career discovery"
        )

    if conversation_id is None:
        raise HTTPException(
            status_code=502,
            detail="Career discovery failed"
        )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# FOLLOW-UP MESSAGES
# --------------------------------------------------

class FollowUpRequest(BaseModel):
    message: str = Field(min_length=1)


@app.post("/conversations/{conversation_id}/messages")
@limiter.limit("10/minute", key_func=get_user_rate_limit_key)
def followup(
    request: Request,
    conversation_id: int,
    data: FollowUpRequest,
    user_id: int = Depends(get_verified_user)
):

    response = handle_followup(
        user_id,
        conversation_id,
        data.message
    )

    if response is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found or unavailable"
        )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# CAREER EVENTS
# --------------------------------------------------

@app.get("/events")
def events(
    user_id: int = Depends(get_verified_user)
):

    profile = get_user_profile(user_id) or {}

    timezone = profile.get("timezone") or "UTC"

    result = get_upcoming_events(
        user_id,
        timezone
    )

    return {"events": result}


@app.post("/events/suggest")
@limiter.limit("10/minute", key_func=get_user_rate_limit_key)
def suggest_event(
    request: Request,
    data: FollowUpRequest,
    user_id: int = Depends(get_verified_user)
):

    event = suggest_career_event(
        user_id,
        data.message
    )

    return {"event": event}


class CareerEventRequest(BaseModel):
    title: str = Field(min_length=1)

    event_type: Literal[
        "interview",
        "application_deadline",
        "assessment",
        "career_event"
    ]

    event_date: date
    description: str | None = None


@app.post("/events", status_code=201)
def confirm_event(
    data: CareerEventRequest,
    user_id: int = Depends(get_verified_user)
):

    event_id = confirm_career_event(
        user_id,
        data.model_dump(mode="json")
    )

    return {
        "message": "Career event saved successfully",
        "event_id": event_id
    }


class EventStatusRequest(BaseModel):
    status: Literal[
        "upcoming",
        "completed",
        "cancelled"
    ]


@app.patch("/events/{event_id}")
def change_event_status(
    event_id: int,
    data: EventStatusRequest,
    user_id: int = Depends(get_verified_user)
):

    updated = update_event_status(
        user_id,
        event_id,
        data.status
    )

    if not updated:
        raise HTTPException(
            status_code=404,
            detail="Career event not found"
        )

    return {
        "message": "Event status updated successfully"
    }


# --------------------------------------------------
# EMAIL VERIFICATION
# --------------------------------------------------

class VerifyEmailRequest(BaseModel):
    token: str = Field(
        min_length=1,
        max_length=256
    )


@app.post("/verify-email")
@limiter.limit("10/minute")
def verify_user_email(
    request: Request,
    data: VerifyEmailRequest
):

    verified = verify_email(data.token)

    if not verified:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired verification token"
        )

    return {
        "message": "Email verified successfully"
    }


# --------------------------------------------------
# RESEND VERIFICATION EMAIL
# --------------------------------------------------

@app.post("/resend-verification")
@limiter.limit("3/hour")
@limiter.limit("3/hour", key_func=get_user_rate_limit_key)
def resend_verification(
    request: Request,
    background_tasks: BackgroundTasks,
    user_id: int = Depends(get_current_user)
):

    background_tasks.add_task(
        request_email_verification,
        user_id
    )

    return {
        "message": "Verification email requested"
    }


# --------------------------------------------------
# FORGOT PASSWORD
# --------------------------------------------------

class ForgotPasswordRequest(BaseModel):
    email: EmailStr


@app.post("/forgot-password")
@limiter.limit("3/hour")
def forgot_password(
    request: Request,
    data: ForgotPasswordRequest,
    background_tasks: BackgroundTasks
):

    background_tasks.add_task(
        request_password_reset,
        data.email
    )

    return {
        "message": "If an eligible account exists, a password reset link will be sent."
    }


# --------------------------------------------------
# RESET PASSWORD
# --------------------------------------------------

class ResetPasswordRequest(BaseModel):
    token: str = Field(
        min_length=1,
        max_length=256
    )

    new_password: str = Field(
        min_length=15,
        max_length=128
    )


@app.post("/reset-password")
@limiter.limit("5/minute")
def reset_user_password(
    request: Request,
    data: ResetPasswordRequest
):

    success = reset_password(
        data.token,
        data.new_password
    )

    if not success:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired password reset token"
        )

    return {
        "message": "Password reset successful. Please log in again."
    }