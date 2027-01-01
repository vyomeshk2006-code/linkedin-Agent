from fastapi import (
    FastAPI,
    HTTPException,
    Response,
    Cookie,
    Depends,
    BackgroundTasks,
    Request, Query
)

from fastapi.middleware.cors import CORSMiddleware

from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from pydantic import BaseModel, EmailStr, Field, field_validator, AfterValidator, StringConstraints
from typing import Literal, Annotated
import os
import logging
import psycopg
import json
import math
import time
from contextlib import asynccontextmanager
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from limits import parse as parse_limit
from utils.ai_slots import AISlots
from utils.database import close_pool
from utils.settings import load_security_settings
from utils.errors import UpstreamError, ConfigurationError, ConflictError, InputRequiredError
from utils.validation import normalize_linkedin_url, reject_nul, validate_timezone
from agent.event_extractor import CareerEvent

from utils.profile_manager import (
    get_user_profile,
    update_user_profile
)

from utils.session_manager import (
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
    suggest_career_events,
    confirm_career_event
)

from utils.event_manager import (
    get_events,
    update_event_status
)

from utils.auth import (
    register_user,
    authenticate_session,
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

@asynccontextmanager
async def lifespan(app):
    yield
    close_pool()


app = FastAPI(title="Linkedin Career Agent", lifespan=lifespan)
logger = logging.getLogger(__name__)
settings = load_security_settings()
origins = list(settings.origins)
cookie_secure = settings.cookie_secure
cookie_samesite = settings.cookie_samesite
if settings.production and os.getenv("RATE_LIMIT_STORAGE_URI", "memory://").startswith("memory://"):
    logger.warning("Rate limits are kept in memory: use one worker, or shared storage")


@app.exception_handler(UpstreamError)
def upstream_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@app.exception_handler(InputRequiredError)
def input_required(request, exc):
    return JSONResponse(status_code=400, content={"detail": str(exc), "code": exc.code})


@app.exception_handler(RequestValidationError)
def invalid_request(request, exc):
    # Leave out the submitted values: they can contain passwords or text that cannot be encoded.
    errors = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return Response(json.dumps({"detail": errors}), status_code=422, media_type="application/json")


@app.exception_handler(ConflictError)
def conflict_error(request, exc):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(ConfigurationError)
@app.exception_handler(psycopg.Error)
def unavailable(request, exc):
    logger.error("Backend unavailable: %s", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "Service temporarily unavailable"})


@app.middleware("http")
async def reject_untrusted_origin(request, call_next):
    origin = request.headers.get("origin")
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and origin:
        if origin not in origins and origin != str(request.base_url).rstrip("/"):
            return JSONResponse(status_code=403, content={"detail": "Origin not allowed"})
    return await call_next(request)


def deliver_account_email(operation, argument):
    try:
        operation(argument)
    except Exception as exc:
        # Provider exceptions may contain secret tokens or recipient information.
        logger.error("Account email delivery failed: %s", type(exc).__name__)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), AfterValidator(reject_nul)]
Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=50), AfterValidator(reject_nul)]
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000), AfterValidator(reject_nul)]



# --------------------------------------------------
# CORS CONFIGURATION
# --------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH"],
    allow_headers=["Content-Type"],
    expose_headers=["Retry-After"]
)


# --------------------------------------------------
# RATE LIMITING
# --------------------------------------------------

limiter = Limiter(
    key_func=get_remote_address,
    key_style="endpoint",
    storage_uri=os.getenv("RATE_LIMIT_STORAGE_URI", "memory://")
)

app.state.limiter = limiter

# slowapi charges stacked limits from the bottom decorator up and stops at the first
# failure, so the shorter limit goes below the shared daily one.

def too_many_requests(limit, *key, detail="Too many requests. Please try again later."):
    reset_time = limiter.limiter.get_window_stats(limit, *key).reset_time
    return JSONResponse(
        status_code=429,
        content={"detail": detail},
        headers={"Retry-After": str(max(1, math.ceil(reset_time - time.time())))}
    )


@app.exception_handler(RateLimitExceeded)
def rate_limit_exceeded(request, exc):
    limit, key = request.state.view_rate_limit
    return too_many_requests(limit, *key)


def get_user_rate_limit_key(request: Request):
    return f"user:{request.state.user_id}"


@app.get("/")
def home():
    return {"message": "Career Agent API is running"}


# --------------------------------------------------
# REGISTRATION
# --------------------------------------------------

class RegisterRequest(BaseModel):
    full_name: Name
    username: Username
    email: EmailStr
    password: str = Field(min_length=15, max_length=128)


@app.post("/register", status_code=201, responses={409: {"description": "Username already taken. Never reports whether the email is registered."}})
@limiter.limit("5/hour")
def register(
    request: Request,
    data: RegisterRequest,
    background_tasks: BackgroundTasks
):
    """Create an unverified account. The email owner is told by email, and only by email,
    when the address already belongs to a verified account."""

    user_id = register_user(
        data.full_name,
        data.username,
        data.email,
        data.password
    )

    if user_id is None:
        raise HTTPException(
            status_code=409,
            detail="Username is already taken"
        )

    background_tasks.add_task(
        deliver_account_email, request_email_verification,
        user_id
    )

    return {
        "message": "Registration received. Please check your email for the next step.",
        "user_id": user_id
    }


