const DEFAULT_SKILLS = [
  "Communication",
  "Problem solving",
  "Python / Programming",
  "Data analysis",
  "Teamwork",
  "Digital literacy",
];

const TAB_TITLES = {
  overview: "Overview",
  "early-detection": "Early Detection",
  "skill-analyzer": "Skill Analyzer",
  "career-path": "Career Path",
  "learning-hub": "Learning Hub",
  "job-readiness": "Job Readiness",
};

const STORAGE_KEY = "careerai_state_v1";

function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        const savedHistory = Array.isArray(parsed.history) ? parsed.history : [];
        const savedSkills =
          Array.isArray(parsed.skills) && parsed.skills.length
            ? parsed.skills
            : DEFAULT_SKILLS.map((name) => ({ name, rating: null }));

        const untouchedDefaultRatings =
          savedHistory.length === 0 &&
          savedSkills.length === DEFAULT_SKILLS.length &&
          DEFAULT_SKILLS.every((name) => {
            const skill = savedSkills.find((item) => item.name === name);
            return skill && Number(skill.rating) === 3;
          });

        const normalizedSkills = savedSkills.map((skill) => ({
          ...skill,
          rating: untouchedDefaultRatings
            ? null
            : Number.isInteger(Number(skill.rating)) &&
                Number(skill.rating) >= 1 &&
                Number(skill.rating) <= 5
              ? Number(skill.rating)
              : null,
        }));

        return {
          profile: parsed.profile || {
            education: "",
            field: "",
            career: "",
            experience: "",
          },
          skills: normalizedSkills,
          history: savedHistory,
          completedModules: Array.isArray(parsed.completedModules)
            ? parsed.completedModules
            : [],
          notifications: Array.isArray(parsed.notifications)
            ? parsed.notifications
            : [],
        };
      }
    }
  } catch {
    // Ignore malformed storage
  }
  return {
    profile: { education: "", field: "", career: "", experience: "" },
    skills: DEFAULT_SKILLS.map((name) => ({ name, rating: null })),
    history: [],
    completedModules: [],
    notifications: [],
  };
}

const state = loadState();

function saveState() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Ignore quota errors
  }
}

/* ---------- Toast & Notifications ---------- */
const toastEl = document.getElementById("toast");
let toastTimer = null;

function showToast(message, isError = false) {
  toastEl.textContent = message;
  toastEl.classList.toggle("error", isError);
  toastEl.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove("show"), 3500);
}

function addNotification(text) {
  const time = new Date().toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
  state.notifications.unshift({ text, time });
  state.notifications = state.notifications.slice(0, 12);
  saveState();
  renderNotifications();
}

function renderNotifications() {
  const listEl = document.getElementById("notifList");
  const dotEl = document.getElementById("notifDot");
  dotEl.hidden = state.notifications.length === 0;
  listEl.innerHTML = "";

  if (state.notifications.length === 0) {
    const empty = document.createElement("p");
    empty.className = "notif-empty";
    empty.textContent = "No recent activity yet.";
    listEl.appendChild(empty);
    return;
  }

  state.notifications.forEach((n) => {
    const item = document.createElement("div");
    item.className = "notif-item";
    item.appendChild(document.createTextNode(n.text));
    const small = document.createElement("small");
    small.textContent = n.time;
    item.appendChild(small);
    listEl.appendChild(item);
  });
}

/* ---------- Health Check ---------- */
async function checkAiHealth() {
  const statusEl = document.getElementById("aiStatus");
  if (!statusEl) return;

  try {
    const res = await fetch("/api/health");
    if (!res.ok) throw new Error("Health check failed");
    const data = await res.json();

    statusEl.textContent = "";
    statusEl.appendChild(document.createElement("i"));

    if (data.ai_configured) {
      statusEl.classList.remove("offline");
      statusEl.appendChild(document.createTextNode(" AI system online"));
    } else {
      statusEl.classList.add("offline");
      statusEl.appendChild(document.createTextNode(" API key not configured"));
    }
  } catch {
    statusEl.textContent = "";
    statusEl.appendChild(document.createElement("i"));
    statusEl.classList.add("offline");
    statusEl.appendChild(document.createTextNode(" Backend offline"));
  }
}

/* ---------- Animated Sidebar Indicator ---------- */
const sidebarNav = document.getElementById("sidebarNav");
let navIndicator = null;

function updateNavIndicator(tabId) {
  if (!sidebarNav) return;
  if (!navIndicator) {
    navIndicator = document.createElement("span");
    navIndicator.className = "careerai-nav-indicator";
    navIndicator.setAttribute("aria-hidden", "true");
    sidebarNav.appendChild(navIndicator);
  }
  const activeLink = sidebarNav.querySelector(`.nav-item[data-tab="${tabId}"]`);
  if (!activeLink) {
    navIndicator.style.opacity = "0";
    return;
  }
  navIndicator.style.opacity = "1";
  navIndicator.style.transform = `translateY(${activeLink.offsetTop + (activeLink.offsetHeight - 22) / 2}px)`;
}

