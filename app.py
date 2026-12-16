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
    next_roles: List[str] = Field(min_length=2, max_length=3, description="2-3 realistic role titles based on stated experience.")
    positioning_note: str = Field(description="Concise candidate-specific positioning advice, not a live market forecast.")
    phases: List[RoadmapPhase] = Field(min_length=3, max_length=3)


class CareerPathRequest(BaseModel):
    education: str = Field(min_length=1, max_length=100)
    field: str = Field(min_length=1, max_length=150)
    career: str = Field(min_length=1, max_length=120)
    experience: str = Field(min_length=1, max_length=100)
    skills: List[SkillInput] = Field(default_factory=list, max_length=20)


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


ROLE_GUIDANCE = {
    "software developer": (
        "software development: programming-language fluency, problem decomposition, data structures "
        "and algorithms, debugging, version control, testing, APIs, databases, and maintainable code."
    ),
    "data analyst": (
        "data analysis: spreadsheet and SQL work, data cleaning, descriptive statistics, exploratory "
        "analysis, visualization, dashboard interpretation, and explaining findings to stakeholders."
    ),
    "ui/ux designer": (
        "UI/UX design: user research, information architecture, user flows, wireframing, interaction "
        "design, prototyping, visual hierarchy, accessibility, usability testing, and design handoff."
    ),
    "digital marketer": (
        "digital marketing: audience research, positioning, content planning, SEO, campaign execution, "
        "conversion-focused copy, channel analytics, and measurement of campaign outcomes."
    ),
    "cybersecurity analyst": (
        "cybersecurity analysis: networking and operating-system fundamentals, identity and access "
        "controls, security monitoring, log analysis, vulnerability handling, incident triage, and safe scripting."
    ),
    "business analyst": (
        "business analysis: stakeholder discovery, requirements elicitation, process mapping, user stories, "
        "acceptance criteria, documentation, data literacy, and communicating trade-offs."
    ),
}


def _role_guidance(career: str) -> str:
    normalized = " ".join(career.casefold().split())
    return ROLE_GUIDANCE.get(
        normalized,
        f"Assess the specific target role '{career}' using only the profile and skills provided. "
        "Do not assume unlisted skills, credentials, or experience."
    )



ROLE_SKILL_GROUPS = {
    "software developer": {
        "core": {"programming", "problem_solving"},
        "supporting": {"data_analysis", "teamwork", "communication", "digital_literacy"},
        "optional": {"design_tool"},
    },
    "data analyst": {
        "core": {"data_analysis", "programming", "problem_solving"},
        "supporting": {"communication", "teamwork", "digital_literacy"},
        "optional": {"design_tool"},
    },
    "ui/ux designer": {
        "core": {"design_tool", "communication", "problem_solving"},
        "supporting": {"teamwork", "digital_literacy", "data_analysis"},
        "optional": {"programming"},
    },
    "digital marketer": {
        "core": {"communication", "data_analysis", "digital_literacy"},
        "supporting": {"problem_solving", "teamwork"},
        "optional": {"design_tool", "programming"},
    },
    "cybersecurity analyst": {
        "core": {"problem_solving", "digital_literacy", "programming"},
        "supporting": {"data_analysis", "communication", "teamwork"},
        "optional": {"design_tool"},
    },
    "business analyst": {
        "core": {"communication", "problem_solving", "data_analysis"},
        "supporting": {"teamwork", "digital_literacy"},
        "optional": {"programming", "design_tool"},
    },
}


def _skill_family(skill_name: str) -> str | None:
    name = " ".join(skill_name.casefold().replace("/", " ").split())
    if "communication" in name or "copywriting" in name or "content writing" in name:
        return "communication"
    if "problem" in name or "troubleshooting" in name:
        return "problem_solving"
    if "python" in name or "programming" in name or "coding" in name or "software development" in name:
        return "programming"
    if "data" in name and ("analysis" in name or "analytics" in name):
        return "data_analysis"
    if "team" in name or "collaboration" in name:
        return "teamwork"
    if "digital literacy" in name or "digital skills" in name:
        return "digital_literacy"
    if "figma" in name or "canva" in name or "visual design" in name or "ui design" in name:
        return "design_tool"
    return None


