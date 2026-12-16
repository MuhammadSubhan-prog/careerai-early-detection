import os
from pathlib import Path
from urllib.parse import urlsplit
from typing import List, Literal

from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory
from flask_limiter import Limiter
from google import genai
from pydantic import BaseModel, Field

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR / "CareerAI_Early_Detection_Frontend"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="")

# Only allow browser API POST requests originating from the deployed CareerAI site.
# Add any approved custom frontend origins in Render as APP_ALLOWED_ORIGINS,
# separated by commas (for example: https://www.example.com).
_default_allowed_origin = "https://careerai-early-detection.onrender.com"
ALLOWED_API_ORIGINS = {
    origin.strip().rstrip("/")
    for origin in os.getenv("APP_ALLOWED_ORIGINS", _default_allowed_origin).split(",")
    if origin.strip()
}


@app.before_request
def validate_api_origin():
    if request.method != "POST" or not request.path.startswith("/api/"):
        return None

    origin = request.headers.get("Origin", "").strip()
    if not origin or origin == "null":
        return jsonify({"error": "This API request origin is not allowed."}), 403

    parsed_origin = None
    normalized_origin = ""
    try:
        parsed_origin = urlsplit(origin)
        if (
            parsed_origin.scheme in ("http", "https")
            and parsed_origin.netloc
            and not parsed_origin.username
            and not parsed_origin.password
            and not parsed_origin.path
            and not parsed_origin.query
            and not parsed_origin.fragment
        ):
            normalized_origin = f"{parsed_origin.scheme}://{parsed_origin.netloc}".rstrip("/")
    except ValueError:
        parsed_origin = None

    if (
        parsed_origin is None
        or parsed_origin.scheme not in ("http", "https")
        or normalized_origin not in ALLOWED_API_ORIGINS
    ):
        return jsonify({"error": "This API request origin is not allowed."}), 403

    return None


# Bound request bodies to reduce accidental or abusive memory consumption.
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # 64 KiB

def _rate_limit_client_ip() -> str:
    """Use Render's Cloudflare-injected client IP, falling back to the socket IP."""
    forwarded_ip = request.headers.get("CF-Connecting-IP", "").strip()
    return forwarded_ip or request.remote_addr or "unknown"


# memory:// is suitable for this single-instance demo, but counters reset on restart.
# Set RATELIMIT_STORAGE_URI to a Redis URL for shared, persistent production limits.
limiter = Limiter(
    key_func=_rate_limit_client_ip,
    app=app,
    storage_uri=os.getenv("RATELIMIT_STORAGE_URI", "memory://"),
    strategy="fixed-window",
    headers_enabled=True,
)
ai_generation_limit = limiter.shared_limit(
    os.getenv("AI_API_RATE_LIMIT", "10 per minute;100 per day"),
    scope="ai-generation",
)


@app.errorhandler(429)
def handle_rate_limit_exceeded(error):
    return jsonify({"error": "Too many AI requests. Please wait before trying again."}), 429


@app.errorhandler(413)
def handle_request_too_large(error):
    return jsonify({"error": "Request body is too large. Please reduce the submitted data."}), 413


@app.errorhandler(500)
def handle_internal_server_error(error):
    """Return JSON for API failures without exposing traceback or server details."""
    if request.path.startswith("/api/"):
        original = getattr(error, "original_exception", None)
        if original is not None:
            app.logger.error(
                "Unhandled API exception",
                exc_info=(type(original), original, original.__traceback__),
            )
        else:
            app.logger.error("Unhandled API error: %s", error)
        return jsonify({"error": "The server could not complete this request. Please try again."}), 500
    return "Internal server error", 500


 
@app.after_request
def add_security_headers(response):
    """Apply baseline browser security headers to every Flask response."""
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "base-uri 'self'; "
        "object-src 'none'; "
        "frame-ancestors 'none'; "
        "form-action 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "upgrade-insecure-requests"
    )
    return response



class SkillInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    rating: int = Field(ge=1, le=5)


class CareerAssessmentRequest(BaseModel):
    education: str = Field(min_length=1, max_length=100)
    field: str = Field(min_length=1, max_length=150)
    career: str = Field(min_length=1, max_length=120)
    experience: str = Field(min_length=1, max_length=100)
    skills: List[SkillInput] = Field(min_length=1, max_length=20)


class WarningItem(BaseModel):
    title: str = Field(description="Short title of the skill gap or early warning.")
    detail: str = Field(
        description="1-2 sentence explanation tailored to the user's profile and target career."
    )
    severity: Literal["high", "medium", "low"] = Field(
        description="Urgency level of the gap for the target role."
    )


class RecommendationItem(BaseModel):
    title: str = Field(description="Short, actionable next step.")
    detail: str = Field(
        description="Concrete recommendation including what to practice or build next."
    )


class CareerAnalysis(BaseModel):
    readiness_score: int = Field(
        ge=0, le=100, description="Overall career readiness score out of 100."
    )
    career_match_percent: int = Field(
        ge=0, le=100, description="Estimated alignment percentage with the target career goal."
    )
    skills_to_improve_count: int = Field(
        ge=0, le=20, description="Number of assessed skills that need improvement for the target role."
    )
    summary: str = Field(
        description="Concise 1-2 sentence personalized assessment of where the candidate stands."
    )
    early_warnings: List[WarningItem] = Field(
        description="Key skill gaps or early career risks to address (0 to 4 items)."
    )
    recommendations: List[RecommendationItem] = Field(
        min_length=2,
        max_length=4,
        description="Prioritized next best actions tailored to the target career.",
    )


class SkillBenchmark(BaseModel):
    skill: str = Field(description="Name of the skill.")
    current_rating: int = Field(ge=1, le=5)
    target_rating: int = Field(ge=1, le=5, description="Expected rating for the target career.")
    status: Literal["Strong", "Developing", "Priority Gap"]
    advice: str = Field(description="Concrete 1-sentence improvement tip.")


class SkillPriorityGap(BaseModel):
    skill: str = Field(description="Skill that needs improvement.")
    current_rating: int = Field(ge=1, le=5)
    target_rating: int = Field(ge=1, le=5)
    priority: Literal["High", "Medium", "Low"]
    reason: str = Field(description="Why this gap matters for the target career.")


class SkillAnalyzerResponse(BaseModel):
    overall_fit: str = Field(description="1-2 sentence summary of skill alignment.")
    career_match_percent: int = Field(ge=0, le=100)
    strengths: List[str] = Field(min_length=1, max_length=5)
    priority_gaps: List[SkillPriorityGap] = Field(max_length=10)
    benchmarks: List[SkillBenchmark]
    roadmap_30_days: List[str] = Field(min_length=3, max_length=5)
    roadmap_60_days: List[str] = Field(min_length=3, max_length=5)


class SkillAnalyzerRequest(BaseModel):
    career: str = Field(min_length=1, max_length=120)
    experience: str = Field(min_length=1, max_length=100)
    skills: List[SkillInput] = Field(min_length=1, max_length=20)


class RoadmapPhase(BaseModel):
    phase: str = Field(description="Phase title, e.g. Phase 1: Core Foundations.")
    duration: str = Field(description="Estimated timeframe, e.g. Weeks 1-4.")
    focus: str = Field(description="Main objective for this phase.")
    milestones: List[str] = Field(min_length=2, max_length=4)


class CareerPathResponse(BaseModel):
    target_role: str
    next_roles: List[str] = Field(description="2-3 realistic entry or progression job titles.")
    market_note: str = Field(description="Concise 1-2 sentence outlook and positioning advice.")
    phases: List[RoadmapPhase] = Field(min_length=3, max_length=3)