/* ---------- Tab Routing ---------- */
function switchTab(tabId) {
  if (!TAB_TITLES[tabId]) return;

  document.querySelectorAll(".tab-view").forEach((view) => {
    const active = view.id === `view-${tabId}`;
    view.hidden = !active;
    view.classList.toggle("active", active);
  });

  document.querySelectorAll("#sidebarNav .nav-item").forEach((link) => {
    link.classList.toggle("active", link.dataset.tab === tabId);
  });

  updateNavIndicator(tabId);
  document.getElementById("crumbTitle").textContent = TAB_TITLES[tabId];
  document.getElementById("sidebar").classList.remove("open");

  if (tabId === "overview") renderOverview();
  if (tabId === "early-detection") renderEarlyDetectionSkills();
  if (tabId === "skill-analyzer") renderSkillBars();
  if (window.location.hash !== `#${tabId}`) {
    history.replaceState(null, "", `#${tabId}`);
  }
}

document.querySelectorAll("#sidebarNav .nav-item").forEach((link) => {
  link.addEventListener("click", (e) => {
    e.preventDefault();
    switchTab(link.dataset.tab);
  });
});

document.addEventListener("click", (e) => {
  const trigger = e.target.closest("[data-go-tab]");
  if (trigger) {
    switchTab(trigger.dataset.goTab);
  }
});

/* ---------- Helpers ---------- */
function setMetricWithSuffix(el, value, suffix) {
  el.textContent = "";
  el.appendChild(document.createTextNode(String(value)));
  if (suffix) {
    const small = document.createElement("small");
    small.textContent = suffix;
    el.appendChild(small);
  }
}

async function postJson(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Accept": "application/json"
    },
    body: JSON.stringify(payload),
  });

  const responseText = await res.text();
  let data;

  try {
    data = JSON.parse(responseText);
  } catch (error) {
    console.error("Server returned HTML instead of JSON:", {
      url: url,
      status: res.status,
      response: responseText.substring(0, 1000)
    });

    throw new Error(
      `Server returned an unexpected response (HTTP ${res.status}). Please check server logs.`
    );
  }

  if (!res.ok) {
    throw new Error(
      data.error || `Request failed (HTTP ${res.status})`
    );
  }

  return data;
}

function syncProfileToOtherTabs() {
  const { education, field, career, experience } = state.profile;
  if (career) {
    document.getElementById("saCareer").value = career;
    document.getElementById("cpCareer").value = career;
    document.getElementById("lhCareer").value = career;
  }
  if (experience) {
    document.getElementById("saExperience").value = experience;
    document.getElementById("cpExperience").value = experience;
    document.getElementById("lhExperience").value = experience;
  }
  if (education) {
    document.getElementById("cpEducation").value = education;
  }
  if (field) {
    document.getElementById("cpField").value = field;
  }
}

/* ---------- Early Detection ---------- */
const skillInputs = document.getElementById("skillInputs");

function renderEarlyDetectionSkills() {
  skillInputs.innerHTML = "";

  state.skills.forEach((skill, index) => {
    const row = document.createElement("div");
    row.className = "skill-row";

    const label = document.createElement("label");
    label.textContent = skill.name;

    const controls = document.createElement("div");
    controls.className = "early-skill-controls";

    const select = document.createElement("select");
    select.setAttribute("aria-label", `${skill.name} rating`);

    const hasRating =
      Number.isInteger(Number(skill.rating)) &&
      Number(skill.rating) >= 1 &&
      Number(skill.rating) <= 5;

    [
      ["", "Choose level"],
      ["1", "1 · Beginner"],
      ["2", "2 · Basic"],
      ["3", "3 · Intermediate"],
      ["4", "4 · Skilled"],
      ["5", "5 · Advanced"],
    ].forEach(([value, text]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = text;
      if (value === (hasRating ? String(skill.rating) : "")) {
        option.selected = true;
      }
      select.appendChild(option);
    });

    select.addEventListener("change", () => {
      state.skills[index].rating = select.value ? Number(select.value) : null;
      saveState();
    });

    const removeButton = document.createElement("button");
    removeButton.type = "button";
    removeButton.className = "early-remove-skill-btn";
    removeButton.textContent = "×";
    removeButton.title = `Remove ${skill.name}`;
    removeButton.setAttribute("aria-label", `Remove ${skill.name}`);
    removeButton.addEventListener("click", () => {
      state.skills = state.skills.filter((_, skillIndex) => skillIndex !== index);
      saveState();
      renderEarlyDetectionSkills();
      showToast(`Removed "${skill.name}" from your skills.`);
    });

    controls.append(select, removeButton);
    row.append(label, controls);
    skillInputs.appendChild(row);
  });

  if (state.skills.length === 0) {
    const empty = document.createElement("p");
    empty.className = "early-skills-empty";
    empty.textContent = "No skills added yet. Add a skill below to continue.";
    skillInputs.appendChild(empty);
  }
}