ROLE_SKILL_CONTEXT = {
    "digital marketer": {
        "communication": "writing audience-specific campaign messages, benefits, and calls to action",
        "data_analysis": "reading campaign metrics such as click-through and conversion rates",
        "digital_literacy": "working confidently with digital publishing, analytics, and campaign tools",
        "problem_solving": "diagnosing where a campaign funnel is underperforming and selecting a test",
        "teamwork": "coordinating campaign briefs, approvals, and feedback with others",
    },
    "software developer": {
        "programming": "writing, testing, and maintaining code for the target application",
        "problem_solving": "breaking down bugs and tracing their causes systematically",
        "data_analysis": "working with data structures, queries, and application data",
        "teamwork": "using code reviews and shared version-control workflows",
        "communication": "explaining technical decisions and documenting implementation",
        "digital_literacy": "using development environments and collaboration tools effectively",
    },
    "data analyst": {
        "data_analysis": "cleaning data, querying it, interpreting measures, and communicating findings",
        "programming": "using Python or similar tools to prepare and analyse datasets",
        "problem_solving": "checking data quality and investigating unexpected results",
        "communication": "explaining analytical findings in clear, decision-ready language",
        "teamwork": "clarifying stakeholder questions and validating analysis requirements",
        "digital_literacy": "working with spreadsheets, databases, and analysis tools",
    },
    "ui/ux designer": {
        "design_tool": "creating user flows, wireframes, and interactive prototypes",
        "communication": "explaining design decisions and gathering usable feedback",
        "problem_solving": "identifying user friction and testing alternative interaction patterns",
        "teamwork": "handing off design specifications and collaborating with developers",
        "digital_literacy": "using digital collaboration and prototyping workflows",
        "data_analysis": "interpreting usability findings and basic product behaviour data",
    },
    "cybersecurity analyst": {
        "problem_solving": "triaging alerts and following evidence when investigating incidents",
        "digital_literacy": "understanding system, network, identity, and security-tool workflows",
        "programming": "using scripts to parse logs or automate repeatable checks",
        "data_analysis": "reviewing event patterns and distinguishing anomalies from routine activity",
        "communication": "writing clear incident notes and escalation summaries",
        "teamwork": "following incident handoff and response procedures",
    },
    "business analyst": {
        "communication": "eliciting requirements and confirming stakeholder understanding",
        "problem_solving": "mapping a process issue and comparing possible improvements",
        "data_analysis": "checking process measures and interpreting business data",
        "teamwork": "validating requirements with users and delivery teams",
        "digital_literacy": "using documentation, modelling, and collaboration tools",
    },
}


