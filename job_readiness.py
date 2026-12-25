"""Deterministic job-readiness helpers: JD parsing, adaptive practice and reassessment."""
import re
from flask import Blueprint, jsonify, request

job_readiness_bp = Blueprint("job_readiness", __name__)

SKILLS = {
    "python": ["python", "pandas", "numpy"],
    "sql": ["sql", "mysql", "postgresql", "database querying"],
    "javascript": ["javascript", "typescript", "node.js", "nodejs"],
    "react": ["react", "react.js"],
    "data analysis": ["data analysis", "data analytics", "data cleaning", "exploratory data analysis"],
    "communication": ["communication", "stakeholder communication", "presentation skills"],
    "problem solving": ["problem solving", "analytical thinking", "critical thinking"],
    "teamwork": ["teamwork", "collaboration", "cross-functional"],
    "git": ["git", "github", "version control"],
    "html/css": ["html", "css", "responsive design"],
    "machine learning": ["machine learning", "scikit-learn", "model evaluation"],
    "power bi": ["power bi", "dax"],
    "excel": ["excel", "spreadsheets", "pivot tables"],
    "figma": ["figma", "wireframing", "prototyping"],
    "testing": ["unit testing", "integration testing", "test automation", "pytest"],
    "apis": ["rest api", "restful", "api development", "api integration"],
    "cloud": ["aws", "azure", "gcp", "cloud computing"],
    "cybersecurity": ["cybersecurity", "siem", "incident response", "vulnerability management"],
    "seo": ["seo", "search engine optimization", "keyword research"],
    "digital marketing": ["digital marketing", "campaign management", "paid advertising", "social media marketing"],
    "project management": ["project management", "agile", "scrum", "sprint planning"],
}

QUIZ = {
    "python": [
        ("What does a Python dictionary store?", ["Ordered numeric values only", "Key-value pairs", "Only unique strings", "Compiled machine code"], 1, "A dictionary maps unique keys to values."),
        ("Which construct safely handles a file that should close automatically?", ["open() without a close", "with open(...) as file", "print()", "global"], 1, "The context manager closes the file when the block exits."),
    ],
    "sql": [
        ("Which SQL clause filters grouped aggregate results?", ["WHERE", "ORDER BY", "HAVING", "LIMIT"], 2, "HAVING filters groups after aggregation."),
        ("What does an INNER JOIN return?", ["All rows from the left table", "Only rows with matching join keys", "All possible row pairs", "Only unmatched rows"], 1, "INNER JOIN keeps rows that satisfy the join condition."),
    ],
    "javascript": [
        ("Which declaration creates a block-scoped variable that can be reassigned?", ["const", "let", "var is block-scoped", "static"], 1, "let is block-scoped and can be reassigned."),
        ("What does Array.map() return?", ["The original array only", "A new array of transformed values", "A boolean", "An iterator that changes the source"], 1, "map returns a new array containing callback results."),
    ],
    "react": [
        ("What is the purpose of a React key in a rendered list?", ["Add CSS styling", "Help React identify items between renders", "Encrypt list data", "Trigger a network request"], 1, "Stable keys help React reconcile list items."),
    ],
    "data analysis": [
        ("Why should missing values be examined before analysis?", ["They always mean zero", "They can bias results or affect calculations", "They can be ignored in every dataset", "They increase sample size"], 1, "Missingness can affect validity and interpretation."),
    ],
    "communication": [
        ("A stakeholder gives an ambiguous requirement. What is the best first step?", ["Assume the intended meaning", "Confirm the goal and acceptance criteria", "Start coding immediately", "Ignore the requirement"], 1, "Clarifying requirements reduces rework."),
    ],
    "git": [
        ("Which command creates a new branch and switches to it?", ["git merge", "git switch -c branch-name", "git status", "git log"], 1, "git switch -c creates and checks out a branch."),
    ],
    "html/css": [
        ("Which CSS technique is commonly used for responsive two-dimensional layouts?", ["float only", "CSS Grid", "font-style", "z-index"], 1, "CSS Grid supports row and column layouts."),
    ],
    "machine learning": [
        ("Why keep a test set separate from training data?", ["To increase training size", "To estimate performance on unseen data", "To tune on the test set", "To remove labels"], 1, "A held-out test set estimates generalization."),
    ],
    "power bi": [
        ("What is DAX primarily used for in Power BI?", ["Editing image files", "Creating measures and calculated expressions", "Writing HTML", "Managing Git branches"], 1, "DAX defines calculations such as measures and calculated columns."),
    ],
    "excel": [
        ("What is a PivotTable mainly used for?", ["Writing macros only", "Summarizing and exploring tabular data", "Creating database servers", "Formatting source code"], 1, "PivotTables aggregate and reorganize data for analysis."),
    ],
    "figma": [
        ("What does a clickable prototype help validate?", ["Database indexes", "User flows and interactions", "Server memory", "Search rankings"], 1, "Prototypes let teams test flows before implementation."),
    ],
    "testing": [
        ("What does a unit test usually verify?", ["The entire production system", "A small isolated unit of behaviour", "Only visual branding", "Network bandwidth"], 1, "Unit tests focus on a small component or function."),
    ],
    "apis": [
        ("Which HTTP method is conventionally used to retrieve a resource?", ["POST", "GET", "DELETE", "PATCH"], 1, "GET requests representation of a resource."),
    ],
    "cloud": [
        ("What is the main purpose of cloud IAM?", ["Design web pages", "Control identities and access permissions", "Compress images", "Write SQL queries"], 1, "IAM manages who can access which resources."),
    ],
    "cybersecurity": [
        ("What should an analyst do first when triaging a suspicious alert?", ["Delete all logs", "Validate the alert using available evidence", "Disable every account", "Publish the alert publicly"], 1, "Initial triage validates context and evidence before response."),
    ],
    "seo": [
        ("What does search intent describe?", ["The font used on a page", "The goal behind a search query", "A site's hosting provider", "The number of images"], 1, "Search intent is what the searcher is trying to accomplish."),
    ],
    "digital marketing": [
        ("Which metric measures the share of impressions that resulted in clicks?", ["Bounce rate", "Click-through rate", "Average order value", "Reach"], 1, "CTR is clicks divided by impressions."),
    ],
    "project management": [
        ("What is an acceptance criterion?", ["A team member's job title", "A testable condition for completing a requirement", "A project logo", "A meeting invite"], 1, "Acceptance criteria define verifiable completion conditions."),
    ],
    "problem solving": [
        ("When a defect is reproducible, what is a useful next step?", ["Change unrelated code", "Isolate conditions and trace the cause", "Delete the test", "Assume it fixed itself"], 1, "Reproduction and isolation help locate root causes."),
    ],
    "teamwork": [
        ("A task is blocked by another team. What is the best response?", ["Hide the blocker", "Communicate the dependency and agree on an owner and next step", "Duplicate all work", "Wait indefinitely"], 1, "Visible ownership and coordination help resolve dependencies."),
    ],
}