document.getElementById("addEarlySkillBtn").addEventListener("click", () => {
  const input = document.getElementById("earlyCustomSkillName");
  const name = input.value.trim();

  if (!name) {
    showToast("Enter a skill name first.", true);
    input.focus();
    return;
  }
  if (state.skills.length >= 20) {
    showToast("You can assess up to 20 skills at a time.", true);
    return;
  }
  if (state.skills.some((skill) => skill.name.toLowerCase() === name.toLowerCase())) {
    showToast("This skill is already in your list.", true);
    input.focus();
    return;
  }

  state.skills.push({ name, rating: null });
  input.value = "";
  saveState();
  renderEarlyDetectionSkills();
  showToast(`Added "${name}". Choose its current level.`);
});

function renderEarlyDetectionResult(analysis, skillsAssessed, labelTime = "Just now") {
  setMetricWithSuffix(
    document.getElementById("readinessScore"),
    analysis.readiness_score,
    "/100"
  );
  setMetricWithSuffix(
    document.getElementById("skillsCount"),
    skillsAssessed,
    " skills"
  );
  document.getElementById("gapsCount").textContent = String(
    analysis.skills_to_improve_count
  );
  setMetricWithSuffix(
    document.getElementById("matchScore"),
    analysis.career_match_percent,
    "%"
  );

  document.getElementById("lastUpdated").textContent = labelTime;
  document.getElementById("snapshotPill").textContent = "ASSESSMENT SUMMARY";

  const summaryEl = document.getElementById("aiSummary");
  summaryEl.textContent = analysis.summary;
  summaryEl.hidden = false;

  const alertsEl = document.getElementById("alerts");
  alertsEl.innerHTML = "";
  const warnings = analysis.early_warnings || [];
  if (warnings.length === 0) {
    alertsEl.className = "empty-state";
    const icon = document.createElement("div");
    icon.className = "empty-illustration";
    icon.textContent = "✓";
    const title = document.createElement("b");
    title.textContent = "No critical skill gaps flagged";
    const desc = document.createElement("p");
    desc.textContent =
      "Keep building real-world projects and reassess as your target role evolves.";
    alertsEl.append(icon, title, desc);
  } else {
    alertsEl.className = "";
    warnings.forEach((item) => {
      const row = document.createElement("div");
      row.className = "alert-row";
      const dot = document.createElement("span");
      const sev = ["high", "medium", "low"].includes(item.severity)
        ? item.severity
        : "medium";
      dot.className = `alert-dot ${sev}`;
      const body = document.createElement("div");
      const title = document.createElement("b");
      title.textContent = item.title;
      const detail = document.createElement("small");
      detail.textContent = item.detail;
      body.append(title, detail);
      row.append(dot, body);
      alertsEl.appendChild(row);
    });
  }

  const recEl = document.getElementById("recommendations");
  recEl.innerHTML = "";
  (analysis.recommendations || []).forEach((item, idx) => {
    const row = document.createElement("div");
    row.className = "recommend-item";
    const num = document.createElement("span");
    num.className = "rec-number";
    num.textContent = `0${idx + 1}`;
    const body = document.createElement("div");
    const title = document.createElement("b");
    title.textContent = item.title;
    const detail = document.createElement("small");
    detail.textContent = item.detail;
    const arrow = document.createElement("span");
    arrow.className = "rec-arrow";
    arrow.textContent = "→";
    body.append(title, detail);
    row.append(num, body, arrow);
    recEl.appendChild(row);
  });
}

document.getElementById("startBtn").addEventListener("click", () => {
  document
    .getElementById("assessment")
    .scrollIntoView({ behavior: "smooth", block: "start" });
  document.getElementById("education").focus({ preventScroll: true });
});

document.getElementById("careerForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const education = document.getElementById("education").value;
  const field = document.getElementById("field").value.trim();
  const career = document.getElementById("career").value;
  const experience = document.getElementById("experience").value;
  if (!education || !field || !career || !experience) return;

  const assessedSkills = state.skills.map((skill) => ({
    name: skill.name.trim(),
    rating: Number(skill.rating),
  }));

  if (assessedSkills.length === 0) {
    showToast("Add at least one skill before running Early Detection.", true);
    return;
  }
  if (assessedSkills.length > 20) {
    showToast("You can assess up to 20 skills at a time.", true);
    return;
  }
  if (assessedSkills.some((skill) => !Number.isInteger(skill.rating) || skill.rating < 1 || skill.rating > 5)) {
    showToast("Please choose your current level for every skill first.", true);
    return;
  }

  state.profile = { education, field, career, experience };
  state.skills = assessedSkills;
  syncProfileToOtherTabs();

  const analyzeBtn = document.getElementById("analyzeBtn");
  const originalHtml = analyzeBtn.innerHTML;
  analyzeBtn.disabled = true;
  analyzeBtn.textContent = "Analyzing your profile...";

  try {
    const data = await postJson("/api/analyze", {
      education,
      field,
      career,
      experience,
      skills: assessedSkills,
    });
    renderEarlyDetectionResult(data.analysis, data.skills_assessed, "Just now");
    state.history.unshift({
      timestamp: new Date().toLocaleString(),
      profile: { ...state.profile },
      skills: assessedSkills,
      analysis: data.analysis,
    });
    state.history = state.history.slice(0, 10);
    saveState();
    addNotification(`Early Detection completed for ${career}`);
    showToast("Your career assessment is ready.");
    document
      .querySelector("#view-early-detection .metrics")
      .scrollIntoView({ behavior: "smooth", block: "center" });
  } catch (err) {
    showToast(err.message || "Error running analysis.", true);
  } finally {
    analyzeBtn.disabled = false;
    analyzeBtn.innerHTML = originalHtml;
  }
});