# --------------------------------------------------
# LOGIN
# --------------------------------------------------

class LoginRequest(BaseModel):
    username: Username
    password: str = Field(min_length=1, max_length=128)


# Only failed logins count. The strict limit is per account and address, so one attacker
# cannot lock the owner out; the account-wide limit slows guessing from many addresses.
FAILED_PER_ADDRESS = parse_limit("20/hour")
FAILED_PER_ACCOUNT = parse_limit("200/hour")
# Recovery from an account-wide lockout: completing an emailed password reset lets that
# address sign in once past the account-wide limit. The per-address limits still apply.
RECOVERY_WINDOW = parse_limit("1/15 minutes")


def login_keys(username, request):
    account, address = username.lower(), get_remote_address(request)
    return (
        (FAILED_PER_ADDRESS, "login-address", account, address),
        (FAILED_PER_ACCOUNT, "login-account", account),
        (RECOVERY_WINDOW, "login-recovery", account, address)
    )


@app.post("/login", responses={429: {"description": "Too many attempts. Completing a password reset restores access."}})
@limiter.limit("5/minute")
def login(
    request: Request,
    response: Response,
    data: LoginRequest
):

    per_address, per_account, recovery = login_keys(data.username, request)
    recovering = not limiter.limiter.test(*recovery)

    # The same answer is given whether or not the username exists.
    for failure_limit in (per_address,) if recovering else (per_address, per_account):
        if not limiter.limiter.test(*failure_limit):
            return too_many_requests(
                *failure_limit,
                detail="Too many failed logins. Try again later, or reset your password to regain access."
            )

    session = authenticate_session(
        data.username,
        data.password
    )

    if session is None:
        for failure_limit in (per_address, per_account):
            limiter.limiter.hit(*failure_limit)
        raise HTTPException(
            status_code=401,
            detail="Invalid username or password"
        )

    if recovering:
        limiter.limiter.clear(*recovery)

    user_id, token = session

    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        secure=cookie_secure,
        samesite=cookie_samesite,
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


# Provider calls can take minutes. Limiting them keeps worker threads free for everything else.
AI_SLOTS = AISlots(settings.ai_max_concurrency, per_user=2)

AI_RESPONSES = {
    429: {"description": "Rate limit reached, or this user already has two AI requests running"},
    503: {"description": "All AI slots are in use, or a service is unavailable"}
}


def get_ai_user(
    user_id: int = Depends(get_verified_user)
):

    slots = AI_SLOTS

    limit_reached = slots.acquire(user_id)

    if limit_reached == "user":
        raise HTTPException(
            status_code=429,
            detail="You already have two AI requests running. Please wait for one to finish.",
            headers={"Retry-After": "10"}
        )

    if limit_reached:
        raise HTTPException(
            status_code=503,
            detail="The service is busy. Please try again shortly.",
            headers={"Retry-After": "30"}
        )

    try:
        yield user_id
    finally:
        slots.release(user_id)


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

    response.delete_cookie(key="session_token", httponly=True, secure=cookie_secure, samesite=cookie_samesite)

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
    linkedin_url: str | None = Field(default=None, max_length=2048)
    target_role: Name | None = None
    target_market: Name | None = None
    timezone: str = "UTC"

    @field_validator("linkedin_url")
    @classmethod
    def valid_url(cls, value):
        return normalize_linkedin_url(value) if value is not None else None

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value):
        return validate_timezone(value)


@app.put("/profile")
def update_profile(
    data: ProfileRequest,
    user_id: int = Depends(get_verified_user)
):

    # Fields left out of the request keep their current value.
    update_user_profile(user_id, data.model_dump(exclude_unset=True))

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

@app.post("/profile/analyze", responses=AI_RESPONSES)
@limiter.shared_limit("50/day", scope="ai_daily", key_func=get_user_rate_limit_key)
@limiter.limit("3/hour", key_func=get_user_rate_limit_key)
def analyze_profile(
    request: Request,
    refresh: bool = False,
    user_id: int = Depends(get_ai_user)
):

    conversation_id, response = start_profile_analysis(
        user_id,
        refresh
    )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# 2. JOB FIT ANALYSIS
# --------------------------------------------------

class JobFitRequest(BaseModel):
    job_description: Message


@app.post("/job-fit", responses=AI_RESPONSES)
@limiter.shared_limit("50/day", scope="ai_daily", key_func=get_user_rate_limit_key)
@limiter.limit("10/hour", key_func=get_user_rate_limit_key)
def job_fit(
    request: Request,
    data: JobFitRequest,
    user_id: int = Depends(get_ai_user)
):

    conversation_id, response = start_job_fit(
        user_id,
        data.job_description
    )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# 3. CAREER ROADMAP GENERATOR
# --------------------------------------------------

