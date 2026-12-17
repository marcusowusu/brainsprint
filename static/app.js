const SUBJECT_SUBTITLES = {
  maths: "Numbers, shapes & more",
  english: "Words, reading & grammar",
  science: "Explore how the world works",
  "social-studies": "Ghana, people & places",
  ict: "Computers & digital life",
  rme: "Values, beliefs & community"
};
const QUIZ_SECONDS = 2 * 60;
const state = {
  student: {},
  subject: null,
  questions: [],
  answers: [],
  questionIndex: 0,
  secondsLeft: QUIZ_SECONDS,
  timerId: null,
  submitting: false
};

const screens = {
  home: document.querySelector("#home-screen"),
  quiz: document.querySelector("#quiz-screen"),
  result: document.querySelector("#result-screen")
};
const appError = document.querySelector("#app-error");

function showError(message) {
  appError.textContent = message;
  appError.classList.remove("hidden");
}

function clearError() {
  appError.textContent = "";
  appError.classList.add("hidden");
}

function showScreen(name) {
  Object.entries(screens).forEach(([key, element]) => {
    element.classList.toggle("hidden", key !== name);
  });
  clearError();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function escapeText(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[character]);
}

async function loadSubjects() {
  try {
    const response = await fetch("/api/subjects");
    if (!response.ok) throw new Error("Subjects could not be loaded.");
    const subjects = await response.json();
    const grid = document.querySelector("#subject-grid");
    grid.replaceChildren();
    subjects.forEach((subject) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "subject-button";
      button.innerHTML = `
        <span class="subject-icon subject-${escapeText(subject.color)}">${escapeText(subject.icon)}</span>
        <span class="subject-info">
          <span class="subject-name">${escapeText(subject.name)}</span>
          <span class="subject-subtitle">${escapeText(SUBJECT_SUBTITLES[subject.id] || "20-question bank · 10 per quiz")}</span>
        </span>
        <span class="subject-arrow" aria-hidden="true">→</span>`;
      button.addEventListener("click", () => startQuiz(subject));
      grid.append(button);
    });
  } catch (error) {
    showError(`${error.message} Check that the quiz server is running, then refresh.`);
  }
}

function readStudentDetails() {
  const form = document.querySelector("#student-form");
  const formError = document.querySelector("#form-error");
  const formData = new FormData(form);
  const studentName = String(formData.get("studentName") || "").trim();
  if (!studentName) {
    formError.textContent = "Add your name before starting a quiz.";
    document.querySelector("#student-name").focus();
    return null;
  }
  if (studentName.length > 40) {
    formError.textContent = "Your name must be 40 characters or fewer.";
    return null;
  }
  formError.textContent = "";
  return {
    studentName,
    school: String(formData.get("school") || "").trim(),
    className: String(formData.get("className") || "").trim()
  };
}

function logVisit({ name, subject = "", score } = {}) {
  const studentName = String(name || "").trim();
  if (!studentName) return;
  const payload = {
    name: studentName,
    subject,
    page: window.location.pathname
  };
  if (Number.isInteger(score)) payload.score = score;
  fetch("/api/log-visit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    keepalive: true
  }).catch((error) => {
    console.warn("Visitor log could not be saved.", error);
  });
}