/* ---------- Overview Tab ---------- */
function renderOverview() {
  const latest = state.history[0] || null;
  const readiness = latest ? Math.max(0, Math.min(100, Number(latest.analysis.readiness_score) || 0)) : 0;
  const readinessEl = document.getElementById("ovReadiness");
  const matchEl = document.getElementById("ovMatch");
  if (latest) {
    setMetricWithSuffix(readinessEl, latest.analysis.readiness_score, "/100");
    setMetricWithSuffix(matchEl, latest.analysis.career_match_percent, "%");
    document.getElementById("ovGoalFoot").textContent = `Goal: ${latest.profile.career || "Not set"}`;
    document.getElementById("ovReadinessCaption").textContent = `Latest assessment for ${latest.profile.career || "your target career"}.`;
    document.getElementById("ovRingValue").textContent = `${readiness}%`;
  } else {
    readinessEl.innerHTML = '—<small>/100</small>';
    matchEl.innerHTML = '—<small>%</small>';
    document.getElementById("ovGoalFoot").textContent = "Complete an assessment to see your score";
    document.getElementById("ovReadinessCaption").textContent = "Your latest assessment score will appear here.";
    document.getElementById("ovRingValue").textContent = "—";
  }
  document.getElementById("ovReadinessRing").style.setProperty("--readiness", readiness);
  document.getElementById("ovTargetCareer").textContent = latest?.profile?.career || state.profile?.career || "Not set";
  document.getElementById("ovAssessmentCount").textContent = `${state.history.length} completed`;
  document.getElementById("ovModuleCount").textContent = `${state.completedModules.length} completed`;
  document.getElementById("ovRuns").textContent = String(state.history.length);
  setMetricWithSuffix(document.getElementById("ovLearning"), state.completedModules.length, " done");
  let evidenceProjects = [];
  try {
    const jobProgress = JSON.parse(localStorage.getItem("careerai_job_readiness_v1") || "[]");
    evidenceProjects = Array.isArray(jobProgress) ? jobProgress.filter((item) => item && item.type === "evidence") : [];
  } catch { evidenceProjects = []; }
  const evidenceMetric = document.getElementById("ovEvidence");
  if (evidenceMetric) evidenceMetric.textContent = String(evidenceProjects.length);

  const profileComplete = Boolean(state.profile?.education && state.profile?.field && state.profile?.career && state.profile?.experience);
  document.getElementById("ovJourneyProfile").classList.toggle("is-complete", profileComplete);
  document.getElementById("ovJourneyAssessment").classList.toggle("is-complete", state.history.length > 0);

  const histEl = document.getElementById("historyList");
  histEl.innerHTML = "";
  if (!state.history.length) {
    histEl.className = "empty-state";
    const icon = document.createElement("div"); icon.className = "empty-illustration"; icon.textContent = "◉";
    const title = document.createElement("b"); title.textContent = "No saved assessments yet";
    const desc = document.createElement("p"); desc.textContent = "Complete an Early Detection assessment to see your history and personalized insights here.";
    histEl.append(icon, title, desc);
    return;
  }
  histEl.className = "overview-history-list";
  state.history.forEach((entry) => {
    const row = document.createElement("div"); row.className = "history-row";
    const info = document.createElement("div"); const title = document.createElement("b");
    title.textContent = `${entry.profile.career} · ${entry.analysis.readiness_score}/100`;
    const meta = document.createElement("small"); meta.textContent = `${entry.profile.education} (${entry.profile.field}) · ${entry.timestamp}`;
    info.append(title, meta);
    const btn = document.createElement("button"); btn.type = "button"; btn.className = "secondary-btn"; btn.textContent = "View";
    btn.addEventListener("click", () => {
      state.profile = { ...entry.profile };
      document.getElementById("education").value = entry.profile.education;
      document.getElementById("field").value = entry.profile.field;
      document.getElementById("career").value = entry.profile.career;
      document.getElementById("experience").value = entry.profile.experience;
      syncProfileToOtherTabs();
      renderEarlyDetectionResult(entry.analysis, entry.skills.length, entry.timestamp);
      switchTab("early-detection");
    });
    row.append(info, btn); histEl.appendChild(row);
  });
}

