import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from typing import List, Literal

from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_from_directory
from flask_limiter import Limiter
from google import genai
from pydantic import BaseModel, Field
from job_readiness import job_readiness_bp

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR / "CareerAI_Early_Detection_Frontend"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="")
app.register_blueprint(job_readiness_bp)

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
    status: Literal["Above target", "Meets target", "Developing", "Priority Gap", "Optional", "Not mapped"]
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
    experience: str = Field(default="Beginner / Student", max_length=100)
    focus_area: str = Field(default="All skill gaps", max_length=120)
    skills: List[SkillInput] = Field(default_factory=list, max_length=20)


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
        "supporting": {"data_analysis", "sql", "teamwork", "communication", "digital_literacy"},
        "optional": {"design_tool"},
    },
    "data analyst": {
        "core": {"data_analysis", "programming", "problem_solving", "sql"},
        "supporting": {"communication", "teamwork", "digital_literacy"},
        "optional": {"design_tool"},
    },
    "ui/ux designer": {
        "core": {"design_tool", "communication", "problem_solving"},
        "supporting": {"teamwork", "digital_literacy", "data_analysis"},
        "optional": {"programming", "sql"},
    },
    "digital marketer": {
        "core": {"communication", "data_analysis", "digital_literacy", "digital_marketing"},
        "supporting": {"problem_solving", "teamwork"},
        "optional": {"design_tool", "programming", "sql"},
    },
    "cybersecurity analyst": {
        "core": {"problem_solving", "digital_literacy", "programming", "cybersecurity_fundamentals"},
        "supporting": {"data_analysis", "communication", "teamwork"},
        "optional": {"design_tool", "sql"},
    },
    "business analyst": {
        "core": {"communication", "problem_solving", "data_analysis"},
        "supporting": {"teamwork", "digital_literacy"},
        "optional": {"programming", "design_tool", "sql"},
    },
}


def _skill_family(skill_name: str) -> str | None:
    name = " ".join(skill_name.casefold().replace("/", " ").split())
    if any(term in name for term in ("seo", "search engine optimization", "social media marketing", "campaign management", "digital advertising", "paid ads", "google ads", "meta ads", "email marketing", "ppc", "sem", "keyword research")):
        return "digital_marketing"
    if any(term in name for term in ("network security", "networking", "linux fundamentals", "siem", "incident response", "vulnerability management", "security monitoring", "soc analyst", "firewall")):
        return "cybersecurity_fundamentals"
    if any(term in name for term in ("communication", "copywriting", "content writing", "public speaking", "technical writing")):
        return "communication"
    if any(term in name for term in ("problem", "troubleshooting", "debugging", "critical thinking", "analytical reasoning")):
        return "problem_solving"
    if any(term in name for term in ("python", "programming", "coding", "software development", "javascript", "react", "java", "c++", "version control", "api development")):
        return "programming"
    if re.search(r"\bgit\b", name, re.IGNORECASE):
        return "programming"
    if re.search(r"\bsql\b|structured query language", name, re.IGNORECASE):
        return "sql"
    if any(term in name for term in ("data", "analytics", "sql", "spreadsheet", "excel", "tableau", "power bi", "reporting", "google analytics")):
        return "data_analysis"
    if any(term in name for term in ("team", "collaboration", "stakeholder coordination")):
        return "teamwork"
    if any(term in name for term in ("digital literacy", "digital skills", "digital tools", "online tools")):
        return "digital_literacy"
    if any(term in name for term in ("figma", "canva", "visual design", "ui design", "photoshop", "illustrator", "wireframing", "prototyping", "user research", "usability testing")):
        return "design_tool"
    return None