ROLE_ACTIONS = {
    "digital marketer": {
        "communication": (
            "Draft and evaluate three campaign-copy variants",
            "Choose one clearly labelled mock product and audience segment. Write three headline, benefit, and call-to-action combinations. Check each against audience fit, clarity, one supported benefit, and one unambiguous action; keep the strongest version and explain why."
        ),
        "data_analysis": (
            "Diagnose a mock campaign using channel metrics",
            "Create or use a small practice table with impressions, clicks, spend, and conversions. Calculate click-through rate, cost per click, and conversion rate; identify the weakest funnel stage and write one change to test with the metric that would show improvement."
        ),
        "problem_solving": (
            "Troubleshoot a digital campaign funnel",
            "Work through two mock cases: high impressions with few clicks, and many clicks with few conversions. For each, identify the likely bottleneck, propose one test, and state the metric and comparison you would use to decide whether the test worked."
        ),
        "teamwork": (
            "Prepare a campaign handoff brief",
            "Write a one-page brief for a mock campaign with its audience, objective, key message, asset list, owner, and review steps. Check that each deliverable has an owner and that the copy, visual, and measurement requirements agree."
        ),
        "digital_literacy": (
            "Build a basic campaign tracking sheet",
            "Create a spreadsheet with campaign name, channel, audience, impressions, clicks, spend, and conversions. Add formulas for click-through rate and cost per click, then verify the formulas on one manually calculated row."
        ),
    },
    "software developer": {
        "programming": (
            "Build and test one small role-relevant feature",
            "Implement a small function or API endpoint with input validation and clear error handling. Add tests for a normal case, an invalid input, and an edge case; confirm all tests pass and document how to run them."
        ),
        "problem_solving": (
            "Debug a reproducible software defect",
            "Choose a small failing test or documented bug, reproduce it, write down the observed and expected behaviour, fix the root cause, and add a regression test that fails before the fix and passes after it."
        ),
        "data_analysis": (
            "Inspect and query a small application dataset",
            "Load a sample dataset, write a query or script that answers one specific question, and record the result. Verify the output with a second query or a manually checked sample."
        ),
        "teamwork": (
            "Complete a review-ready code change",
            "Create a small branch, make one focused change, and write a pull-request description with purpose, implementation, and test evidence. Ask for or simulate a review checklist and resolve each item."
        ),
        "communication": (
            "Write a concise technical implementation note",
            "Document one feature's purpose, inputs, outputs, and failure cases in a short README section. Check that another developer could run and test it without asking you for missing steps."
        ),
        "digital_literacy": (
            "Set up a repeatable development workflow",
            "Create a repository with a clear README, dependency instructions, and version-control history. Verify that the project can be installed and run from a clean environment by following only the README."
        ),
    },
    "data analyst": {
        "data_analysis": (
            "Complete a small end-to-end data analysis",
            "Use a public or clearly labelled practice CSV. Clean missing or inconsistent values, calculate three relevant measures, create one chart, and write three evidence-based findings. Check that every finding can be traced to a query or calculation."
        ),
        "programming": (
            "Write a reproducible data-cleaning script",
            "Use Python to load a practice CSV, standardise column names, handle missing values, and export a clean file. Run it twice and verify the output row count and key summary values."
        ),
        "problem_solving": (
            "Investigate an unexpected data result",
            "Select one unusual value or trend in a practice dataset. Trace it back to source rows, test at least two possible explanations, and record the evidence supporting the explanation you retain."
        ),
        "communication": (
            "Turn an analysis into a decision brief",
            "Write a one-page summary with the business question, method, three findings, one limitation, and one recommended next step. Check that every conclusion is supported by a displayed measure."
        ),
        "teamwork": (
            "Translate a stakeholder question into an analysis plan",
            "Draft a short brief that defines the question, required fields, metric definitions, and output format. Check the brief against a sample stakeholder request and list any unresolved assumptions."
        ),
        "digital_literacy": (
            "Build a traceable spreadsheet analysis",
            "Create a spreadsheet with clearly named source data, calculations, and a summary view. Verify two calculated cells manually and label the data source and refresh date."
        ),
    },
    "ui/ux designer": {
        "design_tool": (
            "Create and test a focused Figma prototype",
            "Design a two-screen flow for one user task, link the screens into a clickable prototype, and run a short task test with a reviewer. Record where the reviewer hesitates and revise one observed issue."
        ),
        "communication": (
            "Validate a design decision with user feedback",
            "Write three neutral usability questions for one prototype task, collect feedback from a reviewer, and summarize the observed issue and design change without leading the participant."
        ),
        "problem_solving": (
            "Redesign one point of user friction",
            "Map the current steps for one user task, identify one unnecessary or confusing step, and create an alternative flow. Compare both flows against task completion and clarity."
        ),
        "teamwork": (
            "Prepare a developer-ready design handoff",
            "Annotate one screen with spacing, states, component behaviour, and responsive notes. Check that a developer can identify default, hover, focus, error, and loading states."
        ),
        "digital_literacy": (
            "Create a reusable component and style guide",
            "Build a small set of typography, colour, and button components in a design file. Check naming consistency and reuse the components across two screens."
        ),
        "data_analysis": (
            "Summarize a usability test",
            "Record task success, completion issues, and observed hesitation for a small usability test. Summarize the top two patterns and link each proposed change to an observed finding."
        ),
    },
    "cybersecurity analyst": {
        "problem_solving": (
            "Triage a simulated security alert",
            "Use a safe, fictional alert scenario. Record the alert, affected asset, timeline, evidence, severity rationale, and next containment step. Check that every conclusion is tied to a stated log or indicator."
        ),
        "digital_literacy": (
            "Trace a basic authentication event",
            "Use a sample authentication log to identify timestamps, account, source, and outcome. Produce a short table of failed and successful events and explain one pattern without asserting an attack from a single event."
        ),
        "programming": (
            "Write a small log-parsing script",
            "Use a synthetic log file and write a script that extracts timestamps, event types, and source addresses. Test it against malformed and empty lines and verify the parsed record count."
        ),
        "data_analysis": (
            "Summarize patterns in a sample security log",
            "Group synthetic events by type and time window, identify the largest change, and write a concise finding with the supporting counts. State what additional evidence would be needed before escalation."
        ),
        "communication": (
            "Write an evidence-based incident note",
            "Prepare a short incident note with observed facts, unknowns, actions taken, and recommended next checks. Separate confirmed observations from hypotheses."
        ),
        "teamwork": (
            "Run a tabletop incident handoff",
            "Use a fictional incident and prepare a handoff with timeline, affected systems, current evidence, owner, and next action. Check that another responder could continue without repeating discovery."
        ),
    },
    "business analyst": {
        "communication": (
            "Elicit and document a set of requirements",
            "Use a mock stakeholder brief to write five clarification questions, three user stories, and measurable acceptance criteria. Check that each criterion is testable and maps to a stated business need."
        ),
        "problem_solving": (
            "Map and improve one business process",
            "Draw the current steps for a simple process, mark one bottleneck, and propose a revised flow. Compare the two using a stated measure such as handoff count or processing time."
        ),
        "data_analysis": (
            "Create a small KPI analysis",
            "Use a sample business dataset to calculate three defined KPIs and identify one trend. Show the formula, source fields, and one limitation for each KPI."
        ),
        "teamwork": (
            "Validate a requirements pack with stakeholders",
            "Prepare a requirements summary and review checklist for a mock project. Record each comment as accepted, rejected with a reason, or requiring clarification."
        ),
        "digital_literacy": (
            "Create a clear process and requirements workspace",
            "Organise a small requirements pack with process map, glossary, user stories, and decision log. Check that each item has a version, owner, and link to the business objective."
        ),
    },
}