/* ---------- Skill Analyzer Tab ---------- */
function renderSkillBars() {
  const container = document.getElementById("saSkillBars");
  container.innerHTML = "";

  state.skills.forEach((skill, index) => {
    const item = document.createElement("div");
    item.className = "skill-bar-item";

    const top = document.createElement("div");
    top.className = "skill-bar-top";

    const name = document.createElement("span");
    name.textContent = skill.name;

    const score = document.createElement("span");
    const hasRating =
      Number.isInteger(Number(skill.rating)) &&
      Number(skill.rating) >= 1 &&
      Number(skill.rating) <= 5;
    score.textContent = hasRating ? `${skill.rating}/5` : "Not rated";

    top.append(name, score);

    const select = document.createElement("select");
    select.className = "skill-rating-select";
    select.setAttribute("aria-label", `Your current ${skill.name} skill level`);

    [
      ["", "Choose your level"],
      ["1", "1 · Beginner"],
      ["2", "2 · Basic"],
      ["3", "3 · Intermediate"],
      ["4", "4 · Skilled"],
      ["5", "5 · Advanced"],
    ].forEach(([value, label]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      if (value === (hasRating ? String(skill.rating) : "")) {
        option.selected = true;
      }
      select.appendChild(option);
    });

    const track = document.createElement("div");
    track.className = "skill-bar-track";
    const fill = document.createElement("div");
    fill.className = "skill-bar-fill";
    fill.style.width = hasRating ? `${(skill.rating / 5) * 100}%` : "0%";
    track.appendChild(fill);

    const removeButton = document.createElement("button");
    removeButton.type = "button";
    removeButton.className = "remove-benchmark-btn";
    removeButton.textContent = "× Remove";
    removeButton.setAttribute("aria-label", `Remove ${skill.name} from Skill Analyzer`);
    removeButton.addEventListener("click", () => {
      state.skills = state.skills.filter((_, skillIndex) => skillIndex !== index);
      saveState();
      renderSkillBars();

      // Previous results no longer represent the current selected benchmark list.
      const summary = document.getElementById("saSummary");
      summary.hidden = true;
      summary.textContent = "";
      const results = document.getElementById("saResults");
      results.className = "empty-state";
      results.innerHTML = "";
      const icon = document.createElement("div");
      icon.className = "empty-illustration";
      icon.textContent = "⌁";
      const title = document.createElement("b");
      title.textContent = "Benchmark list updated";
      const description = document.createElement("p");
      description.textContent = "Run the skill benchmark again to analyze your updated skill list.";
      results.append(icon, title, description);

      showToast(`Removed "${skill.name}" from Skill Analyzer.`);
    });

    select.addEventListener("change", () => {
      skill.rating = select.value ? Number(select.value) : null;
      const selected = Number.isInteger(skill.rating) && skill.rating >= 1 && skill.rating <= 5;
      score.textContent = selected ? `${skill.rating}/5` : "Not rated";
      fill.style.width = selected ? `${(skill.rating / 5) * 100}%` : "0%";

      const earlyDetectionIndex = DEFAULT_SKILLS.indexOf(skill.name);
      if (earlyDetectionIndex !== -1) {
        const earlyDetectionSelect = document.getElementById(`skill${earlyDetectionIndex}`);
        if (earlyDetectionSelect) {
          earlyDetectionSelect.value = selected ? String(skill.rating) : "";
        }
      }

      saveState();
    });

    item.append(top, select, track, removeButton);
    container.appendChild(item);
  });

  if (state.skills.length === 0) {
    const empty = document.createElement("p");
    empty.className = "skills-empty-note";
    empty.textContent = "No benchmarks selected. Add a skill above to begin.";
    container.appendChild(empty);
  }
}

document.getElementById("addCustomSkillBtn").addEventListener("click", () => {
  const input = document.getElementById("customSkillName");
  const name = input.value.trim();
  const selectedRating = document.getElementById("customSkillRating").value;
  const rating = Number(selectedRating);
  if (!name) {
    showToast("Enter a skill name first.", true);
    return;
  }
  if (!selectedRating || !Number.isInteger(rating) || rating < 1 || rating > 5) {
    showToast("Choose your current level for this skill.", true);
    return;
  }

  const existing = state.skills.find(
    (s) => s.name.toLowerCase() === name.toLowerCase()
  );
  if (existing) {
    existing.rating = rating;
  } else {
    state.skills.push({ name, rating });
  }
  input.value = "";
  document.getElementById("customSkillRating").value = "";
  saveState();
  renderSkillBars();
  showToast(`Added "${name}" (${rating}/5) to your skill profile.`);
});