@app.post("/career-roadmap", responses=AI_RESPONSES)
@limiter.shared_limit("50/day", scope="ai_daily", key_func=get_user_rate_limit_key)
@limiter.limit("5/hour", key_func=get_user_rate_limit_key)
def career_roadmap(
    request: Request,
    user_id: int = Depends(get_ai_user)
):

    conversation_id, response = start_career_roadmap(
        user_id
    )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# 4. INTERNSHIP SEARCH
# --------------------------------------------------

@app.post("/internships/search", responses=AI_RESPONSES)
@limiter.shared_limit("50/day", scope="ai_daily", key_func=get_user_rate_limit_key)
@limiter.limit("5/hour", key_func=get_user_rate_limit_key)
def internships(
    request: Request,
    country: str | None = Query(default=None, pattern=r"^[A-Za-z]{2}$"),
    user_id: int = Depends(get_ai_user)
):

    conversation_id, response, listings, unlisted_links = start_internship_search(
        user_id,
        country
    )

    return {
        "conversation_id": conversation_id,
        "response": response,
        "job_listings": listings,
        "unlisted_links": unlisted_links
    }


# --------------------------------------------------
# 5. LINKEDIN POST GENERATOR
# --------------------------------------------------

class LinkedInPostRequest(BaseModel):
    achievement: Message
    post_type: Name


@app.post("/linkedin/post", responses=AI_RESPONSES)
@limiter.shared_limit("50/day", scope="ai_daily", key_func=get_user_rate_limit_key)
@limiter.limit("10/hour", key_func=get_user_rate_limit_key)
def linkedin_post(
    request: Request,
    data: LinkedInPostRequest,
    user_id: int = Depends(get_ai_user)
):

    conversation_id, response = start_linkedin_post(
        user_id,
        data.achievement,
        data.post_type
    )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# 6. CAREER DISCOVERY
# --------------------------------------------------

@app.post("/career-discovery", responses=AI_RESPONSES)
@limiter.shared_limit("50/day", scope="ai_daily", key_func=get_user_rate_limit_key)
@limiter.limit("5/hour", key_func=get_user_rate_limit_key)
def career_discovery(
    request: Request,
    user_id: int = Depends(get_ai_user)
):

    conversation_id, response = begin_career_discovery(
        user_id
    )

    return {
        "conversation_id": conversation_id,
        "response": response
    }


# --------------------------------------------------
# FOLLOW-UP MESSAGES
# --------------------------------------------------

class FollowUpRequest(BaseModel):
    message: Message


@app.post("/conversations/{conversation_id}/messages", responses=AI_RESPONSES)
@limiter.shared_limit("50/day", scope="ai_daily", key_func=get_user_rate_limit_key)
@limiter.limit("10/minute", key_func=get_user_rate_limit_key)
def followup(
    request: Request,
    conversation_id: int,
    data: FollowUpRequest,
    user_id: int = Depends(get_ai_user)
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
    status: Literal["upcoming", "completed", "cancelled", "all"] = "upcoming",
    include_past: bool = False,
    user_id: int = Depends(get_verified_user)
):

    profile = get_user_profile(user_id) or {}

    timezone = profile.get("timezone") or "UTC"

    result = get_events(
        user_id,
        timezone,
        status=None if status == "all" else status,
        include_past=include_past
    )

    return {"events": result}


@app.post("/events/suggest", responses=AI_RESPONSES)
@limiter.shared_limit("50/day", scope="ai_daily", key_func=get_user_rate_limit_key)
@limiter.limit("10/minute", key_func=get_user_rate_limit_key)
def suggest_event(
    request: Request,
    data: FollowUpRequest,
    user_id: int = Depends(get_ai_user)
):

    suggested = suggest_career_events(
        user_id,
        data.message
    )

    # "event" is the first suggestion, kept for clients that handle only one.
    return {"event": suggested[0] if suggested else None, "events": suggested}


CareerEventRequest = CareerEvent


@app.post("/events", status_code=201)
@limiter.limit("60/hour", key_func=get_user_rate_limit_key)
def confirm_event(
    request: Request,
    data: CareerEventRequest,
    user_id: int = Depends(get_verified_user)
):

    try:
        event_id = confirm_career_event(user_id, data.model_dump(mode="json"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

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
    data: VerifyEmailRequest,
    user_id: int = Depends(get_current_user)
):

    # Signing in proves the reader of the email also created the account.
    verified = verify_email(data.token, expected_user_id=user_id)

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
        deliver_account_email, request_email_verification,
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
        deliver_account_email, request_password_reset,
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

    username = reset_password(
        data.token,
        data.new_password
    )

    if username is None:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired password reset token"
        )

    # The emailed link proves ownership, so let this address back in after a lockout.
    per_address, _, recovery = login_keys(username, request)
    limiter.limiter.clear(*per_address)
    limiter.limiter.clear(*recovery)  # restart the window if one is already open
    limiter.limiter.hit(*recovery)

    return {
        "message": "Password reset successful. Please log in again.",
        "username": username
    }
