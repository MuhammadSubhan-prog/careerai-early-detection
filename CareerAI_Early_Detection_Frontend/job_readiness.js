(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const STORAGE_KEY = "careerai_state_v1";
  const PROGRESS_KEY = "careerai_job_readiness_v1";
  let extracted = null, questions = [], answers = [], selectedSkills = [];
  let progress = [];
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
      const proofWrap = node("label", "jr-proof");
      proofWrap.append(node("span", "", "Evidence link (optional)"));
      const proof = document.createElement("input");
      proof.type = "url"; proof.placeholder = "https://…";
      proof.setAttribute("aria-label", "Evidence link for " + skill);
      const saved = progress.find(p => p.skill === skill);
      proof.value = saved && saved.evidenceUrl || "";
      proof.addEventListener("change", () => {
        let prior = progress.find(p => p.skill === skill);
        if (!prior) { prior = { skill, done: false, date: new Date().toISOString() }; progress.push(prior); }
        prior.evidenceUrl = proof.value.trim();
        saveProgress();
      });
      proofWrap.append(proof);
      card.append(detail, label, proofWrap); root.append(card);
    });
    const note = node("p", "jr-note", "Adaptive suggestion: complete one required-skill task first, then retake the practical check below. This roadmap is a transparent rule-based prioritization, not an AI prediction.");
    root.append(note); renderProgress();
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
      progress.push({
        type: "assessment",
        score: result.score,
        date: new Date().toISOString(),
        skills: answers.map(a => a.skill),
        results: result.results.map(r => ({ skill: r.skill, correct: Boolean(r.correct) }))
      });
      saveProgress();
    } catch (e) { root.append(node("p", "jr-error", e.message)); }
  }
  function renderProgress() {
    const root = $("jrProgress"); if (!root) return; root.replaceChildren();
    const completed = progress.filter(p => p.done).length;
    const checks = progress.filter(p => p.type === "assessment");
    root.append(node("p", "jr-note", completed + " roadmap task(s) marked complete · " + checks.length + " practical check(s) recorded."));
    if (!progress.length) root.append(node("p", "jr-muted", "Your completed tasks and practice results will appear here."));

    const latestBySkill = new Map();
    checks.forEach(check => {
      (Array.isArray(check.results) ? check.results : []).forEach(item => {
        const skill = String(item.skill || "");
        if (!skill) return;
        const previous = latestBySkill.get(skill.toLowerCase());
        const current = { skill, correct: Boolean(item.correct), previous };
        latestBySkill.set(skill.toLowerCase(), current);
      });
    });
    if (latestBySkill.size) {
      root.append(node("h4", "jr-progress-heading", "Skill progress"));
      latestBySkill.forEach(item => {
        const row = node("div", "jr-progress-row jr-skill-progress");
        const resultText = item.correct ? "Latest check: passed" : "Latest check: keep practicing";
        let changeText = "First recorded check";
        if (item.previous) {
          changeText = item.correct === item.previous.correct ? "No change from previous check" :
            item.correct ? "Improved since previous check" : "Needs another practice round";
        }
        row.append(node("b", "jr-progress-skill", item.skill), node("span", "", resultText), node("small", "", changeText));
        latestBySkill.set(item.skill.toLowerCase(), item);
        root.append(row);
      });
    }
    checks.slice(-5).reverse().forEach(p => root.append(node("div", "jr-progress-row", new Date(p.date).toLocaleDateString() + " · Practice result: " + p.score + "% · " + p.skills.join(", "))));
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
})();
