// OStudy public site. No framework, no tracker, no request to any server of ours.

// Filled in before the site goes online. Empty: what depends on it is hidden, or says so.
const SITE = {
  email: "",          // contact address, also used by the form (it opens the visitor's mail app)
  linkedin: "",       // https://www.linkedin.com/in/...
  repo: "",           // https://github.com/.../ostudy: where to download OStudy
  photo: "",          // assets/founder.jpg (square, at least 336 px)
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

// The light that follows the pointer (same as the app's useCursorGlow)
function glow() {
  const root = $(".os-light");
  if (!root || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  root.addEventListener("pointermove", (e) => {
    const r = root.getBoundingClientRect();
    root.style.setProperty("--cx", `${e.clientX - r.left}px`);
    root.style.setProperty("--cy", `${e.clientY - r.top}px`);
  });
}

// Links and blocks that need a value of SITE: filled, or hidden while it is empty
function fillConfig() {
  $$("[data-site]").forEach((el) => {
    const value = SITE[el.dataset.site];
    if (!value) { el.hidden = true; return; }
    if (el.dataset.siteAttr) el.setAttribute(el.dataset.siteAttr, el.dataset.sitePrefix ? el.dataset.sitePrefix + value : value);
    if (el.dataset.siteText !== undefined) el.textContent = value;
  });
  $$("[data-site-missing]").forEach((el) => { el.hidden = Boolean(SITE[el.dataset.siteMissing]); });
}

// The quiz of the home page: the same marks as the app (green tick, red cross, in words too)
function quiz() {
  const box = $("#quiz");
  if (!box) return;
  const verdict = $(".os-verdict", box);
  const icon = $("path", verdict);
  $$(".os-choice", box).forEach((choice) => {
    choice.addEventListener("click", () => {
      const right = choice.dataset.right === "true";
      $$(".os-choice", box).forEach((c) => {
        c.classList.remove("os-choice--correct", "os-choice--wrong");
        c.setAttribute("aria-pressed", "false");
      });
      choice.classList.add(right ? "os-choice--correct" : "os-choice--wrong");
      choice.setAttribute("aria-pressed", "true");
      icon.setAttribute("d", right ? "m5 12 4 4L19 7" : "M12 8v4M12 16h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0");
      $("strong", verdict).textContent = right ? "Correct." : "Not quite.";
      $("[data-verdict-text]", verdict).textContent = right
        ? "Round-robin gives every process the same time slice, in turn. Operating Systems, p. 14."
        : "That one runs each process to completion. Try again.";
      verdict.hidden = false;
    });
  });
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

// Contact: no server; the message is checked here, then opened in the visitor's mail app, ready to send
function contact() {
  const form = $("#contact-form");
  if (!form) return;
  const sent = $("#sent");
  const error = $("#form-error");
  const field = (name) => form.elements[name];

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const name = field("name").value.trim();
    const email = field("email").value.trim();
    const message = field("message").value.trim();
    const checks = { name: Boolean(name), email: EMAIL_RE.test(email), message: Boolean(message) };
    Object.entries(checks).forEach(([key, ok]) => field(key).setAttribute("aria-invalid", ok ? "false" : "true"));
    if (!Object.values(checks).every(Boolean)) {
      error.hidden = false;
      form.querySelector("[aria-invalid='true']").focus();
      return;
    }
    error.hidden = true;
    if (!SITE.email) return;
    const topic = field("topic").selectedOptions[0].textContent;
    const body = `${message}\n\n${name}\n${email}`;
    window.location.href = `mailto:${SITE.email}?subject=${encodeURIComponent(`OStudy: ${topic}`)}&body=${encodeURIComponent(body)}`;
    $("[data-first-name]", sent).textContent = name.split(/\s+/)[0];
    form.hidden = true;
    sent.hidden = false;
    $("h2", sent).focus();
  });

  $("#send-another").addEventListener("click", () => {
    form.reset();
    $$("[aria-invalid]", form).forEach((el) => el.setAttribute("aria-invalid", "false"));
    sent.hidden = true;
    form.hidden = false;
    field("name").focus();
  });
}

$$("[data-year]").forEach((el) => { el.textContent = new Date().getFullYear(); });
fillConfig();
glow();
quiz();
contact();