ROLE_SKILL_CONTEXT = {
    "digital marketer": {
        "digital_marketing": "planning, launching, and measuring channel-specific campaigns such as SEO, paid search, or social media",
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
        "sql": "querying relational application data and verifying joins, constraints, and transaction results",
    },
    "data analyst": {
        "sql": "querying, joining, aggregating, and validating relational datasets for analysis",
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
        "cybersecurity_fundamentals": "understanding network events, security monitoring, and safe incident-response workflows",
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
        "digital_marketing": (
            "Plan and measure one focused digital campaign",
            "Choose one channel and a clearly defined audience for a mock product. Set one measurable campaign objective, choose two or three relevant keywords or audience criteria, draft the required assets, and build a tracking sheet. State the metric, baseline, and decision rule you would use to evaluate the campaign."
        ),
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
        "sql": (
            "Query and validate an application's relational data",
            "Use a sample application database with related tables. Write parameterized SELECT and JOIN queries for one feature, handle empty results safely, and verify that the result count and key fields match the source records. Save the query and a short test note."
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
        "sql": (
            "Write and validate SQL queries for a business question",
            "Use a relational practice database with Customers, Orders, OrderItems, and Products. Write queries with SELECT, WHERE, JOIN, GROUP BY, and HAVING to answer a stated business question. Save the SQL script and result table; verify join keys, row counts, and totals against an independent query."
        ),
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
        "cybersecurity_fundamentals": (
            "Analyse a safe sample network-security event",
            "Use a fictional or public training log to identify the event type, source, destination, timestamp, and outcome. Write a short evidence note separating observed facts from assumptions, then list the next safe verification steps."
        ),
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
    if not groups:
        # Preserve the AI's role-specific output for careers outside the
        # curated role map rather than overwriting it with empty deterministic lists.
        return analysis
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
    if not relevant:
        return analysis
    relevant_sorted = sorted(
        relevant,
        key=lambda item: (
            0 if item["category"] == "core" else 1,
            item["rating"],
            item["name"].casefold(),
        ),
    )

    # Compare each self-rating with the same experience-adjusted target used
    # by Skill Analyzer. A rating of 2/5 is not a gap when the current role
    # expectation for that supporting skill is also 2/5.
    for item in relevant_sorted:
        item["target"] = _experience_target(
            item["category"], payload.experience
        )
        item["gap"] = item["target"] - item["rating"]

    warnings = []
    for item in relevant_sorted:
        if item["gap"] <= 0 or len(warnings) >= 4:
            continue
        family = item["family"]
        role_context = contexts.get(family, "completing tasks in this target role")
        detail = (
            f"You self-rated {item['name']} at {item['rating']}/5 against an "
            f"experience-adjusted target of {item['target']}/5. For a {payload.career}, "
            f"this skill supports {role_context}. Validate the development area with a practical task; "
            "a self-rating is not proof of inability."
        )
        warnings.append(
            WarningItem(
                title=f"{item['name']} development priority",
                detail=detail,
                severity="high" if item["category"] == "core" and item["gap"] >= 2 else "medium",
            )
        )
    analysis.early_warnings = warnings

    recommendation_candidates = [
        item for item in relevant_sorted
        if item["gap"] > 0 and item["family"] in actions
    ]
    if len(recommendation_candidates) < 2:
        # Add core skills near target as maintenance/practice areas only after
        # all actual role-relevant gaps have been included.
        maintenance = [
            item for item in relevant_sorted
            if item["gap"] <= 0 and item["category"] == "core"
            and item["family"] in actions
        ]
        recommendation_candidates.extend(maintenance)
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
        # Add distinct core-skill maintenance actions before using any model fallback.
        maintenance_candidates = [
            item for item in relevant_sorted
            if item["category"] == "core" and item["family"] in actions
            and item["family"] not in seen_families
        ]
        for item in maintenance_candidates:
            title, detail = actions[item["family"]]
            recommendations.append(
                RecommendationItem(
                    title=f"Maintain {item['name']}: {title[0].lower() + title[1:]}",
                    detail=(
                        f"Your current self-rating is {item['rating']}/5. "
                        f"Complete this role-specific maintenance task: {detail}"
                    ),
                )
            )
            seen_families.add(item["family"])
            if len(recommendations) >= 2:
                break

    analysis.recommendations = recommendations[:4]

    # Use the same role-priority ordering for the summary as for warnings:
    # core skills first, then supporting skills; optional tools stay excluded.
    low_priority = [item for item in relevant_sorted if item["gap"] > 0]
    strongest = [
        item for item in relevant_sorted
        if item["rating"] >= item["target"]
    ]
    if low_priority:
        primary = low_priority[0]
        summary = (
            f"For your {payload.career} goal, {primary['name']} is the clearest development priority "
            f"from your self-ratings ({primary['rating']}/5)."
        )
    else:
        summary = (
            f"Your submitted core and supporting skills meet their current experience-adjusted "
            f"benchmarks for your {payload.career} goal."
        )
    if strongest:
        best = max(strongest, key=lambda item: item["rating"])
        summary += f" {best['name']} is a relative strength at {best['rating']}/5."
    summary += " These are self-reported ratings, not verified practical test results."
    analysis.summary = summary
    analysis.skills_to_improve_count = len(low_priority)

    # Derive dashboard scores from the same role/experience expectations used
    # for warnings and benchmarks. Readiness reflects current skill ratings
    # against the full 5-point scale; career match reflects ratings relative
    # to the role-calibrated target. Core skills carry more weight than support
    # or optional tools, so optional design tools do not dominate unrelated roles.
    # Score only mapped core/supporting capabilities. Optional tools such as
    # Figma must not increase or decrease a candidate's fit for an unrelated role.
    weights = {"core": 3, "supporting": 2}
    role_scored = [
        item for item in submitted
        if item["category"] in ("core", "supporting")
    ]
    if not role_scored:
        role_scored = submitted
        weights = {"core": 1, "supporting": 1, "optional": 1, None: 1}

    all_scored = []
    for item in role_scored:
        item_target = _experience_target(item["category"], payload.experience)
        all_scored.append({
            **item,
            "target": item_target,
            "weight": weights.get(item["category"], 1),
        })

    total_weight = sum(item["weight"] for item in all_scored)
    readiness_numerator = sum(
        item["rating"] * item["weight"] for item in all_scored
    )
    match_denominator = sum(
        item["target"] * item["weight"] for item in all_scored
    )
    match_numerator = sum(
        min(item["rating"], item["target"]) * item["weight"]
        for item in all_scored
    )
    analysis.readiness_score = (
        round((readiness_numerator / (5 * total_weight)) * 100)
        if total_weight else 0
    )
    analysis.career_match_percent = (
        round((match_numerator / match_denominator) * 100)
        if match_denominator else 0
    )
    return analysis



def _role_skill_items(career: str, skills: List[SkillInput]):
    role = " ".join(career.casefold().split())
    groups = ROLE_SKILL_GROUPS.get(role)
    items = []
    for skill in skills:
        family = _skill_family(skill.name)
        category = None
        if groups and family:
            for group_name in ("core", "supporting", "optional"):
                if family in groups[group_name]:
                    category = group_name
                    break
        items.append({
            "name": skill.name,
            "rating": skill.rating,
            "family": family,
            "category": category,
        })
    return items


def _current_skill_score(career: str, skills: List[SkillInput]) -> int:
    """Return a role-weighted self-rating score, not a validated readiness test."""
    items = _role_skill_items(career, skills)
    relevant = [
        item for item in items
        if item["category"] in ("core", "supporting")
    ]
    if not relevant:
        relevant = items
        weights = {"core": 1, "supporting": 1, "optional": 1, None: 1}
    else:
        weights = {"core": 3, "supporting": 2}

    total_weight = sum(weights.get(item["category"], 1) for item in relevant)
    achieved = sum(
        item["rating"] * weights.get(item["category"], 1)
        for item in relevant
    )
    return round((achieved / (5 * total_weight)) * 100) if total_weight else 0


def _experience_target(category: str | None, experience: str, fallback: int = 3) -> int:
    normalized = experience.casefold().replace("–", "-")
    beginner = "beginner" in normalized or "student" in normalized
    under_one = "less than 1" in normalized
    mid = "1-3" in normalized
    senior = "3+" in normalized

    if category == "core":
        return 4 if (mid or senior) else 3
    if category == "supporting":
        return 3 if (mid or senior) else 2
    if category == "optional":
        return 3 if senior else (2 if (under_one or mid) else 1)
    return max(1, min(5, fallback))


def _skill_action(career: str, skill_name: str, family: str | None):
    role = " ".join(career.casefold().split())
    action = ROLE_ACTIONS.get(role, {}).get(family)
    if action:
        return action
    context = ROLE_SKILL_CONTEXT.get(role, {}).get(
        family, f"one practical task in the {career} role"
    )
    title = f"Apply {skill_name} to a {career} task"
    detail = (
        f"Choose one small, realistic {career} scenario that uses {skill_name}. "
        f"Complete a defined task related to {context}, save the resulting work as an artifact, "
        "and review it against a short checklist of correctness, clarity, and completeness."
    )
    return title, detail


def _skill_priority_order(item):
    category_order = {"core": 0, "supporting": 1, "optional": 2, None: 3}
    target = item.get("target", item["rating"])
    gap = max(0, target - item["rating"])
    return (category_order.get(item["category"], 3), -gap, item["rating"], item["name"].casefold())


def _skill_gap_summary(payload: SkillAnalyzerRequest, result: SkillAnalyzerResponse) -> dict:
    """Summarize submitted skills with curated role benchmarks only."""
    items = _role_skill_items(payload.career, payload.skills)
    benchmarks = {b.skill.casefold(): b for b in result.benchmarks}
    relevant = []
    optional_count = 0
    unmapped_count = 0

    for item in items:
        category = item["category"]
        if category == "optional":
            optional_count += 1
            continue
        if category not in ("core", "supporting"):
            unmapped_count += 1
            continue
        benchmark = benchmarks.get(item["name"].casefold())
        if benchmark is None:
            continue
        weight = 3 if category == "core" else 2
        relevant.append({
            "category": category,
            "current": item["rating"],
            "target": benchmark.target_rating,
            "gap": max(0, benchmark.target_rating - item["rating"]),
            "weight": weight,
        })

    if not relevant:
        return {
            "assessed_relevant_skills": 0,
            "core_skills": 0,
            "supporting_skills": 0,
            "skills_at_target": 0,
            "developing_skills": 0,
            "priority_gap_skills": 0,
            "optional_skills": optional_count,
            "unmapped_skills": unmapped_count,
            "weighted_gap_percent": None,
            "method_note": (
                "No submitted skills have a curated core/supporting benchmark for this role. "
                "AI guidance remains available, but a weighted gap percentage is not calculated."
            ),
        }

    weighted_deficit = sum(item["gap"] * item["weight"] for item in relevant)
    maximum_deficit = sum(max(0, item["target"] - 1) * item["weight"] for item in relevant)
    weighted_gap_percent = round(weighted_deficit / maximum_deficit * 100) if maximum_deficit else 0

    return {
        "assessed_relevant_skills": len(relevant),
        "core_skills": sum(item["category"] == "core" for item in relevant),
        "supporting_skills": sum(item["category"] == "supporting" for item in relevant),
        "skills_at_target": sum(item["gap"] == 0 for item in relevant),
        "developing_skills": sum(item["gap"] == 1 for item in relevant),
        "priority_gap_skills": sum(item["gap"] >= 2 for item in relevant),
        "optional_skills": optional_count,
        "unmapped_skills": unmapped_count,
        "weighted_gap_percent": weighted_gap_percent,
        "method_note": (
            "Calculated from submitted self-ratings and experience-adjusted targets. "
            "Core skills carry weight 3; supporting skills carry weight 2. "
            "Optional and unmapped skills are excluded. This is a coaching indicator, not a validated hiring test."
        ),
    }


def _personalize_skill_analyzer(
    payload: SkillAnalyzerRequest, result: SkillAnalyzerResponse
) -> SkillAnalyzerResponse:
    role = " ".join(payload.career.casefold().split())
    groups = ROLE_SKILL_GROUPS.get(role)
    if not groups:
        return result

    items = _role_skill_items(payload.career, payload.skills)
    ai_benchmarks = {
        benchmark.skill.casefold(): benchmark for benchmark in result.benchmarks
    }
    normalized_items = []
    benchmarks = []

    for item in items:
        ai_benchmark = ai_benchmarks.get(item["name"].casefold())
        fallback_target = ai_benchmark.target_rating if ai_benchmark else 3
        target = _experience_target(item["category"], payload.experience, fallback_target)
        gap = target - item["rating"]
        if item["category"] == "optional":
            status = "Optional"
            advice = (
                f"{item['name']} is an optional tool for many {payload.career} roles. "
                "It is excluded from core role-fit scoring and priority-gap counts. "
                "Develop it when a target job description or chosen specialization specifically requires it."
            )
        elif item["category"] is None:
            status = "Not mapped"
            advice = (
                f"{item['name']} has no curated core/supporting benchmark for {payload.career}. "
                "It is not treated as a confirmed role requirement or included in role-fit scoring. "
                "Keep it in your profile when it is relevant to a specific job description."
            )
        else:
            status = (
                "Above target" if gap < 0
                else "Meets target" if gap == 0
                else "Developing" if gap == 1
                else "Priority Gap"
            )
            title, detail = _skill_action(payload.career, item["name"], item["family"])
            advice = f"{title}. {detail}"
        benchmark = SkillBenchmark(
            skill=item["name"],
            current_rating=item["rating"],
            target_rating=target,
            status=status,
            advice=advice,
        )
        normalized_items.append({**item, "target": target, "gap": gap})
        benchmarks.append(benchmark)

    role_relevant = [
        item for item in normalized_items
        if item["category"] in ("core", "supporting")
    ]
    if not role_relevant:
        result.benchmarks = benchmarks
        return result

    strengths = [
        f"{item['name']} ({item['rating']}/5) meets the experience-adjusted target of {item['target']}/5."
        for item in role_relevant
        if item["gap"] <= 0
    ][:5]

    ranked = sorted(role_relevant, key=_skill_priority_order)
    priority_gaps = []
    for item in ranked:
        if item["gap"] <= 0:
            continue
        category = item["category"]
        priority = (
            "High" if category == "core" and item["gap"] >= 2
            else "Medium" if category == "core" or item["gap"] >= 2
            else "Low"
        )
        context = ROLE_SKILL_CONTEXT.get(role, {}).get(
            item["family"], f"performing practical {payload.career} tasks"
        )
        priority_gaps.append(
            SkillPriorityGap(
                skill=item["name"],
                current_rating=item["rating"],
                target_rating=item["target"],
                priority=priority,
                reason=(
                    f"This is a {category} capability for {payload.career}. "
                    f"Your self-rating is {item['rating']}/5 against an experience-adjusted target "
                    f"of {item['target']}/5; it supports {context}. Validate the gap with a practical task."
                ),
            )
        )
        if len(priority_gaps) >= 10:
            break

    if not strengths:
        strengths = [
            "No submitted core or supporting skill currently meets its experience-adjusted target. "
            "Use the first priority-gap exercise to establish a practical baseline."
        ]

    # Career match compares role-relevant ratings with role/experience targets.
    # Optional and unmapped tools are not used as evidence of fit for this role.
    weighted_total = sum(
        item["target"] * {"core": 3, "supporting": 2}[item["category"]]
        for item in role_relevant
    )
    weighted_achieved = sum(
        min(item["rating"], item["target"]) * {"core": 3, "supporting": 2}[item["category"]]
        for item in role_relevant
    )
    match_percent = round((weighted_achieved / weighted_total) * 100) if weighted_total else 0

    if priority_gaps:
        first_gap = priority_gaps[0]
        overall_fit = (
            f"For a {payload.experience} candidate targeting {payload.career}, "
            f"{len(role_relevant)} submitted core or supporting skills were assessed. "
            f"The first development priority is {first_gap.skill} "
            f"({first_gap.current_rating}/5 versus a target of {first_gap.target_rating}/5)."
        )
    else:
        overall_fit = (
            f"All submitted core and supporting skills meet their current experience-adjusted "
            f"benchmarks for {payload.career}. These are self-reported ratings, not practical test results."
        )

    ranked_action_candidates = sorted(
        [item for item in role_relevant if item["family"] in ROLE_ACTIONS.get(role, {})],
        key=_skill_priority_order,
    )
    action_items = []
    seen_action_families = set()
    seen_action_titles = set()
    for item in ranked_action_candidates:
        family = item["family"]
        title, _ = _skill_action(payload.career, item["name"], family)
        title_key = title.casefold().strip()
        if family in seen_action_families or title_key in seen_action_titles:
            continue
        action_items.append(item)
        seen_action_families.add(family)
        seen_action_titles.add(title_key)
        if len(action_items) >= 4:
            break

    roadmap_30 = []
    roadmap_60 = []
    for index, item in enumerate(action_items):
        title, detail = _skill_action(payload.career, item["name"], item["family"])
        week = index + 1
        roadmap_30.append(
            f"Week {week}: {title}. Deliverable and quality check: {detail}"
        )
        roadmap_60.append(
            f"Week {week + 4}: Extend the {item['name']} exercise into a second "
            f"{payload.career} scenario. Produce a revised artifact, compare it with the first "
            "version using the same quality checklist, and record the measurable improvement."
        )

    # The response schema requires at least three actions. Use progressive stages
    # of the same submitted skill when the learner has fewer than three mapped skills.
    while len(roadmap_30) < 3 and action_items:
        item = action_items[0]
        title, detail = _skill_action(payload.career, item["name"], item["family"])
        stage_number = len(roadmap_30) + 1
        roadmap_30.append(
            f"Week {stage_number}: Stage {stage_number} for {item['name']}: "
            f"{'complete the first exercise' if stage_number == 1 else 'repeat it with a different scenario' if stage_number == 2 else 'review and refine the output'}. "
            f"Evidence and quality check: {detail}"
        )
        roadmap_60.append(
            f"Week {stage_number + 4}: Stage {stage_number} extension for {item['name']}: "
            "apply the skill to a more demanding second case, compare both artifacts against the same checklist, "
            "and record the specific improvement."
        )

    result.overall_fit = overall_fit
    result.career_match_percent = match_percent
    result.strengths = strengths
    result.priority_gaps = priority_gaps
    result.benchmarks = benchmarks
    if len(roadmap_30) >= 3:
        result.roadmap_30_days = roadmap_30[:5]
        result.roadmap_60_days = roadmap_60[:5]
    return result


ROLE_NEXT_STEPS = {
    "software developer": {
        "entry": ["Junior Software Developer", "Associate Application Developer", "Software Development Engineer I"],
        "mid": ["Software Developer", "Backend or Frontend Developer", "Full-Stack Developer"],
        "experienced": ["Software Developer", "Backend or Frontend Developer", "Full-Stack Developer"],
        "senior": ["Senior Software Developer", "Technical Lead", "Platform Engineer"],
    },
    "data analyst": {
        "entry": ["Junior Data Analyst", "Reporting Analyst", "Business Intelligence Analyst"],
        "mid": ["Data Analyst", "Product Analyst", "Business Intelligence Analyst"],
        "experienced": ["Data Analyst", "Product Analyst", "Business Intelligence Analyst"],
        "senior": ["Senior Data Analyst", "Analytics Lead", "Analytics Consultant"],
    },
    "ui/ux designer": {
        "entry": ["Junior UI/UX Designer", "Product Design Associate", "UX Design Assistant"],
        "mid": ["UI/UX Designer", "Product Designer", "UX Designer"],
        "experienced": ["UI/UX Designer", "Product Designer", "UX Designer"],
        "senior": ["Senior Product Designer", "UX Lead", "Design Systems Designer"],
    },
    "digital marketer": {
        "entry": ["Digital Marketing Assistant", "Content Marketing Associate", "Performance Marketing Associate"],
        "mid": ["Digital Marketing Specialist", "SEO/SEM Specialist", "Performance Marketing Specialist"],
        "experienced": ["Digital Marketing Specialist", "SEO/SEM Specialist", "Performance Marketing Specialist"],
        "senior": ["Senior Digital Marketing Specialist", "Growth Marketing Manager", "Performance Marketing Lead"],
    },
    "cybersecurity analyst": {
        "entry": ["Junior Security Analyst", "SOC Analyst I", "Security Operations Associate"],
        "mid": ["Cybersecurity Analyst", "Incident Response Analyst", "Vulnerability Management Analyst"],
        "experienced": ["Cybersecurity Analyst", "Incident Response Analyst", "Vulnerability Management Analyst"],
        "senior": ["Senior Security Analyst", "Incident Response Lead", "Security Operations Lead"],
    },
    "business analyst": {
        "entry": ["Junior Business Analyst", "Requirements Analyst", "Business Operations Analyst"],
        "mid": ["Business Analyst", "Product Analyst", "Process Improvement Analyst"],
        "experienced": ["Business Analyst", "Product Analyst", "Process Improvement Analyst"],
        "senior": ["Senior Business Analyst", "Lead Business Analyst", "Product Owner"],
    },
}

ROLE_FOUNDATION_SKILLS = {
    "software developer": [("programming", "Programming fundamentals"), ("problem_solving", "Problem solving")],
    "data analyst": [("data_analysis", "Data analysis"), ("programming", "SQL or Python for data work")],
    "ui/ux designer": [("design_tool", "User flows and interface prototyping"), ("communication", "Explaining design decisions")],
    "digital marketer": [("digital_marketing", "Digital campaign planning and measurement"), ("communication", "Campaign communication and copywriting")],
    "cybersecurity analyst": [("cybersecurity_fundamentals", "Security monitoring fundamentals"), ("problem_solving", "Evidence-based alert triage")],
    "business analyst": [("communication", "Requirements elicitation and documentation"), ("problem_solving", "Process analysis and improvement")],
}


ROLE_PORTFOLIO_PROJECT = {
    "software developer": (
        "a small tested application or API",
        "Include the source code, setup instructions, input validation, automated tests, and a short explanation of one design decision."
    ),
    "data analyst": (
        "an end-to-end analysis case study",
        "Include the source-data description, cleaning steps, documented queries or calculations, one chart, three evidence-based findings, and one limitation."
    ),
    "ui/ux designer": (
        "a user-flow and clickable prototype case study",
        "Include the target user task, user flow, wireframes, linked prototype, usability observations, and at least one revision tied to feedback."
    ),
    "digital marketer": (
        "a measurable mock campaign case study",
        "Include the audience segment, campaign objective, copy variants, channel plan, tracking sheet, sample performance measures, and one proposed optimization."
    ),
    "cybersecurity analyst": (
        "a simulated security-alert investigation",
        "Use fictional or safe sample logs. Include the alert timeline, observed evidence, unknowns, severity rationale, recommended next checks, and an incident handoff note."
    ),
    "business analyst": (
        "a process-improvement and requirements case study",
        "Include the stakeholder question, process map, user stories, testable acceptance criteria, KPI baseline, and a revised process with a stated measure."
    ),
}


def _personalize_career_path(
    payload: CareerPathRequest, result: CareerPathResponse
) -> CareerPathResponse:
    role = " ".join(payload.career.casefold().split())
    groups = ROLE_SKILL_GROUPS.get(role)
    if not groups:
        # Keep AI-generated guidance for careers without a curated role map.
        return result

    items = _role_skill_items(payload.career, payload.skills)
    relevant = [
        item for item in items
        if item["category"] in ("core", "supporting")
    ]
    skills_assessed = bool(relevant)

    if skills_assessed:
        for item in relevant:
            item["target"] = _experience_target(item["category"], payload.experience)
            item["gap"] = item["target"] - item["rating"]
        ranked = sorted(relevant, key=_skill_priority_order)
        priority_items = [item for item in ranked if item["gap"] > 0]
        focus_items = (priority_items or ranked)[:3]
        strongest = sorted(
            [item for item in relevant if item["gap"] <= 0],
            key=lambda item: (-item["rating"], item["name"].casefold()),
        )
        focus_names = ", ".join(
            f"{item['name']} ({item['rating']}/5)" for item in focus_items
        )
    else:
        # No self-ratings (or only optional/unmapped skills) were supplied.
        # Build a role-foundation plan without claiming any skill was assessed.
        priority_items = []
        strongest = []
        focus_items = [
            {
                "family": family,
                "name": skill_name,
                "rating": None,
                "category": "core",
                "target": None,
                "gap": None,
            }
            for family, skill_name in ROLE_FOUNDATION_SKILLS.get(role, [])[:2]
        ]
        if not focus_items:
            return result
        focus_names = ", ".join(item["name"] for item in focus_items)

    primary = focus_items[0]
    positioning = (
        f"You are planning for {payload.career} with {payload.experience} experience, "
        f"{payload.education} education in {payload.field}. "
    )
    if skills_assessed:
        positioning += (
            f"Your submitted role-relevant skills to work on first are {focus_names}. "
        )
        if strongest:
            best = strongest[0]
            positioning += (
                f"{best['name']} ({best['rating']}/5) meets or exceeds its "
                "experience-adjusted self-rating target. Validate each rating with a practical "
                "artifact before presenting it as evidence."
            )
        else:
            positioning += (
                "None of the submitted core or supporting skills currently meets its "
                "experience-adjusted self-rating target. Treat Phase 1 as a baseline-building "
                "stage, not as a job-readiness verdict."
            )
    else:
        positioning += (
            f"No role-relevant skills were rated for this plan. Start with {focus_names}, "
            "complete the baseline exercises, and then run Skill Analyzer to identify verified "
            "development priorities. These are suggested foundations, not claims about your ability."
        )

    phase1_milestones = []
    for item in focus_items[:2]:
        title, detail = _skill_action(payload.career, item["name"], item["family"])
        rating_note = (
            f" Your current self-rating is {item['rating']}/5."
            if item["rating"] is not None else ""
        )
        phase1_milestones.append(
            f"Complete this {item['name']} task: {title}.{rating_note} Evidence to save: {detail}"
        )
    if len(phase1_milestones) < 2:
        phase1_milestones.append(
            f"Revisit {primary['name']} after the exercise, attach the completed artifact, "
            "and record which checklist items passed and which still need work."
        )

    project_title, project_detail = ROLE_PORTFOLIO_PROJECT.get(
        role,
        (f"a practical {payload.career} portfolio case", "Document the task, output, and quality checks.")
    )
    phase2_milestones = [
        f"Build {project_title} using the focus areas: {focus_names}.",
        f"Validate the project: {project_detail}",
        "Record one important design or analytical decision, the evidence behind it, and one limitation or trade-off."
    ]

    phase3_milestones = [
        f"Prepare a concise case study for {project_title}; show the original task, your process, the artifact, and how you checked quality.",
        f"Review the evidence against the core requirements of {payload.career}; identify any remaining gap in {primary['name']} and set a follow-up task.",
        "Prepare two evidence-based interview examples from the work you actually completed. Clearly label simulated work, personal contributions, and any team contributions."
    ]

    experience_text = payload.experience.casefold().replace("–", "-")
    if "3+" in experience_text:
        durations = ["Weeks 1-2", "Weeks 3-5", "Weeks 6-8"]
        progression_band = "experienced"
    elif "1-3" in experience_text:
        durations = ["Weeks 1-2", "Weeks 3-5", "Weeks 6-8"]
        progression_band = "mid"
    else:
        durations = ["Weeks 1-3", "Weeks 4-7", "Weeks 8-12"]
        progression_band = "entry"

    role_steps = ROLE_NEXT_STEPS.get(role, {})
    has_priority_gaps = bool(priority_items)
    if not skills_assessed:
        phase_one_title = "Phase 1: Establish a practical skills baseline"
        phase_one_focus = (
            f"Complete foundational exercises in {', '.join(item['name'] for item in focus_items)}. "
            "Save evidence first; assess skill gaps after the exercises."
        )
    elif has_priority_gaps:
        phase_one_title = "Phase 1: Close the highest-priority skill gaps"
        phase_one_focus = (
            f"Build practical evidence for {', '.join(item['name'] for item in focus_items[:2])} "
            f"at a level appropriate to {payload.experience}."
        )
    else:
        phase_one_title = "Phase 1: Strengthen core skills with practical evidence"
        phase_one_focus = (
            f"Extend your current core skills in {', '.join(item['name'] for item in focus_items[:2])} "
            f"through a practical {payload.career} task."
        )

    result.target_role = payload.career
    result.next_roles = role_steps.get(progression_band, result.next_roles)[:3]
    result.positioning_note = positioning
    result.phases = [
        RoadmapPhase(
            phase=phase_one_title,
            duration=durations[0],
            focus=phase_one_focus,
            milestones=phase1_milestones[:4],
        ),
        RoadmapPhase(
            phase="Phase 2: Build a role-specific portfolio case",
            duration=durations[1],
            focus=f"Combine the focus areas {focus_names} in {project_title}.",
            milestones=phase2_milestones,
        ),
        RoadmapPhase(
            phase="Phase 3: Validate and present your evidence",
            duration=durations[2],
            focus=f"Turn the completed {payload.career} work into clear, verifiable evidence of your contribution.",
            milestones=phase3_milestones,
        ),
    ]
    return result


ROLE_LEARNING_TOPICS = {
    "digital_marketing": ["Define an audience and a measurable campaign objective", "Choose a suitable channel and keyword or targeting approach", "Create campaign assets and tracking measures", "Review channel results and choose one evidence-based optimization"],
    "cybersecurity_fundamentals": ["Identify the relevant asset, event, and security context", "Read a safe sample log or network event", "Separate observed facts from assumptions", "Document a safe verification and escalation path"],
    "communication": ["Role-specific task and audience", "Message or explanation structure", "Draft, review, and revise", "Clarity and evidence checklist"],
    "problem_solving": ["Define expected versus observed behaviour", "Break the task into testable steps", "Compare possible causes or approaches", "Verify the fix or decision with evidence"],
    "programming": ["Inputs, outputs, and edge cases", "Implementation structure and error handling", "Testing with normal and invalid cases", "Readable code and run instructions"],
    "sql": ["Relational tables, primary keys, and foreign keys", "SELECT, WHERE, and sorting", "JOIN, GROUP BY, and aggregate functions", "Data-quality checks and query-result validation"],
    "data_analysis": ["Define the question and measures", "Clean and validate source data", "Calculate and visualize the result", "Explain findings and limitations"],
    "teamwork": ["Clarify roles and shared outcome", "Prepare a review or handoff artifact", "Resolve feedback and track decisions", "Check completeness and ownership"],
    "digital_literacy": ["Choose the relevant tool workflow", "Organize files and source information", "Complete the task using a repeatable process", "Verify output and document the steps"],
    "design_tool": ["Translate the user task into a flow", "Create wireframes or components", "Build and review an interactive artifact", "Check usability and handoff details"],
}


def _personalize_learning_hub(
    payload: LearningHubRequest, result: LearningHubResponse
) -> LearningHubResponse:
    role = " ".join(payload.career.casefold().split())
    groups = ROLE_SKILL_GROUPS.get(role)
    if not groups:
        return result

    items = _role_skill_items(payload.career, payload.skills)
    raw_focus = payload.focus_area.strip()
    focus_is_all = raw_focus.casefold() in ("", "all", "all skill gaps")
    focus_terms = [
        " ".join(term.casefold().split())
        for term in re.split(r"[,;]", raw_focus)
        if term.strip() and term.strip().casefold() not in ("all", "all skill gaps")
    ]

    # SQL is a distinct, practical learning track for Data Analyst candidates.
    # Do not collapse an explicit SQL focus into broad, repeated data-analysis tasks.
    sql_focus = any(
        re.search(r"\bsql\b|structured query language", term, re.IGNORECASE)
        for term in focus_terms
    )
    if role == "data analyst" and sql_focus:
        # Prefer an explicitly rated SQL skill over a broader Data Analysis rating.
        # For example, SQL 4/5 must not be downgraded by Data Analysis 2/5.
        explicit_sql_skill = next(
            (
                skill for skill in payload.skills
                if re.search(r"\bsql\b|structured query language", skill.name, re.IGNORECASE)
            ),
            None,
        )
        related_data_skill = next(
            (skill for skill in payload.skills if _skill_family(skill.name) == "data_analysis"),
            None,
        )
        rating_skill = explicit_sql_skill or related_data_skill
        rating = rating_skill.rating if rating_skill else None
        experience_key = " ".join(payload.experience.casefold().split())
        early_career = any(
            marker in experience_key
            for marker in ("beginner", "student", "less than 1 year", "<1 year")
        )
        # Self-ratings set the starting point; early-career status keeps a high
        # self-rating from jumping directly to advanced material without evidence.
        level = (
            "Beginner" if rating is None or rating <= 2
            else "Intermediate" if rating == 3 or early_career
            else "Advanced"
        )
        if rating is None:
            result.plan_summary = (
                "This is a beginner SQL starter plan for a Data Analyst. No skill ratings were supplied, "
                "so this is a learning sequence, not an assessment of your current ability. It moves from "
                "filtering rows, to joining and aggregating tables, then validating data and reporting findings."
            )
        elif early_career and rating >= 4:
            result.plan_summary = (
                f"This intermediate SQL plan is tailored to a Data Analyst at {payload.experience} experience level. "
                f"You rated {rating_skill.name} at {rating}/5. Because the selected experience level is early-career, "
                "the plan uses applied intermediate SQL tasks before advanced performance and analytical techniques. "
                "The rating is self-reported, not a practical proficiency test."
            )
        else:
            result.plan_summary = (
                f"This {level.casefold()} SQL plan is tailored to a Data Analyst at {payload.experience} experience level. "
                f"Your submitted {rating_skill.name} rating ({rating}/5) is a self-reported starting-level cue, "
                "not proof of practical proficiency. The modules are calibrated to that rating and experience level."
            )

        result.modules = [
            LearningModule(
                title="SQL foundations: select, filter, and sort records",
                skill_focus="SQL",
                estimated_hours=4,
                level=level,
                project_idea=(
                    "Create a small SQLite practice database with an Orders table "
                    "(order_id, customer_id, order_date, status, total_amount) and a Customers table "
                    "(customer_id, customer_name, city). Write at least six queries using SELECT, WHERE, "
                    "AND/OR, ORDER BY, LIMIT, and DISTINCT to find completed orders, orders above a chosen "
                    "value, and the five highest-value orders. Deliverable: a saved .sql file and result "
                    "tables. Check: manually verify sample rows and confirm every customer_id in Orders "
                    "matches a Customers record."
                ),
                study_topics=[
                    "Create a SQLite database and inspect table columns and data types.",
                    "Write SELECT and FROM queries to choose only the required columns.",
                    "Filter records with WHERE, comparison operators, AND, and OR.",
                    "Sort and limit results with ORDER BY and LIMIT; remove duplicates with DISTINCT.",
                ],
            ),
            LearningModule(
                title="SQL analysis: join tables and calculate business metrics",
                skill_focus="SQL",
                estimated_hours=6,
                level=level,
                project_idea=(
                    "Extend the SQLite database with Products (product_id, product_name, category) and "
                    "OrderItems (order_id, product_id, quantity, unit_price). Link Orders to Customers by "
                    "customer_id, and link Orders to Products through OrderItems using order_id and "
                    "product_id; do not join Products directly to Orders. Use INNER JOIN and LEFT JOIN, "
                    "then calculate order counts and sales with COUNT and SUM(quantity * unit_price). "
                    "Calculate average order value by first grouping line totals by order_id, then averaging "
                    "those order totals with AVG. Group sales by product category with GROUP BY and filter "
                    "groups with HAVING. Deliverable: a query file and category sales table. Check: the "
                    "category totals reconcile with the total sales for rows linked to a product, and "
                    "unmatched rows are reported separately."
                ),
                study_topics=[
                    "Define primary and foreign keys for Customers, Orders, Products, and OrderItems.",
                    "Join Orders to Customers by customer_id and Orders to OrderItems by order_id.",
                    "Join OrderItems to Products by product_id; calculate line sales with quantity * unit_price.",
                    "Use COUNT, SUM, AVG, GROUP BY, and HAVING for order and category metrics.",
                ],
            ),
            LearningModule(
                title="SQL quality checks: validate data and report findings",
                skill_focus="SQL",
                estimated_hours=5,
                level=level,
                project_idea=(
                    "Use the practice sales tables to check for missing customer IDs, NULL values, duplicate "
                    "order IDs, and implausible order totals. Use IS NULL, COUNT, COUNT(DISTINCT ...), and "
                    "CASE WHEN to document the checks. Then answer three business questions, such as monthly "
                    "sales, repeat customers, and the highest-revenue category. Deliverable: a validation "
                    "query file and a short report with three findings. Check: every finding must be supported "
                    "by a saved query and reproducible result."
                ),
                study_topics=[
                    "Check missing values with IS NULL and compare COUNT(*) with COUNT(column).",
                    "Detect duplicate records with GROUP BY and HAVING COUNT(*) > 1.",
                    "Classify records with CASE WHEN and handle missing values deliberately.",
                    "Turn query results into three concise findings, each linked to its SQL evidence.",
                ],
            ),
        ]

        # Calibrate the SQL curriculum to the rating of the explicitly selected
        # SQL skill (or the related Data Analysis rating only when SQL was not rated).
        # Keep the three modules distinct while progressing at the learner's level.
        if rating is not None and rating >= 4 and not early_career:
            result.plan_summary = (
                f"This advanced SQL plan is tailored to a Data Analyst at {payload.experience} experience level. "
                f"Your submitted {rating_skill.name} rating ({rating}/5) is a self-reported signal, not a practical "
                "test. The modules focus on advanced querying, performance investigation, and analytical reporting."
            )
            result.modules = [
                LearningModule(
                    title="Advanced SQL: CTEs and window functions",
                    skill_focus="SQL",
                    estimated_hours=6,
                    level="Advanced",
                    project_idea=(
                        "Using the Orders, Customers, Products, and OrderItems practice schema, write a multi-step "
                        "WITH query to calculate monthly sales by category. Add ROW_NUMBER or RANK to identify the "
                        "top products in each category, and use SUM(...) OVER (PARTITION BY ... ORDER BY ...) to "
                        "calculate a running total. Deliverable: a saved SQL script and result tables. Check: compare "
                        "the window-function totals with an independently grouped query and explain any differences."
                    ),
                    study_topics=[
                        "Build readable multi-step queries with common table expressions (WITH).",
                        "Use ROW_NUMBER, RANK, and DENSE_RANK with PARTITION BY and ORDER BY.",
                        "Calculate running totals and moving measures with aggregate window functions.",
                        "Validate window-function results against a separate GROUP BY query.",
                    ],
                ),
                LearningModule(
                    title="SQL performance: inspect plans and test indexes",
                    skill_focus="SQL",
                    estimated_hours=5,
                    level="Advanced",
                    project_idea=(
                        "Choose two analytical queries on the practice sales schema. Inspect each with SQLite "
                        "EXPLAIN QUERY PLAN, identify scans and lookup operations, and propose an index only where "
                        "the filter or join pattern supports it. Compare query timings on the same larger practice "
                        "dataset before and after the index. Deliverable: the queries, query-plan outputs, index "
                        "definition, and a short before/after note. Check: confirm results are unchanged and explain "
                        "the plan difference; do not claim an improvement unless the timings support it."
                    ),
                    study_topics=[
                        "Read SQLite EXPLAIN QUERY PLAN output and identify table scans and index searches.",
                        "Choose candidate indexes from WHERE, JOIN, and ORDER BY patterns.",
                        "Compare query timings under the same dataset and test conditions.",
                        "Explain index trade-offs, including write overhead and storage cost.",
                    ],
                ),
                LearningModule(
                    title="SQL analytics: build cohort and retention measures",
                    skill_focus="SQL",
                    estimated_hours=6,
                    level="Advanced",
                    project_idea=(
                        "Use customer order history to assign each customer a first-purchase month, then calculate "
                        "the number of customers returning in later months. Create a cohort-month and month-offset "
                        "table using date functions, conditional aggregation, and window functions where useful. "
                        "Deliverable: a cohort retention table and a short interpretation of two patterns. Check: "
                        "verify cohort sizes against distinct first-purchase customers and document how missing or "
                        "invalid dates were handled."
                    ),
                    study_topics=[
                        "Define a cohort using each customer's first valid purchase date.",
                        "Calculate month offsets between first purchase and later activity.",
                        "Aggregate retained customers by cohort and period without double-counting.",
                        "Check denominators, missing dates, and edge cases before interpreting retention.",
                    ],
                ),
            ]
        elif rating is not None and (rating == 3 or (rating >= 4 and early_career)):
            if rating >= 4:
                intermediate_explanation = (
                    f"Your submitted {rating_skill.name} rating ({rating}/5) is self-reported, not a practical "
                    "proficiency test. Because your selected experience is early-career, the plan emphasizes "
                    "applied intermediate work before advanced specializations."
                )
            else:
                intermediate_explanation = (
                    f"Your submitted {rating_skill.name} rating ({rating}/5) is a self-reported starting-level cue."
                )
            result.plan_summary = (
                f"This intermediate SQL plan is tailored to a Data Analyst at {payload.experience} experience level. "
                f"{intermediate_explanation} The modules extend basic queries into subqueries, multi-table analysis, "
                "and window functions."
            )
            result.modules = [
                LearningModule(
                    title="Intermediate SQL: subqueries and common table expressions",
                    skill_focus="SQL",
                    estimated_hours=5,
                    level="Intermediate",
                    project_idea=(
                        "Write subqueries to find customers whose total spend is above the average customer spend, "
                        "then rewrite the logic with a WITH clause. Deliverable: both query versions and their "
                        "result sets. Check: confirm both approaches return the same customer IDs."
                    ),
                    study_topics=[
                        "Use scalar and correlated subqueries in SELECT and WHERE clauses.",
                        "Build reusable query steps with WITH common table expressions.",
                        "Compare subquery and CTE outputs for the same analysis question.",
                        "Check duplicates and NULL behaviour in the result set.",
                    ],
                ),
                LearningModule(
                    title="Intermediate SQL: multi-table joins and conditional aggregation",
                    skill_focus="SQL",
                    estimated_hours=5,
                    level="Intermediate",
                    project_idea=(
                        "Join Orders, Customers, OrderItems, and Products through their key columns. Use CASE WHEN "
                        "with SUM to compare completed and cancelled order values by category. Deliverable: one "
                        "query and a category-level result table. Check: reconcile the totals against separate "
                        "queries filtered to each order status."
                    ),
                    study_topics=[
                        "Choose correct join keys and distinguish one-to-one from one-to-many relationships.",
                        "Combine four related tables without multiplying order values accidentally.",
                        "Use CASE WHEN inside aggregate expressions for conditional metrics.",
                        "Reconcile grouped totals against independently filtered totals.",
                    ],
                ),
                LearningModule(
                    title="Intermediate SQL: ranking and running totals",
                    skill_focus="SQL",
                    estimated_hours=5,
                    level="Intermediate",
                    project_idea=(
                        "Rank products by sales within each category and calculate a running monthly sales total. "
                        "Use ROW_NUMBER or RANK and SUM OVER. Deliverable: a query file with ranked products and "
                        "monthly running totals. Check: verify ranks within each category and compare the final "
                        "running total with the overall sales total."
                    ),
                    study_topics=[
                        "Use SQL window functions with OVER, PARTITION BY, and ORDER BY.",
                        "Apply ROW_NUMBER and RANK to grouped business questions.",
                        "Calculate running totals with SUM OVER.",
                        "Validate window results against GROUP BY summaries.",
                    ],
                ),
            ]

        return result

    def category_for_family(family: str | None):
        if not family:
            return None
        for group_name in ("core", "supporting", "optional"):
            if family in groups[group_name]:
                return group_name
        return None

    focus_fallback_note = ""
    if focus_is_all:
        candidates = [
            item for item in items
            if item["category"] in ("core", "supporting")
            or item["category"] is None
        ]
        if not candidates:
            candidates = [
                {
                    "name": name,
                    "family": family,
                    "category": category_for_family(family) or "core",
                    "rating": None,
                }
                for family, name in ROLE_FOUNDATION_SKILLS.get(role, [])
            ]
    elif items:
        matched = []
        for item in items:
            item_name = " ".join(item["name"].casefold().split())
            item_family = item["family"]
            for term in focus_terms:
                term_family = _skill_family(term)
                if (
                    term == item_name
                    or term in item_name
                    or item_name in term
                    or (term_family is not None and term_family == item_family)
                ):
                    matched.append(item)
                    break
        candidates = matched
        if not candidates:
            candidates = [
                item for item in items
                if item["category"] in ("core", "supporting")
            ] or items
            focus_fallback_note = (
                f" Your requested focus '{payload.focus_area}' did not match a submitted skill. "
                "This plan therefore uses the closest role-relevant skills you did submit. "
                "Add and rate the requested skill to receive a directly targeted plan."
            )
    else:
        if focus_terms:
            candidates = [
                {
                    "name": term.title(),
                    "family": _skill_family(term),
                    "category": category_for_family(_skill_family(term)),
                    "rating": None,
                }
                for term in focus_terms
            ]
        else:
            candidates = [
                {
                    "name": name,
                    "family": family,
                    "category": category_for_family(family) or "core",
                    "rating": None,
                }
                for family, name in ROLE_FOUNDATION_SKILLS.get(role, [])
            ]

    if not candidates:
        return result

    for item in candidates:
        rating = item.get("rating")
        if rating is None:
            item["target"] = None
            item["gap"] = None
        else:
            item["target"] = _experience_target(item["category"], payload.experience)
            item["gap"] = item["target"] - rating

    category_order = {"core": 0, "supporting": 1, "optional": 2, None: 3}
    candidates.sort(key=lambda item: (
        category_order.get(item["category"], 3),
        0 if item["gap"] is not None and item["gap"] > 0 else 1,
        -(item["gap"] or 0),
        item["rating"] if item["rating"] is not None else 0,
        item["name"].casefold(),
    ))

    selected = []
    selected_keys = set()
    for item in candidates:
        family_key = item["family"] or item["name"].casefold()
        if family_key in selected_keys:
            continue
        selected.append(item)
        selected_keys.add(family_key)
        if len(selected) >= 5:
            break

    modules = []
    used_titles = set()
    for item in selected:
        family = item["family"]
        action = ROLE_ACTIONS.get(role, {}).get(family)
        if action:
            title, detail = action
        else:
            title, detail = _skill_action(payload.career, item["name"], family)

        rating = item["rating"]
        level = (
            "Beginner" if rating is None or rating <= 2
            else "Intermediate" if rating == 3
            else "Advanced"
        )
        hours = max(4, 14 - (rating * 2)) if rating is not None else 8
        context = ROLE_SKILL_CONTEXT.get(role, {}).get(
            family, f"practical work in the {payload.career} role"
        )
        topics = ROLE_LEARNING_TOPICS.get(
            family,
            ["Define the task and expected output", "Complete a role-specific practice task",
             "Review the artifact against clear criteria"],
        )
        module_title = title
        modules.append(
            LearningModule(
                title=module_title,
                skill_focus=item["name"],
                estimated_hours=hours,
                level=level,
                project_idea=detail,
                study_topics=topics[:4],
            )
        )
        used_titles.add(module_title.casefold())

    if len(modules) == 2 and len(selected) >= 2:
        capstone_title, capstone_detail = ROLE_PORTFOLIO_PROJECT.get(
            role, (f"a practical {payload.career} case study", "Create a role-specific artifact and document how you checked it.")
        )
        capstone_skills = selected[:2]
        capstone_skill_names = " and ".join(item["name"] for item in capstone_skills)
        capstone_rating = min(
            (item["rating"] for item in capstone_skills if item["rating"] is not None),
            default=None,
        )
        capstone_level = (
            "Beginner" if capstone_rating is None or capstone_rating <= 2
            else "Intermediate" if capstone_rating == 3
            else "Advanced"
        )
        capstone_check = (
            "Check that the artifact uses both selected skills and that each result can be reproduced from the saved inputs."
        )
        modules.append(
            LearningModule(
                title=f"Capstone: {capstone_title}",
                skill_focus=capstone_skill_names,
                estimated_hours=10,
                level=capstone_level,
                project_idea=(
                    f"{capstone_detail} Apply {capstone_skill_names} together. {capstone_check}"
                ),
                study_topics=[
                    f"Use {capstone_skills[0]['name']} to prepare the project inputs.",
                    f"Use {capstone_skills[1]['name']} to analyze or present the result.",
                    "Document one decision and one limitation.",
                    capstone_check,
                ],
            )
        )

    stage_labels = ["Foundation exercise", "Applied role scenario", "Quality review"]
    while len(modules) < 3 and selected:
        item = selected[(len(modules)) % len(selected)]
        title, detail = _skill_action(payload.career, item["name"], item["family"])
        stage = stage_labels[len(modules) % len(stage_labels)]
        module_title = f"{item['name']}: {stage}"
        if module_title.casefold() in used_titles:
            module_title += " — next task"
        rating = item["rating"]
        stage_project = (
            detail if len(modules) == 0
            else f"Repeat the {item['name']} task with a different role-specific dataset or scenario. Compare the new output with your first artifact and explain one difference."
            if len(modules) == 1
            else f"Review your two {item['name']} artifacts. Find one error, edge case, or unsupported conclusion, revise it, and record how you verified the change."
        )
        modules.append(
            LearningModule(
                title=module_title,
                skill_focus=item["name"],
                estimated_hours=max(4, 12 - rating) if rating is not None else 8,
                level=(
                    "Beginner" if rating is None or rating <= 2
                    else "Intermediate" if rating == 3
                    else "Advanced"
                ),
                project_idea=stage_project,
                study_topics=ROLE_LEARNING_TOPICS.get(
                    item["family"],
                    ["Define the task and expected output", "Complete the task", "Check the artifact against clear criteria"],
                )[:4],
            )
        )
        used_titles.add(module_title.casefold())

    target_list = ", ".join(
        f"{item['name']} ({item['rating']}/5)" if item["rating"] is not None else item["name"]
        for item in selected[:3]
    )
    if payload.skills:
        result.plan_summary = (
            f"This {payload.career} learning plan is based on your {payload.experience} experience level "
            f"and submitted self-ratings. It starts with {target_list}; role-critical skills and larger "
            "experience-adjusted gaps are prioritized before supporting skills. Ratings are self-reported, "
            "so use each module's deliverable and quality check to verify progress."
            + focus_fallback_note
        )
    else:
        result.plan_summary = (
            f"This is a starter learning plan for a {payload.experience} learner targeting {payload.career}. "
            f"It begins with {target_list}. No skill ratings were supplied, so these are suggested foundations, "
            "not an assessment of your current ability. Complete the tasks and rate your skills to get a gap-based plan."
        )
        if not focus_is_all:
            result.plan_summary += f" The plan follows your selected focus: {payload.focus_area}."

    result.modules = modules[:5]
    return result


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
        "For each skill, use status Above target when current_rating > target_rating; Meets target when equal; Developing if "
        "the gap is exactly one point; Priority Gap if the gap is two or more points. Optional and unmapped skills must use "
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

    result = _personalize_skill_analyzer(payload, result)

    # A self-rating score is the weighted current skill level on a 5-point
    # scale. Career match is separately calculated against role-specific targets.
    result_data = result.model_dump()
    result_data["job_readiness_score"] = _current_skill_score(
        payload.career, payload.skills
    )
    result_data["gap_analysis"] = _skill_gap_summary(payload, result)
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
    result = _personalize_career_path(payload, result)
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

    skills_lines = (
        "\n".join(f"- {skill.name}: {skill.rating}/5" for skill in payload.skills)
        if payload.skills else "No skill ratings supplied."
    )
    role_lens = _role_guidance(payload.career)
    focus_is_all = payload.focus_area.strip().casefold() in {"all skill gaps", "all", ""}
    if not payload.skills:
        focus_instruction = (
            f"No skill ratings were supplied. Build a foundation-level plan for {payload.career} "
            f"using the requested focus '{payload.focus_area}'. Do not claim that any skill was assessed."
        )
    elif focus_is_all:
        focus_instruction = (
            "Prioritize the candidate's lowest-rated skills that matter most for this target role. "
            "Do not assume any unlisted skill is missing."
        )
    else:
        focus_instruction = (
            f"Keep every module directly within this requested focus: '{payload.focus_area}'. "
            "Match related terms to the closest submitted skill family where appropriate. "
            "If no submitted skill matches, clearly disclose that rather than claiming the topic was assessed."
        )
    prompt = (
        "You are designing a practical, individualized study plan for one learner.\n"
        f"Target role: {payload.career}\n"
        f"Experience level: {payload.experience}\n"
        f"Role-specific assessment lens: {role_lens}\n"
        f"Requested focus area: {payload.focus_area}\n"
        f"Self-rated skills (1=Beginner, 5=Advanced):\n{skills_lines}\n\n"
        f"{focus_instruction}\n"
        "Treat ratings as self-reported. Choose 3-5 modules that address distinct, concrete sub-skills. "
        "Set each module's level from the candidate's rating: low ratings should start with foundations; higher "
        "ratings should move to applied or advanced work. Avoid repeating the same module with a different title.\n\n"
        "When skill ratings are supplied, each module must focus on one submitted skill and use its rating "
        "and experience level to set the difficulty. When no ratings are supplied, create a clearly labelled "
        "foundation plan for the target role and requested focus; do not claim that any skill was assessed. "
        "For each module, provide: a precise title; a named skill or selected focus; realistic hours; a level; "
        "2-4 specific study topics; and a small project with a clear deliverable and acceptance check. "
        "The project must use the target career context and selected skill, not a generic to-do app or generic "
        "portfolio task unless that example genuinely fits the chosen skill.\n\n"
        "The summary must state which submitted skill gaps this plan targets and why they come first. Avoid generic "
        "advice such as 'watch tutorials', 'practice daily', or 'keep learning'. Do not invent the learner's prior "
        "experience, certifications, resources, or completed projects. No motivational filler or unsupported job-market "
        "claims. Make the plan specific enough that the learner can start the first task without guessing."
    )
    result, err_resp = _run_gemini_json(prompt, LearningHubResponse)
    if err_resp is not None:
        return err_resp
    result = _personalize_learning_hub(payload, result)
    return jsonify({"model": GEMINI_MODEL, "result": result.model_dump()})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