def _personalize_early_analysis(payload: CareerAssessmentRequest, analysis: CareerAnalysis) -> CareerAnalysis:
    role = " ".join(payload.career.casefold().split())
    groups = ROLE_SKILL_GROUPS.get(role)
    actions = ROLE_ACTIONS.get(role, {})
    contexts = ROLE_SKILL_CONTEXT.get(role, {})
    submitted = []
    for skill in payload.skills:
        family = _skill_family(skill.name)
        category = None
        if groups and family:
            for group_name in ("core", "supporting", "optional"):
                if family in groups[group_name]:
                    category = group_name
                    break
        submitted.append({
            "name": skill.name,
            "rating": skill.rating,
            "family": family,
            "category": category,
        })

    relevant = [item for item in submitted if item["category"] in ("core", "supporting")]
    relevant_sorted = sorted(
        relevant,
        key=lambda item: (
            0 if item["category"] == "core" else 1,
            item["rating"],
            item["name"].casefold(),
        ),
    )

    warnings = []
    for item in relevant_sorted:
        if item["rating"] > 2 or len(warnings) >= 4:
            continue
        family = item["family"]
        role_context = contexts.get(family, "completing tasks in this target role")
        detail = (
            f"You self-rated {item['name']} at {item['rating']}/5. For a {payload.career}, "
            f"this skill supports {role_context}. Treat this as a development signal to check with a practical task, "
            "not proof that you cannot perform the work."
        )
        warnings.append(
            WarningItem(
                title=f"{item['name']} development priority",
                detail=detail,
                severity="high" if item["category"] == "core" else "medium",
            )
        )
    analysis.early_warnings = warnings

    recommendation_candidates = [
        item for item in relevant_sorted
        if item["rating"] <= 3 and item["family"] in actions
    ]
    recommendations = []
    seen_families = set()
    for item in recommendation_candidates:
        family = item["family"]
        if family in seen_families:
            continue
        title, detail = actions[family]
        recommendations.append(RecommendationItem(title=title, detail=detail))
        seen_families.add(family)
        if len(recommendations) >= 4:
            break

    if len(recommendations) < 2:
        submitted_names = [item["name"].casefold() for item in submitted]
        for suggestion in analysis.recommendations:
            text = f"{suggestion.title} {suggestion.detail}".casefold()
            if any(name and name in text for name in submitted_names):
                if len(recommendations) >= 4:
                    break
                recommendations.append(suggestion)

    analysis.recommendations = recommendations[:4]

    # Use the same role-priority ordering for the summary as for warnings:
    # core skills first, then supporting skills; optional tools stay excluded.
    low_priority = [item for item in relevant_sorted if item["rating"] <= 2]
    strongest = [item for item in relevant_sorted if item["rating"] >= 4]
    if low_priority:
        primary = low_priority[0]
        summary = (
            f"For your {payload.career} goal, {primary['name']} is the clearest development priority "
            f"from your self-ratings ({primary['rating']}/5)."
        )
    else:
        summary = f"Your submitted ratings show no role-relevant skill at 2/5 or below for your {payload.career} goal."
    if strongest:
        best = max(strongest, key=lambda item: item["rating"])
        summary += f" {best['name']} is a relative strength at {best['rating']}/5."
    summary += " These are self-reported ratings, not verified practical test results."
    analysis.summary = summary
    analysis.skills_to_improve_count = len(low_priority)
    return analysis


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
    role_lens = _role_guidance(payload.career)
    return (
        "You are assessing one candidate, not writing a general career article. "
        "Use the exact profile and self-ratings below as the only candidate evidence.\n"
        f"Education: {payload.education}\n"
        f"Field of study: {payload.field}\n"
        f"Target role: {payload.career}\n"
        f"Experience: {payload.experience}\n"
        f"Role-specific assessment lens: {role_lens}\n"
        f"Skills actually rated by this candidate (1=Beginner, 5=Advanced):\n{skills_lines}\n\n"
        "Assessment rules: assess only the skills listed above; an unlisted skill is unknown, not a proven weakness. "
        "Interpret ratings as self-reported, not as verified test results. Calibrate expectations to the stated "
        "experience level. Do not invent work history, projects, certifications, personality traits, or achievements. "
        "Do not claim live hiring demand, salary, or employer requirements.\n\n"
        "Write a 1-2 sentence summary that names this target role, refers to at least one actual rating, and identifies "
        "the most important strength or gap visible in the submitted data. Create no more than four warnings. "
        "Each warning must name a supplied skill, cite its exact rating, explain why that skill matters for this role, "
        "and describe the specific capability that is currently underdeveloped. Do not create warnings about skills "
        "the candidate did not submit.\n\n"
        "Provide 2-4 prioritized recommendations. Every recommendation must specify: (1) the exact task to do, "
        "(2) a concrete output to create, and (3) how the candidate can check completion or quality. Tie each action "
        "to a named submitted skill and this target role. Avoid vague advice such as 'keep learning', 'practice more', "
        "'build projects', or 'improve communication' unless the exact exercise, deliverable, and success check are stated. "
        "Do not repeat the same advice in different words. Use concise, direct language.\n\n"
        "Important interpretation limits: a self-rating of 1 or 2 is not proof of inability, failure, or lack of a capability. "
        "Use language such as 'development priority' or 'area to validate', never 'cannot', 'unable', 'lacks the ability', "
        "'current inability', or 'immediate failure'. A tool such as Figma is not a universal requirement for every "
        "Digital Marketer; only flag it when the candidate's stated role focus makes design production central. "
        "For Digital Marketer, prioritize communication/copywriting and campaign data analysis; treat problem solving "
        "and teamwork as supporting capabilities, and Figma/Python as optional unless the profile specifies a design "
        "or technical-marketing focus. Distinguish core role skills from optional tools. "
        "Prefer fewer relevant warnings over a long list of weakly relevant ones."
    )


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/healthz")
def healthz():
    """Lightweight readiness probe; never initializes external AI clients."""
    return jsonify({"status": "ok"}), 200