document
  .getElementById("skillAnalyzerForm")
  .addEventListener("submit", async (e) => {
    e.preventDefault();
    const career = document.getElementById("saCareer").value;
    const experience = document.getElementById("saExperience").value;
    const btn = document.getElementById("runSkillAnalyzerBtn");
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = "Benchmarking skills...";

    if (state.skills.length === 0) {
      btn.disabled = false;
      btn.innerHTML = orig;
      showToast("Add at least one skill benchmark before running the analysis.", true);
      return;
    }

    const unratedSkills = state.skills.filter(
      (skill) =>
        !Number.isInteger(Number(skill.rating)) ||
        Number(skill.rating) < 1 ||
        Number(skill.rating) > 5
    );
    if (unratedSkills.length) {
      btn.disabled = false;
      btn.innerHTML = orig;
      showToast(
        `Please choose your current level for: ${unratedSkills.map((skill) => skill.name).join(", ")}.`,
        true
      );
      return;
    }

    try {
      const data = await postJson("/api/skill-analyzer", {
        career,
        experience,
        skills: state.skills,
      });
      const res = data.result;
      const sumEl = document.getElementById("saSummary");
      sumEl.textContent = res.overall_fit;
      sumEl.hidden = false;

      const out = document.getElementById("saResults");
      out.className = "";
      out.innerHTML = "";
      // CareerAI differentiator: readiness score, prioritized gaps, and actionable learning roadmaps.
      const scoreGrid = document.createElement("div");
      scoreGrid.className = "gap-score-grid";
      [
        ["Self-rated skill score", res.job_readiness_score, "/100"],
        ["Career match", res.career_match_percent, "%"],
        ["Priority gaps", (res.priority_gaps || []).length, ""],
      ].forEach(([label, value, suffix]) => {
        const card = document.createElement("div");
        card.className = "gap-score-card";
        const caption = document.createElement("small");
        caption.textContent = label;
        const metric = document.createElement("strong");
        metric.textContent = `${value}${suffix}`;
        card.append(caption, metric);
        scoreGrid.appendChild(card);
      });
      out.appendChild(scoreGrid);

      const scoreNote = document.createElement("p");
      scoreNote.className = "score-note";
      scoreNote.textContent =
        "Weighted score from your self-reported ratings for role-relevant skills; it is not a practical exam or validated hiring-readiness test.";
      out.appendChild(scoreNote);

      // Transparent summary uses submitted skills with curated role mappings only.
      const gap = res.gap_analysis || {};
      const gapCard = document.createElement("section");
      gapCard.className = "smart-gap-summary";
      const gapHeader = document.createElement("div");
      gapHeader.className = "smart-gap-header";
      const gapTitle = document.createElement("div");
      const gapEyebrow = document.createElement("small");
      gapEyebrow.textContent = "ROLE-WEIGHTED GAP SNAPSHOT";
      const gapHeading = document.createElement("h4");
      gapHeading.textContent = "Where to focus next";
      gapTitle.append(gapEyebrow, gapHeading);
      const gapValue = document.createElement("strong");
      gapValue.className = "smart-gap-value";
      gapValue.textContent =
        gap.weighted_gap_percent === null || gap.weighted_gap_percent === undefined
          ? "—"
          : `${gap.weighted_gap_percent}%`;
      gapHeader.append(gapTitle, gapValue);
      gapCard.appendChild(gapHeader);

      const gapStats = document.createElement("div");
      gapStats.className = "smart-gap-stats";
      [
        ["Core skills", gap.core_skills ?? 0],
        ["Supporting", gap.supporting_skills ?? 0],
        ["At target", gap.skills_at_target ?? 0],
        ["Developing", gap.developing_skills ?? 0],
        ["Priority gaps", gap.priority_gap_skills ?? 0],
      ].forEach(([label, value]) => {
        const stat = document.createElement("div");
        const number = document.createElement("b");
        number.textContent = value;
        const caption = document.createElement("small");
        caption.textContent = label;
        stat.append(number, caption);
        gapStats.appendChild(stat);
      });
      gapCard.appendChild(gapStats);

      const gapNote = document.createElement("p");
      gapNote.className = "smart-gap-note";
      gapNote.textContent = gap.method_note || "Gap summary is based on the skills you submitted.";
      gapCard.appendChild(gapNote);
      out.appendChild(gapCard);

      const addInsightSection = (headingText, items, kind) => {
        const section = document.createElement("section");
        section.className = `gap-insight-section ${kind}`;
        const heading = document.createElement("h4");
        heading.textContent = headingText;
        section.appendChild(heading);
        const list = document.createElement("ul");
        (items || []).forEach((item) => {
          const li = document.createElement("li");
          if (typeof item === "string") {
            li.textContent = item;
          } else {
            const title = document.createElement("b");
            title.textContent = `${item.skill} · ${item.priority} priority`;
            const details = document.createElement("span");
            details.textContent =
              `Current: ${item.current_rating}/5 · Target: ${item.target_rating}/5 — ${item.reason}`;
            li.append(title, details);
          }
          list.appendChild(li);
        });
        section.appendChild(list);
        out.appendChild(section);
      };

      addInsightSection("Skills meeting current targets", res.strengths, "gap-strengths");
      addInsightSection("Skills to improve first", res.priority_gaps, "gap-priorities");
      addInsightSection("Your 30-day action plan", res.roadmap_30_days, "gap-roadmap");
      addInsightSection("Your 60-day growth plan", res.roadmap_60_days, "gap-roadmap");

      let savedEvidence = [];
      try {
        const jobProgress = JSON.parse(localStorage.getItem("careerai_job_readiness_v1") || "[]");
        savedEvidence = Array.isArray(jobProgress) ? jobProgress.filter((item) => item && item.type === "evidence") : [];
      } catch { savedEvidence = []; }
      res.benchmarks.forEach((b) => {
        const row = document.createElement("div");
        row.className = "benchmark-row";

        const top = document.createElement("div");
        top.className = "benchmark-top";
        const title = document.createElement("b");
        title.textContent = b.skill;
        const badge = document.createElement("span");
        const cls =
          b.status === "Above target"
            ? "strong"
            : b.status === "Meets target"
              ? "meets"
              : b.status === "Developing"
                ? "developing"
                : b.status === "Priority Gap"
                  ? "gap"
                  : b.status === "Optional"
                    ? "optional"
                    : "unmapped";
        badge.className = `badge ${cls}`;
        badge.textContent = b.status;
        top.append(title, badge);

        const meta = document.createElement("div");
        meta.className = "benchmark-meta";
        meta.textContent = `Current: ${b.current_rating}/5 · Target: ${b.target_rating}/5`;

        const advice = document.createElement("div");
        advice.className = "benchmark-advice";
        advice.textContent = b.advice;
        const matchedEvidence = savedEvidence.filter((item) =>
          Array.isArray(item.skills) && item.skills.some((skill) => String(skill).toLowerCase() === String(b.skill).toLowerCase())
        ).sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")))[0];
        const evidenceNote = document.createElement("div");
        evidenceNote.className = "benchmark-evidence";
        evidenceNote.textContent = matchedEvidence
          ? "Job Readiness evidence: " + matchedEvidence.status + " · " + matchedEvidence.score + "% self-check. This is not independently verified."
          : "Job Readiness evidence: no project recorded yet.";

        row.append(top, meta, advice, evidenceNote);
        out.appendChild(row);
      });
      addNotification(`Skill benchmark updated for ${career}`);
      showToast("Skill benchmark complete.");
    } catch (err) {
      showToast(err.message || "Skill benchmark failed.", true);
    } finally {
      btn.disabled = false;
      btn.innerHTML = orig;
    }
  });