async function startQuiz(subject) {
  const student = readStudentDetails();
  if (!student) return;
  logVisit({ name: student.studentName, subject: subject.id });
  clearError();
  const buttons = document.querySelectorAll(".subject-button");
  buttons.forEach((button) => { button.disabled = true; });
  try {
    const response = await fetch(`/api/quiz/${encodeURIComponent(subject.id)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Questions could not be loaded.");
    if (!Array.isArray(data.questions) || data.questions.length !== 10) {
      throw new Error("This subject needs 10 questions before you can begin.");
    }
    state.student = student;
    state.subject = subject;
    state.questions = data.questions;
    state.answers = new Array(data.questions.length).fill(null);
    state.questionIndex = 0;
    state.secondsLeft = QUIZ_SECONDS;
    state.submitting = false;
    document.querySelector("#quiz-subject-name").textContent = subject.name;
    document.querySelector("#quiz-subject-icon").textContent = subject.icon;
    document.querySelector("#quiz-subject-icon").className = `mini-subject-icon subject-${subject.color}`;
    showScreen("quiz");
    renderQuestion();
    updateTimer();
    state.timerId = window.setInterval(tick, 1000);
  } catch (error) {
    showError(`${error.message} Please try again.`);
  } finally {
    buttons.forEach((button) => { button.disabled = false; });
  }
}

function renderQuestion() {
  const question = state.questions[state.questionIndex];
  const hasAnswered = state.answers[state.questionIndex] !== null;
  document.querySelector("#question-number").textContent = `QUESTION ${state.questionIndex + 1} OF 10`;
  document.querySelector("#question-topic").textContent = question.topic;
  document.querySelector("#question-mark").textContent = String(state.questionIndex + 1).padStart(2, "0");
  document.querySelector("#quiz-title").textContent = question.prompt;
  document.querySelector("#progress-fill").style.width = `${((state.questionIndex + 1) / 10) * 100}%`;
  const options = document.querySelector("#options-list");
  options.replaceChildren();
  question.options.forEach((option) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "option-button";
    button.disabled = hasAnswered;
    button.innerHTML = `<span class="option-letter">${escapeText(option.id)}</span><span class="option-copy">${escapeText(option.text)}</span>`;
    button.addEventListener("click", () => selectAnswer(option.id));
    options.append(button);
  });
  document.querySelector("#feedback").classList.add("hidden");
  document.querySelector("#next-question").disabled = true;
  document.querySelector("#next-question").innerHTML = 'Check answer <span aria-hidden="true">→</span>';
  updateAnsweredCount();
}

function selectAnswer(optionId) {
  if (state.answers[state.questionIndex] !== null || state.submitting) return;
  const question = state.questions[state.questionIndex];
  state.answers[state.questionIndex] = optionId;
  const isCorrect = optionId === question.answer;
  document.querySelectorAll(".option-button").forEach((button) => {
    const letter = button.querySelector(".option-letter").textContent;
    button.disabled = true;
    if (letter === question.answer) button.classList.add("correct");
    if (letter === optionId && !isCorrect) button.classList.add("incorrect");
    if (letter === optionId) button.classList.add("selected");
  });
  const feedback = document.querySelector("#feedback");
  feedback.classList.toggle("incorrect-feedback", !isCorrect);
  feedback.classList.remove("hidden");
  document.querySelector("#feedback-icon").textContent = isCorrect ? "✓" : "!";
  document.querySelector("#feedback-title").textContent = isCorrect ? "That’s right!" : "Not quite — here’s why";
  document.querySelector("#feedback-copy").textContent = question.explanation;
  const next = document.querySelector("#next-question");
  next.disabled = false;
  next.innerHTML = state.questionIndex === 9
    ? 'See my results <span aria-hidden="true">→</span>'
    : 'Next question <span aria-hidden="true">→</span>';
  updateAnsweredCount();
}

function updateAnsweredCount() {
  const total = state.answers.filter((answer) => answer !== null).length;
  document.querySelector("#answered-count").textContent = `${total} of 10 answered`;
}

function tick() {
  state.secondsLeft = Math.max(0, state.secondsLeft - 1);
  updateTimer();
  if (state.secondsLeft === 0) finishQuiz();
}

function updateTimer() {
  const minutes = Math.floor(state.secondsLeft / 60);
  const seconds = state.secondsLeft % 60;
  const timer = document.querySelector("#timer");
  timer.querySelector("span:last-child").textContent = `${minutes}:${String(seconds).padStart(2, "0")}`;
  timer.classList.toggle("low-time", state.secondsLeft <= 60);
}

function localScore() {
  const topicMisses = {};
  let score = 0;
  state.questions.forEach((question, index) => {
    if (state.answers[index] === question.answer) score += 1;
    else topicMisses[question.topic] = (topicMisses[question.topic] || 0) + 1;
  });
  const percent = score * 10;
  const grade = percent >= 90 ? "A" : percent >= 80 ? "B" : percent >= 70 ? "C" : percent >= 60 ? "D" : percent >= 50 ? "E" : "F";
  return {
    score,
    total: 10,
    grade,
    failedTopics: Object.entries(topicMisses)
      .map(([topic, misses]) => ({ topic, misses }))
      .sort((left, right) => right.misses - left.misses || left.topic.localeCompare(right.topic))
  };
}

async function finishQuiz() {
  if (state.submitting) return;
  state.submitting = true;
  window.clearInterval(state.timerId);
  document.querySelector("#save-status").textContent = "";
  const result = localScore();
  const elapsed = QUIZ_SECONDS - state.secondsLeft;
  logVisit({
    name: state.student.studentName,
    subject: state.subject.id,
    score: result.score
  });
  let saved = false;
  try {
    const response = await fetch("/api/attempts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...state.student,
        subjectId: state.subject.id,
        timeSeconds: elapsed,
        answers: state.questions.map((question, index) => ({
          questionId: question.id,
          optionId: state.answers[index]
        }))
      })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Your result could not be saved.");
    Object.assign(result, data);
    saved = true;
  } catch (error) {
    document.querySelector("#save-status").textContent = `${error.message} Your score is shown, but it will not appear on the leaderboard.`;
  }
  showResults(result, elapsed, saved);
}

function formatTime(seconds) {
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  return `${minutes}m ${String(remainder).padStart(2, "0")}s`;
}

function showResults(result, elapsed, saved) {
  document.querySelector("#result-subject-name").textContent = state.subject.name;
  document.querySelector("#result-subject-icon").textContent = state.subject.icon;
  document.querySelector("#result-subject-icon").className = `mini-subject-icon subject-${state.subject.color}`;
  document.querySelector("#score-value").textContent = result.score;
  document.querySelector("#correct-count").textContent = result.score;
  document.querySelector("#grade-badge").textContent = result.grade;
  document.querySelector("#grade-message").textContent = gradeMessage(result.grade);
  document.querySelector("#time-taken").textContent = formatTime(elapsed);
  document.querySelector("#result-title").textContent = result.score === 10 ? "Absolutely brilliant!" : result.score >= 7 ? "Look at you go!" : "Every try makes you stronger.";
  if (saved) {
    document.querySelector("#save-status").textContent = "Result saved on this device.";
  }
  const topics = document.querySelector("#failed-topics");
  topics.replaceChildren();
  if (!result.failedTopics.length) {
    topics.innerHTML = '<p class="all-topics-good">Perfect score! You’ve got these topics covered.</p>';
  } else {
    result.failedTopics.slice(0, 4).forEach(({ topic, misses }) => {
      const row = document.createElement("div");
      row.className = "topic-row";
      row.innerHTML = `<span>${escapeText(topic)}</span><span class="topic-count">${misses} to revisit</span>`;
      topics.append(row);
    });
  }
  const schoolLabel = state.student.school
    ? `${state.student.className ? `${state.student.className} · ` : ""}${state.student.school}`
    : "Top scores";
  document.querySelector("#leaderboard-caption").textContent = `${state.subject.name} · ${schoolLabel}`;
  showScreen("result");
  if (saved) loadLeaderboard();
  else renderLeaderboard([], "Leaderboard unavailable until your result is saved.");
}

function gradeMessage(grade) {
  return ({
    A: "Brilliant work!",
    B: "Really well done!",
    C: "Great progress!",
    D: "You’re getting there!",
    E: "Keep practising!",
    F: "A fresh start awaits!"
  })[grade];
}

async function loadLeaderboard() {
  const params = new URLSearchParams({ subject: state.subject.id });
  if (state.student.school) params.set("school", state.student.school);
  if (state.student.className) params.set("class", state.student.className);
  try {
    const response = await fetch(`/api/leaderboard?${params}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Leaderboard could not be loaded.");
    renderLeaderboard(data, "");
  } catch (error) {
    renderLeaderboard([], error.message);
  }
}

function renderLeaderboard(entries, emptyMessage) {
  const list = document.querySelector("#leaderboard-list");
  list.replaceChildren();
  if (!entries.length) {
    const empty = document.createElement("li");
    empty.className = "leaderboard-empty";
    empty.textContent = emptyMessage || "You’re first! Take another quiz to see more scores here.";
    list.append(empty);
    return;
  }
  entries.forEach((entry) => {
    const item = document.createElement("li");
    item.className = "leaderboard-entry";
    item.innerHTML = `
      <span class="leader-rank">${entry.rank === 1 ? "♛" : `#${entry.rank}`}</span>
      <span class="leader-name">${escapeText(entry.studentName)}<span class="leader-school">${escapeText([entry.className, entry.school].filter(Boolean).join(" · ") || "Practising learner")}</span></span>
      <span class="leader-score">${entry.score}/10</span>`;
    list.append(item);
  });
}

document.querySelector("#next-question").addEventListener("click", () => {
  if (state.questionIndex === 9) {
    finishQuiz();
    return;
  }
  state.questionIndex += 1;
  renderQuestion();
  window.scrollTo({ top: 0, behavior: "smooth" });
});
document.querySelector("#leave-quiz").addEventListener("click", () => {
  window.clearInterval(state.timerId);
  showScreen("home");
});
document.querySelector("#back-home").addEventListener("click", (event) => {
  event.preventDefault();
  showScreen("home");
});

document.querySelector("#student-name").addEventListener("change", (event) => {
  logVisit({ name: event.currentTarget.value });
});

loadSubjects();