@app.get("/api/health")
def health():
    # Check configuration without constructing the Gemini SDK client.
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    configured = bool(api_key and api_key != "your_gemini_api_key_here")
    return jsonify(
        {
            "status": "ok",
            "ai_configured": configured,
        }
    ), 200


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

    analysis = _personalize_early_analysis(payload, analysis)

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
    except Exception:
        return jsonify({"error": "Invalid Skill Analyzer input. Check the required fields and value limits."}), 400

    skills_lines = "\n".join(f"- {s.name}: {s.rating}/5" for s in payload.skills)
    role_lens = _role_guidance(payload.career)
    prompt = (
        "You are producing a role-specific competency assessment for one candidate.\n"
        f"Target role: {payload.career}\n"
        f"Experience level: {payload.experience}\n"
        f"Role-specific assessment lens: {role_lens}\n"
        f"Only skills supplied by the candidate (self-rated 1-5):\n{skills_lines}\n\n"
        "Benchmarking rules: return exactly one benchmark for each supplied skill, in the same order and with the same "
        "skill name. Never add an unsubmitted skill and never treat an unlisted skill as missing. Ratings are self-reported, "
        "not verified. Calibrate target_rating to experience: for a beginner/student, use 2-3 for foundations; for less "
        "than one year, normally 3 for core skills; for 1-3 years, normally 3-4; for 3+ years, normally 4 for core skills. "
        "Use 5 only when expert-level capability is genuinely central to this specific role. Do not set every target to 5. "
        "Prioritize role-critical skills over generic soft skills.\n\n"
        "For each skill, status must follow this exact rule: Strong if current_rating >= target_rating; Developing if "
        "the gap is exactly one point; Priority Gap if the gap is two or more points. The backend will verify these labels. "
        "Each advice sentence must name a concrete exercise or task for this skill, a small artifact/output, and a check "
        "that demonstrates progress. Avoid generic phrases like 'practice regularly' or 'gain more experience'.\n\n"
        "career_match_percent must be a cautious 0-100 estimate based on the supplied ratings, target expectations, "
        "role criticality, and stated experience. It is not a validated employability test. Strengths must be skills whose "
        "ratings meet or exceed their role-calibrated targets. priority_gaps must include only supplied skills below target, "
        "ranked by role importance and size of gap; explain the role-specific consequence in each reason.\n\n"
        "The 30-day roadmap must contain 3-5 ordered weekly actions. The 60-day roadmap must contain 3-5 next-stage "
        "actions that build on the first month. Every item must mention a concrete task and deliverable (for example, "
        "a tested API, SQL analysis with documented queries, usability-tested prototype, campaign measurement report, "
        "security log triage exercise, or requirements/user-story pack as appropriate to the supplied skill). Select "
        "examples only when they match the target role and supplied skills. Do not invent completed work, credentials, "
        "test results, salary information, or live labour-market facts. No motivational filler; return concise, "
        "candidate-specific content in every field."
    )
    result, err_resp = _run_gemini_json(prompt, SkillAnalyzerResponse)
    if err_resp is not None:
        return err_resp

    # Enforce consistent benchmark status labels from the returned ratings.
    for benchmark in result.benchmarks:
        gap = benchmark.target_rating - benchmark.current_rating
        if gap <= 0:
            benchmark.status = "Strong"
        elif gap == 1:
            benchmark.status = "Developing"
        else:
            benchmark.status = "Priority Gap"

    # Calculate readiness from role-calibrated benchmark ratings.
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
    except Exception:
        return jsonify({"error": "Invalid Career Path input. Check the required fields and value limits."}), 400

    skills_lines = (
        "\n".join(f"- {skill.name}: {skill.rating}/5" for skill in payload.skills)
        if payload.skills
        else "No current skill ratings were supplied."
    )
    role_lens = _role_guidance(payload.career)
    prompt = (
        "You are building a practical progression plan for this one candidate, not a generic career ladder.\n"
        f"Education: {payload.education}\n"
        f"Field: {payload.field}\n"
        f"Target role: {payload.career}\n"
        f"Experience: {payload.experience}\n"
        f"Role-specific assessment lens: {role_lens}\n"
        f"Candidate's self-rated skills: {skills_lines}\n\n"
        "Use the field, experience and supplied ratings to choose an appropriate starting point. If ratings are absent, "
        "say the plan is based on profile and experience only; do not pretend skills were assessed. Ratings are self-reported. "
        "Do not invent internships, projects, employment history, certificates, or achievements.\n\n"
        "Create exactly three sequential phases: (1) close the most important foundations visible in the profile, "
        "(2) apply those skills in a role-relevant portfolio project, and (3) prepare for the next realistic role step "
        "through review, evidence, and interview practice. Adapt the details to the target role; do not use the same "
        "generic phase text for every career. Give each phase a realistic duration and 2-4 milestones. Each milestone "
        "must specify an action plus an observable deliverable or completion check.\n\n"
        "Return 2-3 specific, plausible role titles appropriate to the candidate's stated experience. Do not promise "
        "a job outcome. The positioning note must explain how this candidate can demonstrate fit using the stated field "
        "and rated skills; do not make unsupported claims about current market demand, salary, or employer preferences. "
        "Avoid vague phrases like 'build your skills', 'gain experience', 'network more', or 'create a portfolio' unless "
        "you specify exactly what to build, where relevant, and what evidence it should contain. No generic motivational "
        "filler. Keep all details linked to the supplied profile."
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
    except Exception:
        return jsonify({"error": "Invalid Learning Hub input. Check the required fields and value limits."}), 400

    skills_lines = "\n".join(f"- {skill.name}: {skill.rating}/5" for skill in payload.skills)
    role_lens = _role_guidance(payload.career)
    focus_is_all = payload.focus_area.strip().casefold() in {"all skill gaps", "all", ""}
    focus_instruction = (
        "Prioritize the candidate's lowest-rated skills that matter most for this target role. "
        "Do not assume any unlisted skill is missing."
        if focus_is_all
        else f"Keep every module directly within this requested focus: '{payload.focus_area}'. "
             "Select only matching skills from the submitted list; do not add unrelated topics."
    )
    prompt = (
        "You are designing a practical, individualized study plan for one learner.\n"
        f"Target role: {payload.career}\n"
        f"Role-specific assessment lens: {role_lens}\n"
        f"Requested focus area: {payload.focus_area}\n"
        f"Self-rated skills (1=Beginner, 5=Advanced):\n{skills_lines}\n\n"
        f"{focus_instruction}\n"
        "Treat ratings as self-reported. Choose 3-5 modules that address distinct, concrete sub-skills. "
        "Set each module's level from the candidate's rating: low ratings should start with foundations; higher "
        "ratings should move to applied or advanced work. Avoid repeating the same module with a different title.\n\n"
        "For each module, provide: a precise title; one named skill from the supplied list; realistic hours; "
        "a level; 2-4 specific study topics; and a small project with a clear deliverable and acceptance check. "
        "The project must use the target career context and the selected skill, not a generic to-do app or generic "
        "portfolio task unless that example genuinely fits the chosen skill.\n\n"
        "The summary must state which submitted skill gaps this plan targets and why they come first. Avoid generic "
        "advice such as 'watch tutorials', 'practice daily', or 'keep learning'. Do not invent the learner's prior "
        "experience, certifications, resources, or completed projects. No motivational filler or unsupported job-market "
        "claims. Make the plan specific enough that the learner can start the first task without guessing."
    )
    result, err_resp = _run_gemini_json(prompt, LearningHubResponse)
    if err_resp is not None:
        return err_resp
    return jsonify({"model": GEMINI_MODEL, "result": result.model_dump()})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
