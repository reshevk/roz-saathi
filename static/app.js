
const $ = (selector) => document.querySelector(selector);
const state = { people: [], selectedPerson: null, step: -1, answers: {}, recognition: null, lastPrompt: "" };

const questions = {
  "hi-IN": [
    {key:"meal", prompt:"क्या आपने आज खाना खाया है?", english:"Have you had your meals today?", choices:[["yes","हाँ, खा लिया"],["no","अभी नहीं"]], spoken:["हाँ, खा लिया","अभी नहीं"]},
    {key:"medicine", prompt:"क्या आपने अपनी दवाइयाँ समय पर लीं?", english:"Have you taken your medicines on time?", choices:[["yes","हाँ"],["no","अभी नहीं"]], spoken:["हाँ","अभी नहीं"]},
    {key:"wellbeing", prompt:"आज आप कैसा महसूस कर रहे हैं?", english:"How are you feeling today?", choices:[["good","अच्छा लग रहा है"],["not_good","ठीक नहीं लग रहा"]], spoken:["अच्छा लग रहा है","ठीक नहीं लग रहा"]}
  ],
  "en-IN": [
    {key:"meal", prompt:"Have you had your meals today?", english:"Have you had your meals today?", choices:[["yes","Yes, I have"],["no","Not yet"]], spoken:["Yes, I have","Not yet"]},
    {key:"medicine", prompt:"Have you taken your medicines on time?", english:"Have you taken your medicines on time?", choices:[["yes","Yes"],["no","Not yet"]], spoken:["Yes","Not yet"]},
    {key:"wellbeing", prompt:"How are you feeling today?", english:"How are you feeling today?", choices:[["good","I'm feeling good"],["not_good","Not so good"]], spoken:["I'm feeling good","Not so good"]}
  ]
};

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[char]));
}

function initials(name) {
  return name.split(/\s+/).map(part => part[0]).slice(0,2).join("").toUpperCase();
}

function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  window.setTimeout(() => toast.classList.remove("show"), 2600);
}

function openModal(id) {
  const el = document.getElementById(id);
  el.classList.add("open");
  el.setAttribute("aria-hidden","false");
}

function closeModal(id) {
  const el = document.getElementById(id);
  el.classList.remove("open");
  el.setAttribute("aria-hidden","true");
}

document.querySelectorAll("[data-close]").forEach(button => button.addEventListener("click", () => closeModal(button.dataset.close)));

document.querySelectorAll(".modal-backdrop").forEach(backdrop => backdrop.addEventListener("click", event => {
  if (event.target === backdrop) closeModal(backdrop.id);
}));

$("#open-add").addEventListener("click", () => openModal("add-modal"));
$("#view-family").addEventListener("click", () => document.getElementById("family").scrollIntoView({behavior:"smooth"}));

$("#today-label").textContent = new Intl.DateTimeFormat("en-IN",{weekday:"short",day:"numeric",month:"short"}).format(new Date());

async function loadDashboard() {
  try {
    const response = await fetch("/api/summary");
    if (!response.ok) throw new Error("Could not load dashboard");
    const data = await response.json();
    state.people = data.people;
    renderDashboard(data);
  } catch (error) {
    showToast("Couldn't load your dashboard. Please refresh.");
  }
}