/* ---------- Career Path Tab ---------- */
document
  .getElementById("careerPathForm")
  .addEventListener("submit", async (e) => {
    e.preventDefault();
    const education = document.getElementById("cpEducation").value;
    const field = document.getElementById("cpField").value.trim();
    const career = document.getElementById("cpCareer").value;
    const experience = document.getElementById("cpExperience").value;
    if (!education || !field || !career || !experience) return;

    const btn = document.getElementById("runCareerPathBtn");
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = "Generating roadmap...";

    try {
      const ratedSkills = state.skills
        .filter((skill) =>
          Number.isInteger(Number(skill.rating)) &&
          Number(skill.rating) >= 1 &&
          Number(skill.rating) <= 5
        )
        .map((skill) => ({
          name: skill.name.trim(),
          rating: Number(skill.rating),
        }));

      const data = await postJson("/api/career-path", {
        education,
        field,
        career,
        experience,
        skills: ratedSkills,
      });
      const res = data.result;
      const out = document.getElementById("cpResults");
      out.className = "";
      out.innerHTML = "";

      const summary = document.createElement("div");
      summary.className = "ai-summary";
      summary.textContent = res.positioning_note || "This roadmap is based on the profile and rated skills you provided.";
      out.appendChild(summary);

      const tags = document.createElement("div");
      tags.className = "roadmap-tags";
      (res.next_roles || []).forEach((role) => {
        const chip = document.createElement("span");
        chip.className = "role-chip";
        chip.textContent = role;
        tags.appendChild(chip);
      });
      out.appendChild(tags);

      const roleNote = document.createElement("p");
      roleNote.className = "roadmap-note";
      roleNote.textContent =
        "These are suggested progression options based on your selected experience level, not a guarantee of eligibility or a live vacancy forecast. Review each job description before applying.";
      out.appendChild(roleNote);

      (res.phases || []).filter((p) =>
        p && p.phase && p.duration && p.focus && Array.isArray(p.milestones)
      ).forEach((p) => {
        const card = document.createElement("div");
        card.className = "phase-card";
        const head = document.createElement("div");
        head.className = "phase-head";
        const title = document.createElement("b");
        title.textContent = p.phase;
        const time = document.createElement("span");
        time.className = "phase-time";
        time.textContent = p.duration;
        head.append(title, time);

        const focus = document.createElement("p");
        focus.className = "phase-focus";
        focus.textContent = p.focus;

        const ul = document.createElement("ul");
        ul.className = "phase-list";
        (p.milestones || []).forEach((m) => {
          const li = document.createElement("li");
          li.textContent = m;
          ul.appendChild(li);
        });

        card.append(head, focus, ul);
        out.appendChild(card);
      });
      addNotification(`3-phase roadmap created for ${career}`);
      showToast("Career roadmap is ready.");
    } catch (err) {
      showToast(err.message || "Could not generate roadmap.", true);
    } finally {
      btn.disabled = false;
      btn.innerHTML = orig;
    }
  });