class CareerPathRequest(BaseModel):
    education: str = Field(min_length=1, max_length=100)
    field: str = Field(min_length=1, max_length=150)
    career: str = Field(min_length=1, max_length=120)
    experience: str = Field(min_length=1, max_length=100)


class LearningModule(BaseModel):
    title: str = Field(description="Module or course topic title.")
    skill_focus: str = Field(description="Skill this module strengthens.")
    estimated_hours: int = Field(ge=1, le=100)
    level: Literal["Beginner", "Intermediate", "Advanced"]
    project_idea: str = Field(description="Short hands-on mini-project to practice.")
    study_topics: List[str] = Field(min_length=2, max_length=4)


class LearningHubResponse(BaseModel):
    plan_summary: str = Field(description="1-2 sentence overview of the personalized study plan.")
    modules: List[LearningModule] = Field(min_length=3, max_length=5)


class LearningHubRequest(BaseModel):
    career: str = Field(min_length=1, max_length=120)
    focus_area: str = Field(default="All skill gaps", max_length=120)
    skills: List[SkillInput] = Field(min_length=1, max_length=20)


def _get_gemini_client() -> genai.Client | None:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        return None
    return genai.Client(api_key=api_key, http_options={"timeout": 60000})


def _run_gemini_json(prompt: str, schema_cls: type[BaseModel]):
    try:
        # Include client initialization in the guarded block so setup failures
        # are logged and converted to a safe API response rather than HTML 500.
        client = _get_gemini_client()
        if client is None:
            return None, (
                jsonify(
                    {
                        "error": (
                            "AI service is not configured. Please contact the administrator."
                        )
                    }
                ),
                503,
            )

        interaction = client.interactions.create(
            model=GEMINI_MODEL,
            input=prompt,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": schema_cls.model_json_schema(),
            },
        )
        parsed = schema_cls.model_validate_json(interaction.output_text)
        return parsed, None
    except Exception as exc:
        app.logger.exception("Gemini API request failed")
        return None, (jsonify({"error": "AI analysis is temporarily unavailable. Please try again later."}), 502)


def _build_prompt(payload: CareerAssessmentRequest) -> str:
    skills_lines = "\n".join(f"- {s.name}: {s.rating}/5" for s in payload.skills)
    return (
        "You are an expert career advisor and technical skills evaluator.\n"
        "Analyze the candidate's profile and self-rated skills against real-world expectations "
        "for their target career goal. Be constructive, specific, and realistic.\n\n"
        f"Education level: {payload.education}\n"
        f"Field of study: {payload.field}\n"
        f"Target career goal: {payload.career}\n"
        f"Experience level: {payload.experience}\n\n"
        "Self-rated skills (1 = Beginner, 5 = Advanced):\n"
        f"{skills_lines}\n\n"
        "Evaluate how well these ratings and background align with the target career goal. "
        "Identify early warning skill gaps (especially skills critical for the target role even if rated 3/5, "
        "or any low ratings <= 2/5) and provide concrete, prioritized next best actions."
    )


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/health")
def health():
    configured = _get_gemini_client() is not None
    return jsonify(
        {
            "status": "ok",
            "ai_configured": configured,
        }
    )