function renderDashboard(data) {
  $("#stat-people").textContent = data.counts.people;
  $("#stat-completed").textContent = data.counts.completed_today;
  $("#stat-missed").textContent = data.counts.missed_today;
  $("#stat-alerts").textContent = data.counts.alerts;
    const notificationCount = $("#notification-count");
  const alertCount = Number(data.counts.alerts) || 0;

  notificationCount.textContent = alertCount;
  notificationCount.hidden = alertCount === 0;

  const list = $("#family-list");

  if (!data.people.length) {
    list.innerHTML = '<div class="loading">No family members yet. Add someone to begin.</div>';
  } else {
    list.innerHTML = data.people.map(person => {
      const latest = person.latest_checkin;
      const status = !latest ? ["No check-in yet","status-pending"] :
        latest.status === "completed" ? ["Checked in","status-done"] :
        latest.status === "missed" ? ["Missed check-in","status-missed"] : ["Call failed","status-pending"];

      return `<div class="person-row">
  <div class="person-avatar">${escapeHtml(initials(person.name))}</div>
  <div class="person-info">
    <strong>${escapeHtml(person.name)}</strong>
    <small>${escapeHtml(person.relationship)} · ${escapeHtml(person.language === "hi-IN" ? "Hindi" : "English")} · ${escapeHtml(person.morning_time || "09:00")} · ${person.today_count} check-in${person.today_count===1?"":"s"} today</small>
  </div>
  <span class="person-status ${status[1]}">${status[0]}</span>
  <button class="person-arrow" data-person="${person.id}" title="Start check-in" aria-label="Start check-in">›</button>
  <button class="delete-person" data-delete-person="${person.id}" title="Delete member" aria-label="Delete member">Delete</button>
</div>`;
    }).join("");

    list.querySelectorAll("[data-person]").forEach(button => button.addEventListener("click", () => startCall(Number(button.dataset.person))));
    list.querySelectorAll("[data-delete-person]").forEach(button => {
  button.addEventListener("click", async () => {
    const personId = Number(button.dataset.deletePerson);
    const person = state.people.find(item => item.id === personId);
    if (!person) return;

    const confirmed = window.confirm(
      `Delete ${person.name} from your family dashboard? Their past check-in history will be kept.`
    );

    if (!confirmed) return;

    try {
      const csrfToken = document.querySelector('meta[name="csrf-token"]').content;

const response = await fetch(`/api/people/${personId}`, {
  method: "DELETE",
  headers: {
    "X-CSRF-Token": csrfToken
  }
});

      const result = await response.json();

      if (!response.ok) {
        throw new Error(result.error || "Could not delete family member");
      }

      showToast(`${person.name} deleted. Past history preserved.`);
      await loadDashboard();

    } catch (error) {
      showToast(error.message);
    }
  });
});
  }

  const body = $("#activity-body");

  if (!data.recent.length) {
    body.innerHTML = '<tr><td colspan="6" class="loading">No check-ins have been recorded yet.</td></tr>';
  } else {
    body.innerHTML = data.recent.map(row => {
      const dt = new Date(row.created_at);
      const when = Number.isNaN(dt.getTime()) ? row.created_at : dt.toLocaleString("en-IN",{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"});
      const meal = row.meal === "yes" ? "Yes" : row.meal === "no" ? "Not yet" : "—";
      const medicine = row.medicine === "yes" ? "Taken" : row.medicine === "no" ? "Not yet" : "—";
      const wellbeing = row.wellbeing === "good" ? "Doing well" : row.wellbeing === "not_good" ? "Needs a call" : "—";
      const status = row.status === "completed" ? "Completed" : row.status === "missed" ? "Missed" : "Call failed";

      return `<tr><td><div class="table-person"><span class="tiny-avatar">${escapeHtml(initials(row.person_name))}</span>${escapeHtml(row.person_name)}</div></td><td>${escapeHtml(when)}</td><td>${meal}</td><td>${medicine}</td><td>${wellbeing}</td><td><span class="table-status ${row.status}">${status}</span></td></tr>`;
    }).join("");
  }
}

function startCall(personId) {
  state.selectedPerson = state.people.find(person => person.id === personId) || state.people[0];

  if (!state.selectedPerson) {
    showToast("Add a family member first.");
    return;
  }

  state.step = -1;
  state.answers = {};
  $("#call-avatar").textContent = initials(state.selectedPerson.name);
  $("#call-subtitle").textContent = `A practice check-in with ${state.selectedPerson.name}.`;
  $("#call-language").value = state.selectedPerson.language;
  $("#call-next").textContent = "Start check-in →";
  $("#call-next").disabled = false;

  renderQuestion();
  openModal("call-modal");
}

$("#start-call").addEventListener("click", () => startCall(state.people[0]?.id));
$("#call-language").addEventListener("change", () => {
  stopListening();
  renderQuestion();
});

function activeQuestions() {
  return questions[$("#call-language").value] || questions["en-IN"];
}

function renderQuestion() {
  const area = $("#question-area"), progress = $("#progress-bar"), label = $("#progress-label");

  if (state.step < 0) {
    progress.style.width = "0%";
    label.textContent = "Ready when you are";
    area.innerHTML = '<div class="question-icon">☏</div><p>When you start, you can answer by speaking or by tapping a response.</p>';
    $("#call-next").textContent = "Start check-in →";
    return;
  }

  if (state.step >= 3) {
    progress.style.width = "100%";
    label.textContent = "Check-in complete";
    area.innerHTML = '<div class="question-icon">✓</div><p>Thank you. Your answers are ready to be saved to the family dashboard.</p>';
    $("#call-next").textContent = "Save check-in";
    return;
  }

  const q = activeQuestions()[state.step];
  progress.style.width = `${(state.step/3)*100}%`;
  label.textContent = `Question ${state.step+1} of 3`;

  area.innerHTML = `<div class="question-icon">♡</div><p>${escapeHtml(q.prompt)}</p><div class="answer-options">${q.choices.map(([value,text]) => `<button class="answer-button ${state.answers[q.key]===value?"selected":""}" data-answer="${value}">${escapeHtml(text)}</button>`).join("")}</div><button class="text-button" id="speak-answer">🎙 Answer by voice</button>`;

  area.querySelectorAll("[data-answer]").forEach(button => button.addEventListener("click", () => chooseAnswer(q.key,button.dataset.answer)));
  $("#speak-answer").addEventListener("click", listenForAnswer);
  $("#call-next").textContent = state.step === 2 ? "Review answers →" : "Next question →";
}

function chooseAnswer(key,value) {
  state.answers[key] = value;
  stopListening();
  renderQuestion();
}

function speak(text, language) {
  if (!("speechSynthesis" in window)) return;

  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = language;
  utterance.rate = .88;
  window.speechSynthesis.speak(utterance);
}

function listenForAnswer() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

  if (!SpeechRecognition) {
    showToast("Voice recognition isn't available here. Please tap an answer.");
    return;
  }

  stopListening();
  const q = activeQuestions()[state.step];
  const recognition = new SpeechRecognition();
  state.recognition = recognition;
  recognition.lang = $("#call-language").value;
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;

  showToast("Listening… speak your answer");

  recognition.onresult = event => {
    const transcript = event.results[0][0].transcript.toLowerCase();
    const yesWords = ["हाँ","हां","yes","haan","ji","हो गया","अच्छा"];
    const noWords = ["नहीं","नही","न","no","not yet","not so good","अभी नहीं","ठीक नहीं"];
    let answer;

    if (q.key === "wellbeing") {
      answer = noWords.some(word => transcript.includes(word)) ? "not_good" : "good";
    } else {
      answer = yesWords.some(word => transcript.includes(word)) ? "yes" : "no";
    }

    chooseAnswer(q.key, answer);
    showToast("Voice response captured. Please check it is correct.");
  };

  recognition.onerror = () => showToast("Couldn't hear that clearly. Please tap an answer.");
  recognition.onend = () => { state.recognition = null; };
  recognition.start();
}

function stopListening() {
  if (state.recognition) {
    try { state.recognition.stop(); } catch (_) {}
    state.recognition = null;
  }
}

$("#repeat-question").addEventListener("click", () => {
  if (state.step < 0) {
    speak("Welcome to your daily check-in.", $("#call-language").value);
    return;
  }

  if (state.step < 3) {
    speak(activeQuestions()[state.step].prompt, $("#call-language").value);
  }
});

$("#call-next").addEventListener("click", async () => {
  if (state.step < 0) {
    state.step = 0;
    renderQuestion();
    speak(activeQuestions()[0].prompt, $("#call-language").value);
    return;
  }

  if (state.step < 3) {
    const q = activeQuestions()[state.step];

    if (!state.answers[q.key]) {
      showToast("Please choose or speak an answer first.");
      return;
    }

    state.step++;
    renderQuestion();

    if (state.step < 3) {
      speak(activeQuestions()[state.step].prompt, $("#call-language").value);
    }
    return;
  }

  const button = $("#call-next");
  button.disabled = true;
  button.textContent = "Saving…";

  try {
   const csrfToken = document.querySelector('meta[name="csrf-token"]').content;

const response = await fetch("/api/checkins", {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    "X-CSRF-Token": csrfToken
  },
  body: JSON.stringify({
    person_id: state.selectedPerson.id,
    ...state.answers,
    status: "completed"
  })
});

    const result = await response.json();

    if (!response.ok) throw new Error(result.error || "Could not save check-in");

    closeModal("call-modal");
    showToast("Check-in saved to your family dashboard.");
    await loadDashboard();
  } catch (error) {
    showToast(error.message);
    button.disabled = false;
    button.textContent = "Save check-in";
  }
});