/* ---------- Learning Hub Tab ---------- */
document
  .getElementById("learningHubForm")
  .addEventListener("submit", async (e) => {
    e.preventDefault();
    const career = document.getElementById("lhCareer").value;
    const experience = document.getElementById("lhExperience").value;
    const focusArea =
      document.getElementById("lhFocus").value.trim() || "All skill gaps";

    const btn = document.getElementById("runLearningHubBtn");
    const orig = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = "Building study plan...";

    // Send only skills the learner has actually rated.
    const ratedSkills = state.skills
      .filter((skill) =>
        Number.isInteger(Number(skill.rating)) &&
        Number(skill.rating) >= 1 &&
        Number(skill.rating) <= 5
      )
      .map((skill) => ({
        name: skill.name.trim(),
        rating: Number(skill.rating),
      }));

    try {
      const data = await postJson("/api/learning-hub", {
        career,
        experience,
        focus_area: focusArea,
        skills: ratedSkills,
      });
      const res = data.result;
      const sumEl = document.getElementById("lhSummary");
      sumEl.textContent = res.plan_summary;
      sumEl.hidden = false;

      const grid = document.getElementById("lhModules");
      grid.innerHTML = "";
      (res.modules || []).forEach((mod, index) => {
        const card = document.createElement("article");
        const isDone = state.completedModules.includes(mod.title);
        card.className = `module-card${isDone ? " done" : ""}`;

        const top = document.createElement("div");
        top.className = "module-top";
        const badge = document.createElement("span");
        badge.className = "role-chip";
        badge.textContent = mod.skill_focus;
        const meta = document.createElement("span");
        meta.className = "module-meta";
        meta.textContent = `${mod.level} · ~${mod.estimated_hours}h`;
        top.append(badge, meta);

        const title = document.createElement("h4");
        title.textContent = `${index + 1}. ${mod.title}`;

        const proj = document.createElement("div");
        proj.className = "module-project";
        proj.textContent = `Practical project: ${mod.project_idea}`;

        const topics = document.createElement("div");
        topics.className = "module-topics";
        (mod.study_topics || []).forEach((topic) => {
          const chip = document.createElement("span");
          chip.className = "topic-chip";
          chip.textContent = topic;
          topics.appendChild(chip);
        });

        const checkLabel = document.createElement("label");
        checkLabel.className = "module-check";
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.checked = isDone;
        checkbox.addEventListener("change", () => {
          if (checkbox.checked) {
            if (!state.completedModules.includes(mod.title)) {
              state.completedModules.push(mod.title);
            }
            card.classList.add("done");
          } else {
            state.completedModules = state.completedModules.filter(
              (title) => title !== mod.title
            );
            card.classList.remove("done");
          }
          saveState();
        });
        checkLabel.append(checkbox, document.createTextNode("Mark completed"));

        card.append(top, title, proj, topics, checkLabel);
        grid.appendChild(card);
      });
      addNotification(`Study plan generated for ${career}`);
      showToast("Study plan is ready.");
    } catch (err) {
      showToast(err.message || "Could not build study plan.", true);
    } finally {
      btn.disabled = false;
      btn.innerHTML = orig;
    }
  });

/* ---------- Dialog, Popover & Mobile Menu ---------- */
const guideDialog = document.getElementById("guideDialog");
document
  .getElementById("guideBtn")
  .addEventListener("click", () => guideDialog.showModal());
document
  .getElementById("closeGuideBtn")
  .addEventListener("click", () => guideDialog.close());
guideDialog.addEventListener("click", (e) => {
  if (e.target === guideDialog) guideDialog.close();
});

const notifPopover = document.getElementById("notifPopover");
document.getElementById("notifBtn").addEventListener("click", (e) => {
  e.stopPropagation();
  notifPopover.hidden = !notifPopover.hidden;
});
document.getElementById("clearNotifsBtn").addEventListener("click", () => {
  state.notifications = [];
  saveState();
  renderNotifications();
});
document.addEventListener("click", (e) => {
  if (!notifPopover.hidden && !e.target.closest(".notif-wrap")) {
    notifPopover.hidden = true;
  }
});

document
  .getElementById("menuBtn")
  .addEventListener("click", () =>
    document.getElementById("sidebar").classList.toggle("open")
  );

/* ---------- Initial Hydration ---------- */
if (state.profile.education) {
  document.getElementById("education").value = state.profile.education;
}
if (state.profile.field) {
  document.getElementById("field").value = state.profile.field;
}
if (state.profile.career) {
  document.getElementById("career").value = state.profile.career;
}
if (state.profile.experience) {
  document.getElementById("experience").value = state.profile.experience;
}
syncProfileToOtherTabs();
if (state.history[0]) {
  const latest = state.history[0];
  renderEarlyDetectionResult(
    latest.analysis,
    latest.skills.length,
    latest.timestamp
  );
}
renderNotifications();
checkAiHealth();

updateNavIndicator(document.querySelector("#sidebarNav .nav-item.active")?.dataset.tab || "early-detection");
const initialHash = window.location.hash.replace("#", "");
if (TAB_TITLES[initialHash]) {
  switchTab(initialHash);
}
