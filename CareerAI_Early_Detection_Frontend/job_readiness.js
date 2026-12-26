(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const STORAGE_KEY = "careerai_state_v1";
  const PROGRESS_KEY = "careerai_job_readiness_v1";
  let extracted = null, questions = [], answers = [], selectedSkills = [];
  let progress = [];
  let evidenceDraft = { summary: "", link: "", checks: {} };
  try { progress = JSON.parse(localStorage.getItem(PROGRESS_KEY) || "[]"); if (!Array.isArray(progress)) progress = []; } catch { progress = []; }
  function saveProgress() { localStorage.setItem(PROGRESS_KEY, JSON.stringify(progress.slice(-30))); renderProgress(); }
  function readProfile() {
    try {
      const s = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
      return { profile: s.profile || {}, skills: Array.isArray(s.skills) ? s.skills : [] };
    } catch { return { profile: {}, skills: [] }; }
  }
  async function post(url, payload) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", "Accept": "application/json" }, body: JSON.stringify(payload) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "Request failed. Please try again.");
    return data;
  }
  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function renderExtraction() {
    const root = $("jrExtraction"); root.hidden = false; root.replaceChildren();
    const title = node("h3", "", "Extracted job requirements"); root.append(title);
    root.append(node("p", "jr-note", extracted.evidence_note));
    [["Must-have skills", extracted.required_skills], ["Preferred / review skills", extracted.preferred_skills]].forEach(([heading, items]) => {
      const group = node("div", "jr-skill-group"); group.append(node("b", "", heading));
      const chips = node("div", "jr-chips");
      if (!items.length) chips.append(node("span", "jr-muted", "No skills identified in this category."));
      items.forEach(skill => {
        const chip = node("label", "jr-chip");
        const check = document.createElement("input"); check.type = "checkbox"; check.value = skill; check.checked = selectedSkills.includes(skill);
        check.addEventListener("change", () => { selectedSkills = [...root.querySelectorAll('input[type="checkbox"]:checked')].map(x => x.value); renderRoadmap(); });
        chip.append(check, document.createTextNode(skill)); chips.append(chip);
      });
      group.append(chips); root.append(group);
    });
    selectedSkills = [...new Set([...extracted.required_skills, ...extracted.preferred_skills])].filter(s => s in {});
    // Select all extracted skills by default; users can deselect any item.
    selectedSkills = [...extracted.required_skills, ...extracted.preferred_skills];
    root.querySelectorAll('input[type="checkbox"]').forEach(x => { x.checked = true; });
    renderRoadmap(); renderQuizIntro();
  }
  const PROJECT_TASKS = {
    "data analysis": "Use a labelled practice dataset. Clean inconsistent values, calculate three measures, make one chart, and write three findings tied to calculations.",
    "python": "Write a small Python cleaning script, handle missing values, export a clean file, then rerun it and compare row counts and summary values.",
    "sql": "Use sample tables to answer one role-relevant question. Save the SQL, explain joins and filters, and reconcile a result with source rows.",
    "excel": "Build a traceable spreadsheet with named source data, formulas, and a summary view. Manually verify two cells and note the source date.",
    "power bi": "Create a dashboard from labelled practice data. Document measure definitions, verify one against the source, and state one limitation.",
    "git": "Put the work in a repository with a clear README, meaningful commits, and reproducible setup instructions.",
    "communication": "Write a one-page brief with the question, method, three evidence-backed findings, one limitation, and next step.",
    "problem solving": "Trace an unexpected result to source rows, test two explanations, and document why the evidence supports your conclusion.",
    "teamwork": "Create a handoff brief with the shared outcome, owners, assumptions, review steps, and how feedback changed the work.",
    "javascript": "Build a small feature that handles normal and invalid input. Include reproducible run instructions and a test case.",
    "react": "Build an accessible interface for one task and show loading, empty, and error states with run instructions.",
    "html/css": "Create a responsive page for the scenario and document a mobile and accessibility check.",
    "testing": "Add tests for a success case and two edge cases, with the exact command and resulting output.",
    "apis": "Build a small validated API integration. Document request, response, and a failure case.",
    "cloud": "Document a small deployment, its access boundaries, and how to verify a healthy service.",
    "cybersecurity": "Write a safe sample incident triage with alert evidence, validation steps, decision, and escalation boundary.",
    "figma": "Prototype one user task with interaction states and note which feedback changed the design.",
    "machine learning": "Evaluate a small model on labelled practice data with a held-out test set, metric rationale, and one limitation.",
    "seo": "Audit a sample page for a target search intent and define a measurable check for the change.",
    "digital marketing": "Plan a small campaign experiment with audience, message, metric, and stop rule. Label sample data as simulated."
  };
  const EVIDENCE_RUBRIC = [
    ["artifact", "I can point to the actual artifact or runnable example."],
    ["reproducible", "Another person can follow my steps to reproduce the result."],
    ["verified", "I checked an output against its source or expected value."],
    ["limitations", "I documented an assumption, limitation, or trade-off."]
  ];
  function renderEvidenceProject(root, chosen) {
    const role = extracted.role_title || readProfile().profile.career || "target role";
    const projectSkills = [...chosen].sort((a,b) => Number(extracted.required_skills.includes(b)) - Number(extracted.required_skills.includes(a))).slice(0,3);
    const card = node("section", "jr-evidence-project");
    card.append(node("span", "step-label", "EVIDENCE PROJECT · FROM THIS JOB DESCRIPTION"));
    card.append(node("h4", "", "Build one proof project for " + role));
    card.append(node("p", "jr-note", "Combines the selected job requirements with your profile. Add an artifact link or describe the work, then self-check it below. This does not independently verify a link or file."));
    const tasks = node("ol", "jr-evidence-tasks");
    projectSkills.forEach(skill => {
      const item = node("li", ""); item.append(node("b", "", skill + (extracted.required_skills.includes(skill) ? " · must-have" : " · preferred/review")));
      item.append(node("p", "", PROJECT_TASKS[skill] || ("Create a role-relevant " + skill + " work sample. State the task, show the result, explain your check, and note one limitation.")));
      tasks.append(item);
    });
    card.append(tasks);
    const summaryLabel = node("label", "jr-label", "What did you build? (at least 20 characters)"); summaryLabel.htmlFor = "jrEvidenceSummary";
    const summary = node("textarea", "jr-textarea"); summary.id = "jrEvidenceSummary"; summary.rows = 3; summary.maxLength = 1200; summary.placeholder = "Describe the artifact and what it demonstrates."; summary.value = evidenceDraft.summary;
    const linkLabel = node("label", "jr-label", "Artifact link (optional)"); linkLabel.htmlFor = "jrEvidenceLink";
    const link = node("input", "jr-input"); link.id = "jrEvidenceLink"; link.type = "url"; link.maxLength = 1000; link.placeholder = "https://…"; link.value = evidenceDraft.link;
    summary.addEventListener("input", () => { evidenceDraft.summary = summary.value; save.disabled = summary.value.trim().length < 20; });
    link.addEventListener("input", () => { evidenceDraft.link = link.value; });
    card.append(summaryLabel, summary, linkLabel, link);
    const rubric = node("fieldset", "jr-evidence-rubric"); rubric.append(node("legend", "", "Evidence checklist"));
    EVIDENCE_RUBRIC.forEach(([key, text]) => {
      const label = node("label", "jr-evidence-check"); const check = document.createElement("input");
      check.type = "checkbox"; check.checked = Boolean(evidenceDraft.checks[key]);
      check.addEventListener("change", () => { evidenceDraft.checks[key] = check.checked; });
      label.append(check, document.createTextNode(text)); rubric.append(label);
    });
    card.append(rubric);
    const save = node("button", "primary-btn", "Record project evidence →"); save.type = "button"; save.disabled = summary.value.trim().length < 20;
    save.addEventListener("click", () => {
      const rawLink = link.value.trim();
      if (rawLink) { try { const url = new URL(rawLink); if (!["http:","https:"].includes(url.protocol)) throw new Error(); } catch { card.append(node("p", "jr-error", "Enter a valid http or https link, or leave it blank.")); return; } }
      const checked = EVIDENCE_RUBRIC.filter(([key]) => evidenceDraft.checks[key]).length;
      const record = { type:"evidence", date:new Date().toISOString(), role, skills:projectSkills, title:"Proof project for " + role, summary:summary.value.trim(), link:rawLink, checks:{...evidenceDraft.checks}, score:checked*25, status:checked>=3 ? "Ready for review" : "Evidence draft" };
      progress.push(record); saveProgress(); evidenceDraft = { summary:"", link:"", checks:{} };
      summary.value = ""; link.value = ""; rubric.querySelectorAll("input").forEach(input => { input.checked = false; });
      card.append(node("p", "jr-evidence-saved", "Recorded as " + record.status + " · " + record.score + "% self-check. This is not an independent skill score."));
      window.dispatchEvent(new CustomEvent("careerai:evidence-updated"));
    });
    card.append(save); root.append(card);
  }
  function renderRoadmap() {
    const root = $("jrRoadmap"); root.replaceChildren();
    if (!extracted) { root.append(node("p", "jr-muted", "Analyze a job description to see prioritized tasks.")); return; }
    const profile = readProfile();
    const owned = new Map(profile.skills.map(s => [String(s.name || "").toLowerCase(), Number(s.rating)]));
    const chosen = selectedSkills.length ? selectedSkills : [...extracted.required_skills, ...extracted.preferred_skills];
    if (!chosen.length) { root.append(node("p", "jr-muted", "No skills were extracted. Review the job description and try again.")); return; }
    const intro = node("p", "jr-note", "Priorities are based on wording in the job description and your saved self-ratings. Unrated or unlisted skills need validation, not an assumed low score.");
    root.append(intro);
    chosen.forEach((skill, i) => {
      const rating = owned.get(skill.toLowerCase());
      const required = extracted.required_skills.includes(skill);
      const status = Number.isFinite(rating) && rating >= 4 ? "Self-rated strength" : Number.isFinite(rating) ? "Practice priority" : "Not rated — validate";
      const card = node("article", "jr-task");
      card.append(node("span", "jr-task-num", String(i + 1).padStart(2, "0")));
      const detail = node("div", "jr-task-copy");
      detail.append(node("b", "", skill), node("p", "", (required ? "Must-have mention" : "Preferred / review mention") + " · " + status));
      const done = document.createElement("input"); done.type = "checkbox"; done.setAttribute("aria-label", "Mark " + skill + " roadmap task complete");
      done.checked = progress.some(p => p.skill === skill && p.done);
      done.addEventListener("change", () => {
        const prior = progress.find(p => p.skill === skill);
        if (prior) prior.done = done.checked; else progress.push({ skill, done: done.checked, date: new Date().toISOString() });
        saveProgress();
      });
      const label = node("label", "jr-done"); label.append(done, document.createTextNode("Done"));
      card.append(detail, label); root.append(card);
    });
    const note = node("p", "jr-note", "Adaptive suggestion: complete one required-skill task first, then retake the practical check below. This roadmap is a transparent rule-based prioritization, not an AI prediction.");
    root.append(note); renderEvidenceProject(root, chosen); renderProgress();
  }
  function renderQuizIntro() {
    const root = $("jrQuiz"); root.replaceChildren();
    const supported = selectedSkills.filter(s => ["python","sql","javascript","react","data analysis","communication","git","html/css","machine learning","power bi","excel","figma","testing","apis","cloud","cybersecurity","seo","digital marketing","project management","problem solving","teamwork"].includes(s));
    root.append(node("p", "jr-note", supported.length ? supported.length + " supported skill(s) available for a short diagnostic." : "No extracted skill currently has a built-in diagnostic question. You can still use the roadmap."));
    const btn = node("button", "primary-btn", "Start practical check →"); btn.type = "button"; btn.disabled = !supported.length;
    btn.addEventListener("click", () => startQuiz(supported)); root.append(btn);
  }
  async function startQuiz(skills) {
    const root = $("jrQuiz"); root.replaceChildren(node("p", "jr-muted", "Preparing questions…"));
    try {
      const data = await post("/api/job-readiness/quiz", { skills: skills.slice(0, 8) });
      questions = data.questions; answers = [];
      root.replaceChildren(node("p", "jr-note", data.note));
      questions.forEach((q, i) => {
        const field = node("fieldset", "jr-question"); field.append(node("legend", "", (i + 1) + ". " + q.skill + ": " + q.question));
        q.options.forEach((option, index) => {
          const label = node("label", "jr-option"); const radio = document.createElement("input");
          radio.type = "radio"; radio.name = "jr-q-" + i; radio.value = String(index);
          radio.addEventListener("change", () => { answers[i] = { skill: q.skill, choice: index }; submit.disabled = answers.filter(Boolean).length !== questions.length; });
          label.append(radio, document.createTextNode(option)); field.append(label);
        });
        root.append(field);
      });
      const submit = node("button", "primary-btn", "Submit answers →"); submit.type = "button"; submit.disabled = true;
      submit.addEventListener("click", () => submitQuiz()); root.append(submit);
    } catch (e) { root.replaceChildren(node("p", "jr-error", e.message)); }
  }
  async function submitQuiz() {
    const root = $("jrQuiz");
    try {
      const result = await post("/api/job-readiness/assess", { answers });
      const card = node("div", "jr-score");
      card.append(node("strong", "", result.score + "%"), node("b", "", result.correct + " of " + result.total + " correct"), node("p", "", result.interpretation));
      result.results.forEach(r => {
        const line = node("p", "jr-note", (r.correct ? "✓ " : "↻ ") + r.skill + " — " + r.explanation); card.append(line);
      });
      root.replaceChildren(card);
      progress.push({ type: "assessment", score: result.score, date: new Date().toISOString(), skills: answers.map(a => a.skill) });
      saveProgress(); 
    } catch (e) { root.append(node("p", "jr-error", e.message)); }
  }
  function renderProgress() {
    const root = $("jrProgress"); if (!root) return; root.replaceChildren();
    const completed = progress.filter(p => p.done).length;
    const checks = progress.filter(p => p.type === "assessment");
    const evidence = progress.filter(p => p.type === "evidence");
    root.append(node("p", "jr-note", completed + " roadmap task(s) marked complete · " + checks.length + " practice check(s) recorded · " + evidence.length + " evidence project(s) recorded."));
    if (!progress.length) root.append(node("p", "jr-muted", "Your completed tasks, practice results, and project evidence will appear here."));
    checks.slice(-5).reverse().forEach(p => root.append(node("div", "jr-progress-row", new Date(p.date).toLocaleDateString() + " · Practice check: " + p.score + "% · " + p.skills.join(", "))));
    evidence.slice(-5).reverse().forEach(p => { const row = node("div", "jr-progress-row jr-evidence-history"); row.append(node("b", "", p.title + " · " + p.status)); row.append(node("p", "", new Date(p.date).toLocaleDateString() + " · Self-check: " + p.score + "% · " + p.skills.join(", "))); if (p.link) row.append(node("p", "", "Artifact link: " + p.link)); root.append(row); });
  }
  $("jrDescription")?.addEventListener("input", e => { $("jrCharCount").textContent = e.target.value.length.toLocaleString() + " / 20,000 characters"; });
  $("jrAnalyzeBtn")?.addEventListener("click", async () => {
    const btn = $("jrAnalyzeBtn"), description = $("jrDescription").value.trim();
    if (description.length < 80) { $("jrExtraction").hidden = false; $("jrExtraction").textContent = "Please paste at least 80 characters of job description."; return; }
    btn.disabled = true; btn.textContent = "Analyzing…";
    try {
      extracted = await post("/api/job-readiness/analyze", { description, role_title: $("jrRole").value.trim() });
      selectedSkills = [...extracted.required_skills, ...extracted.preferred_skills];
      renderExtraction();
    } catch (e) { const root = $("jrExtraction"); root.hidden = false; root.textContent = e.message; }
    finally { btn.disabled = false; btn.textContent = "Analyze requirements →"; }
  });
  renderProgress();

  let compareCount = 2;
  function makeCompareRoleInput(index, prior = {}) {
    const card = node("article", "jr-compare-role");
    card.append(node("span", "step-label", "JOB " + (index + 1)));
    const titleLabel = node("label", "jr-label", "Role or company label (optional)");
    titleLabel.htmlFor = "jrCompareTitle" + index;
    const title = node("input", "jr-input");
    title.id = "jrCompareTitle" + index; title.maxLength = 120;
    title.placeholder = index === 0 ? "e.g. Junior Data Analyst" : "e.g. Graduate Reporting Analyst";
    title.value = prior.title || "";
    const descriptionLabel = node("label", "jr-label", "Paste the job description");
    descriptionLabel.htmlFor = "jrCompareDescription" + index;
    const description = node("textarea", "jr-textarea");
    description.id = "jrCompareDescription" + index; description.rows = 5; description.maxLength = 20000;
    description.placeholder = "Include responsibilities and required or preferred skills…";
    description.value = prior.description || "";
    card.append(titleLabel, title, descriptionLabel, description);
    return card;
  }
  function renderCompareInputs(prior = []) {
    const root = $("jrCompareInputs");
    root.replaceChildren();
    for (let i = 0; i < compareCount; i++) root.append(makeCompareRoleInput(i, prior[i] || {}));
    $("jrAddCompareRole").hidden = compareCount >= 3;
  }
  function normalizeCompareSkill(skill) { return String(skill || "").toLowerCase().trim().replace(/\\s+/g, " "); }
  function renderCompareSkillGroup(parent, heading, skills, profileRatings, evidenceSkills) {
    const group = node("section", "jr-compare-skill-group");
    group.append(node("b", "", heading));
    if (!skills.length) { group.append(node("p", "jr-muted", "No terms were extracted in this group.")); parent.append(group); return; }
    const list = node("div", "jr-compare-skill-list");
    skills.forEach(skill => {
      const item = node("div", "jr-compare-skill");
      item.append(node("strong", "", skill));
      const key = normalizeCompareSkill(skill), rating = profileRatings.get(key);
      let status = Number.isFinite(rating) ? "Profile rating: " + rating + "/5" : "Not rated in profile";
      if (evidenceSkills.has(key)) status += " · Project evidence recorded";
      item.append(node("span", "", status));
      list.append(item);
    });
    group.append(list); parent.append(group);
  }
  function renderComparison(analyses, roleInputs) {
    const root = $("jrCompareResults"); root.hidden = false; root.replaceChildren();
    const profile = readProfile();
    const profileRatings = new Map(profile.skills.map(s => [normalizeCompareSkill(s.name), Number(s.rating)]));
    const evidenceSkills = new Set(progress.filter(p => p && p.type === "evidence").flatMap(p => Array.isArray(p.skills) ? p.skills : []).map(normalizeCompareSkill));
    const perRole = analyses.map((item, i) => ({
      title: item.role_title || roleInputs[i].title || ("Job " + (i + 1)),
      required: Array.isArray(item.required_skills) ? item.required_skills : [],
      preferred: Array.isArray(item.preferred_skills) ? item.preferred_skills : [],
      description: roleInputs[i].description
    }));
    const counts = new Map();
    perRole.forEach((role, i) => {
      const required = new Set(role.required.map(normalizeCompareSkill));
      const all = new Map();
      [...role.required, ...role.preferred].forEach(skill => {
        const key = normalizeCompareSkill(skill);
        if (key && !all.has(key)) all.set(key, skill);
      });
      all.forEach((label, key) => {
        const entry = counts.get(key) || { label, roles: new Set(), requiredCount: 0 };
        entry.roles.add(i);
        if (required.has(key)) entry.requiredCount++;
        counts.set(key, entry);
      });
    });
    const shared = [...counts.values()].filter(item => item.roles.size === perRole.length);
    const commonMustHave = shared.filter(item => item.requiredCount === perRole.length);
    const unique = [...counts.values()].filter(item => item.roles.size === 1);
    const insight = node("div", "jr-compare-insight");
    const insightCopy = node("div", "");
    insightCopy.append(node("span", "step-label", "CROSS-ROLE SIGNAL"));
    insightCopy.append(node("h4", "", shared.length ? shared.length + " skill term(s) appear in every posting" : "No shared skill terms were extracted"));
    insightCopy.append(node("p", "", commonMustHave.length
      ? "Shared must-have across all compared ads: " + commonMustHave.map(x => x.label).join(", ") + "."
      : "Review the role cards below. Skill terms are grouped from each pasted ad; an empty overlap can mean the ads use different wording."));
    insight.append(insightCopy);
    const next = commonMustHave[0] || shared[0];
    if (next) {
      const rating = profileRatings.get(normalizeCompareSkill(next.label));
      insight.append(node("div", "jr-compare-next", "Next evidence step: " + next.label + (Number.isFinite(rating) ? " has a saved self-rating of " + rating + "/5; add a work sample to support it." : " has no saved self-rating; validate it with a work sample.")));
    }
    root.append(insight);
    const uniquePanel = node("section", "jr-compare-unique");
    uniquePanel.append(node("b", "", "Requirements unique to one posting"));
    uniquePanel.append(node("p", "", unique.length ? unique.map(item => item.label + " — " + perRole[[...item.roles][0]].title).join(" · ") : "No one-posting-only skill terms were extracted."));
    root.append(uniquePanel);
    const cards = node("div", "jr-compare-results-grid");
    perRole.forEach((role, i) => {
      const card = node("article", "jr-compare-result-card");
      card.append(node("span", "step-label", "POSTING " + (i + 1)));
      card.append(node("h4", "", role.title));
      const requiredBox = node("div", "jr-compare-group-box");
      renderCompareSkillGroup(requiredBox, "Must-have skills", role.required, profileRatings, evidenceSkills);
      renderCompareSkillGroup(requiredBox, "Preferred / review skills", role.preferred, profileRatings, evidenceSkills);
      card.append(requiredBox);
      const use = node("button", "jr-compare-use", "Build a plan for this role →"); use.type = "button";
      use.addEventListener("click", () => {
        $("jrRole").value = role.title;
        $("jrDescription").value = role.description;
        $("jrCharCount").textContent = role.description.length.toLocaleString() + " / 20,000 characters";
        $("jrAnalyzeBtn").click();
        $("jrRoadmap").scrollIntoView({ behavior: "smooth", block: "start" });
      });
      card.append(use); cards.append(card);
    });
    root.append(cards);
    root.append(node("p", "jr-compare-note", "This comparison reflects only skill terms extracted from the text you pasted, saved profile self-ratings, and project evidence recorded in this browser. It does not verify a person's ability or predict hiring outcomes."));
  }
  renderCompareInputs();
  $("jrAddCompareRole").addEventListener("click", () => {
    const prior = Array.from({length:compareCount}, (_, i) => ({
      title: $("jrCompareTitle" + i).value,
      description: $("jrCompareDescription" + i).value
    }));
    if (compareCount < 3) compareCount++;
    renderCompareInputs(prior);
  });
  $("jrCompareBtn").addEventListener("click", async () => {
    const btn = $("jrCompareBtn"), resultRoot = $("jrCompareResults");
    const roleInputs = Array.from({length:compareCount}, (_, i) => ({
      title: $("jrCompareTitle" + i).value.trim(),
      description: $("jrCompareDescription" + i).value.trim()
    }));
    const invalid = roleInputs.findIndex(item => item.description.length < 80);
    if (invalid >= 0) {
      resultRoot.hidden = false; resultRoot.replaceChildren(node("p", "jr-error", "Add at least 80 characters of job description text to each posting."));
      $("jrCompareDescription" + invalid).focus();
      return;
    }
    btn.disabled = true; btn.textContent = "Comparing postings…";
    resultRoot.hidden = false; resultRoot.replaceChildren(node("p", "jr-muted", "Extracting skill requirements from the pasted job ads…"));
    try {
      const analyses = [];
      for (const role of roleInputs) analyses.push(await post("/api/job-readiness/analyze", { description: role.description, role_title: role.title }));
      renderComparison(analyses, roleInputs);
    } catch (e) {
      resultRoot.replaceChildren(node("p", "jr-error", e.message || "Could not compare these job descriptions. Please try again."));
    } finally { btn.disabled = false; btn.textContent = "Compare job requirements →"; }
  });
})();