$("#add-form").addEventListener("submit", async event => {
  const formElement = event.currentTarget;
  event.preventDefault();

  const form = new FormData(formElement);
  const payload = Object.fromEntries(form.entries());

  try {
    const csrfToken = document.querySelector('meta[name="csrf-token"]').content;

const response = await fetch("/api/people", {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    "X-CSRF-Token": csrfToken
  },
  body: JSON.stringify(payload)
});

    const result = await response.json();

    if (!response.ok) throw new Error(result.error || "Could not add family member");

    closeModal("add-modal");
    formElement.reset();
    showToast("Family member added.");
    await loadDashboard();
  } catch (error) {
    showToast(error.message);
  }
});

window.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    document.querySelectorAll(".modal-backdrop.open").forEach(modal => closeModal(modal.id));
  }
});

loadDashboard();

// Refresh dashboard every 15 seconds.
// Pause while a modal is open or the tab is hidden.
window.setInterval(() => {
  const modalOpen = document.querySelector(".modal-backdrop.open");
  const pageVisible = !document.hidden;

  if (!modalOpen && pageVisible) {
    loadDashboard();
  }
}, 15000);

document.getElementById("test-phone-call")?.addEventListener("click", async () => {
    const phone = prompt("Enter your verified phone number:", "+91");

    if (!phone) return;

    try {
        const response = await fetch("/api/twilio/test-call", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]')?.content
            },
            body: JSON.stringify({ phone })
        });

        const data = await response.json();

        alert(data.status === "call_started"
            ? "Call started! Please answer your phone."
            : data.error || "Could not start the call.");
    } catch (error) {
        alert("Connection error. Please try again.");
    }
});