def _normal(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()

def _found_skills(text):
    lower = text.casefold()
    found = []
    for skill, terms in SKILLS.items():
        if any(re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", lower) for term in terms):
            found.append(skill)
    return found

@job_readiness_bp.post("/api/job-readiness/analyze")
def analyze_job_description():
    body = request.get_json(silent=True) or {}
    description = _normal(body.get("description"))
    if len(description) < 80:
        return jsonify({"error": "Paste a job description with at least 80 characters for a useful analysis."}), 400
    if len(description) > 20000:
        return jsonify({"error": "Job description is too long. Limit it to 20,000 characters."}), 400
    required_text, preferred_text = [], []
    for sentence in re.split(r"(?<=[.!?\n])\s+", description):
        s = sentence.strip()
        if not s:
            continue
        if re.search(r"\b(preferred|nice to have|bonus|ideally|a plus|desirable)\b", s, re.I):
            preferred_text.append(s)
        elif re.search(r"\b(required|must have|essential|minimum|proficient|experience with|strong knowledge)\b", s, re.I):
            required_text.append(s)
    required = set(_found_skills(" ".join(required_text)))
    preferred = set(_found_skills(" ".join(preferred_text))) - required
    all_found = _found_skills(description)
    unclassified = [s for s in all_found if s not in required and s not in preferred]
    # Do not silently call ambiguous mentions mandatory.
    preferred.update(unclassified)
    return jsonify({
        "role_title": _normal(body.get("role_title"))[:120],
        "required_skills": sorted(required),
        "preferred_skills": sorted(preferred),
        "all_skills": all_found,
        "evidence_note": "Skills are extracted from matching terms in the pasted text. Mentions without explicit requirement language are classified as preferred/uncategorized for review.",
        "source_length": len(description),
    })

@job_readiness_bp.post("/api/job-readiness/quiz")
def get_practice_quiz():
    body = request.get_json(silent=True) or {}
    skills = body.get("skills", [])
    if not isinstance(skills, list):
        return jsonify({"error": "Skills must be a list."}), 400
    selected = []
    for skill in skills[:8]:
        key = _normal(skill).casefold()
        if key in QUIZ and QUIZ[key]:
            q = QUIZ[key][0]
            selected.append({"skill": key, "question": q[0], "options": q[1]})
    if not selected:
        return jsonify({"error": "No supported skills selected. Try one of the extracted skills with an available practice question."}), 400
    return jsonify({"questions": selected, "note": "Short diagnostic questions; these indicate knowledge on these items, not complete workplace competence."})

@job_readiness_bp.post("/api/job-readiness/assess")
def assess_practice_quiz():
    body = request.get_json(silent=True) or {}
    answers = body.get("answers", [])
    if not isinstance(answers, list) or not answers or len(answers) > 8:
        return jsonify({"error": "Submit between 1 and 8 answers."}), 400
    results, correct = [], 0
    for item in answers:
        skill = _normal(item.get("skill") if isinstance(item, dict) else "").casefold()
        choice = item.get("choice") if isinstance(item, dict) else None
        bank = QUIZ.get(skill)
        if not bank or not isinstance(choice, int) or isinstance(choice, bool) or choice < 0 or choice > 3:
            return jsonify({"error": "An answer is invalid. Please restart the practice check."}), 400
        q = bank[0]
        is_correct = choice == q[2]
        correct += int(is_correct)
        results.append({"skill": skill, "correct": is_correct, "explanation": q[3]})
    score = round(100 * correct / len(results))
    return jsonify({"score": score, "correct": correct, "total": len(results), "results": results,
                    "interpretation": "Practice-check result only; it is not a validated certification or hiring prediction."})