@app.post("/api/analyze")
@ai_generation_limit
def analyze():
    raw_json = request.get_json(silent=True)
    if not isinstance(raw_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    try:
        payload = CareerAssessmentRequest.model_validate(raw_json)
    except Exception as exc:
        return jsonify({"error": "Invalid assessment input. Check the required fields and value limits."}), 400

    analysis, err_resp = _run_gemini_json(_build_prompt(payload), CareerAnalysis)
    if err_resp is not None:
        return err_resp

    return jsonify(
        {
            "model": GEMINI_MODEL,
            "skills_assessed": len(payload.skills),
            "analysis": analysis.model_dump(),
        }
    )


@app.post("/api/skill-analyzer")
@ai_generation_limit
def skill_analyzer():
    raw_json = request.get_json(silent=True)
    if not isinstance(raw_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    try:
        payload = SkillAnalyzerRequest.model_validate(raw_json)
    except Exception as exc:
        return jsonify({"error": "Invalid Skill Analyzer input. Check the required fields and value limits."}), 400

    skills_lines = "\n".join(f"- {s.name}: {s.rating}/5" for s in payload.skills)
    prompt = (
        "You are a senior career skills assessor and practical learning coach.\\n"
        f"Target career: {payload.career}\\n"
        f"Experience level: {payload.experience}\\n"
        f"Current self-rated skills (1-5):\\n{skills_lines}\\n\\n"
        "Assess every supplied skill against realistic expectations for this exact role and experience level. "
        "Treat ratings as self-reported estimates, not verified tests. For each benchmark, choose a realistic "
        "target rating and classify it Strong when current rating meets or exceeds target, Developing when one "
        "point below target, or Priority Gap when two or more points below target. Give specific improvement advice. "
        "Estimate career_match_percent from 0 to 100 using the profile and supplied skills. Identify 1 to 5 "
        "strengths supported by the submitted ratings. Rank important skill gaps first and label each High, "
        "Medium, or Low priority with a concise reason. Create a practical 30-day plan and a further 60-day "
        "growth plan, each with 3 to 5 specific milestones. Do not invent credentials, test results, salary figures, "
        "or job-market statistics. Return every requested response field."
    )
    result, err_resp = _run_gemini_json(prompt, SkillAnalyzerResponse)
    if err_resp is not None:
        return err_resp

    # Calculate readiness from AI-benchmarked ratings; it is an estimate, not a validated test.
    target_points = sum(item.target_rating for item in result.benchmarks)
    achieved_points = sum(
        min(item.current_rating, item.target_rating) for item in result.benchmarks
    )
    readiness_score = (
        round((achieved_points / target_points) * 100) if target_points else 0
    )
    result_data = result.model_dump()
    result_data["job_readiness_score"] = readiness_score
    return jsonify({"model": GEMINI_MODEL, "result": result_data})


@app.post("/api/career-path")
@ai_generation_limit
def career_path():
    raw_json = request.get_json(silent=True)
    if not isinstance(raw_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    try:
        payload = CareerPathRequest.model_validate(raw_json)
    except Exception as exc:
        return jsonify({"error": "Invalid Career Path input. Check the required fields and value limits."}), 400

    prompt = (
        "You are a career strategist.\n"
        f"Education: {payload.education}\n"
        f"Field of study: {payload.field}\n"
        f"Target career: {payload.career}\n"
        f"Experience level: {payload.experience}\n\n"
        "Create a realistic 3-phase career roadmap with concrete milestones, timelines, and entry/progression role titles."
    )
    result, err_resp = _run_gemini_json(prompt, CareerPathResponse)
    if err_resp is not None:
        return err_resp
    return jsonify({"model": GEMINI_MODEL, "result": result.model_dump()})


@app.post("/api/learning-hub")
@ai_generation_limit
def learning_hub():
    raw_json = request.get_json(silent=True)
    if not isinstance(raw_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400
    try:
        payload = LearningHubRequest.model_validate(raw_json)
    except Exception as exc:
        return jsonify({"error": "Invalid Learning Hub input. Check the required fields and value limits."}), 400

    skills_lines = "\n".join(f"- {s.name}: {s.rating}/5" for s in payload.skills)
    prompt = (
        "You are a curriculum designer.\n"
        f"Target career: {payload.career}\n"
        f"Requested focus area: {payload.focus_area}\n"
        f"Current skills (1-5):\n{skills_lines}\n\n"
        "Generate 3 to 4 focused, hands-on learning modules with realistic study hours, topics, and mini-project ideas."
    )
    result, err_resp = _run_gemini_json(prompt, LearningHubResponse)
    if err_resp is not None:
        return err_resp
    return jsonify({"model": GEMINI_MODEL, "result": result.model_dump()})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
