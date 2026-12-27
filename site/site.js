// OStudy public site. No framework, no tracker, no request to any server of ours.

// Filled in before the site goes online. Empty: what depends on it is hidden, or says so.
const SITE = {
  email: "ilyass.bouchnafa33@gmail.com",          // contact address, also used by the form (it opens the visitor's mail app)
  linkedin: "https://www.linkedin.com/in/ilyass-b-394949364/",       // https://www.linkedin.com/in/...
  repo: "https://github.com/ilyass-bouchnafa/driverag",           // https://github.com/.../ostudy: where to download OStudy
  photo: "",          // assets/founder.jpg (square, at least 336 px)
  x: "",              // https://x.com/...
  facebook: "",       // https://www.facebook.com/...
  instagram: "",      // https://www.instagram.com/...
  app: "",            // set by scripts/build_site.py in the copy the app serves: the way to its sign-in page
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

// ── Languages: the same choice as the app (same key), English when nothing matches ──
// The pages are written in English; i18n.js gives each piece of text in French, Arabic and Spanish.
const LANGUAGES = [
  { code: "en", name: "English" },
  { code: "fr", name: "Français" },
  { code: "ar", name: "العربية" },
  { code: "es", name: "Español" },
];
const LANG_KEY = "ostudy-lang";
const TEXT = typeof SITE_TEXT === "object" ? SITE_TEXT : {};

function chosenLanguage() {
  const codes = LANGUAGES.map((l) => l.code);
  try {
    const stored = window.localStorage.getItem(LANG_KEY);
    if (codes.includes(stored)) return stored;
  } catch { /* storage refused: fall through */ }
  const wanted = (navigator.languages || [navigator.language || ""]).map((l) => String(l).slice(0, 2).toLowerCase());
  return wanted.find((code) => codes.includes(code)) || "en";
}

const LANG = chosenLanguage();
const RTL = LANG === "ar";
const normal = (text) => text.replace(/\s+/g, " ").trim();
const t = (text) => {
  const table = TEXT[LANG];
  return table && Object.prototype.hasOwnProperty.call(table, text) ? table[text] : text;
};

const SKIPPED = new Set(["SCRIPT", "STYLE", "CODE", "KBD"]);
const ATTRIBUTES = ["alt", "aria-label", "placeholder", "title"];

// Every piece of text of the page, its title, description and the attributes read aloud
function translatePage() {
  const root = document.documentElement;
  root.lang = LANG;
  root.dir = RTL ? "rtl" : "ltr";
  if (LANG === "en") return;
  document.title = t(normal(document.title));
  const description = $('meta[name="description"]');
  if (description) description.content = t(normal(description.content));
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  nodes.forEach((node) => {
    const parent = node.parentElement;
    if (!parent || SKIPPED.has(parent.tagName) || parent.closest('[translate="no"]')) return;
    const key = normal(node.nodeValue);
    if (!key) return;
    const text = t(key);
    if (text === key) return;
    const [, lead, trail] = node.nodeValue.match(/^(\s*)[\s\S]*?(\s*)$/);
    node.nodeValue = lead + text + trail;
  });
  $$(ATTRIBUTES.map((a) => `[${a}]`).join(",")).forEach((el) => {
    if (el.closest('[translate="no"]')) return;
    ATTRIBUTES.forEach((name) => {
      const value = el.getAttribute(name);
      if (value) el.setAttribute(name, t(normal(value)));
    });
  });
}

// The globe of the footer: the four languages; the choice is kept and the page read again in it
function languageMenu() {
  $$(".footer-lang-box").forEach((box) => {
    const button = $(".footer-lang", box);
    const menu = $(".lang-menu", box);
    LANGUAGES.forEach(({ code, name }) => {
      const item = document.createElement("button");
      item.type = "button";
      item.setAttribute("role", "menuitemradio");
      item.setAttribute("aria-checked", String(code === LANG));
      item.lang = code;
      item.textContent = name;
      item.addEventListener("click", () => {
        try { window.localStorage.setItem(LANG_KEY, code); } catch { /* not kept */ }
        window.location.reload();
      });
      menu.appendChild(item);
    });
    const open = (yes) => {
      menu.hidden = !yes;
      button.setAttribute("aria-expanded", String(yes));
      if (yes) $('[aria-checked="true"]', menu).focus();
    };
    button.addEventListener("click", () => open(menu.hidden));
    box.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !menu.hidden) { open(false); button.focus(); }
    });
    document.addEventListener("click", (e) => { if (!box.contains(e.target)) open(false); });
  });
}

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

// Links and blocks that need a value of SITE: filled once given. Until then they stay as in the
// mockups, with a placeholder ("#" link, [YOUR EMAIL], "Your photo"), and data-todo says what each link waits for.
function fillConfig() {
  $$("[data-site]").forEach((el) => {
    const value = SITE[el.dataset.site];
    if (!value) return;
    if (el.dataset.siteAttr) el.setAttribute(el.dataset.siteAttr, el.dataset.sitePrefix ? el.dataset.sitePrefix + value : value);
    if (el.dataset.siteText !== undefined) el.textContent = value;
    el.hidden = false;
  });
  $$("[data-site-placeholder]").forEach((el) => { el.hidden = Boolean(SITE[el.dataset.sitePlaceholder]); });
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
      $("strong", verdict).textContent = right ? t("Correct.") : t("Not quite.");
      $("[data-verdict-text]", verdict).textContent = right
        ? t("Round-robin gives every process the same time slice, in turn. Operating Systems, p. 14.")
        : t("That one runs each process to completion. Try again.");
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
    $("#form-missing").hidden = Boolean(SITE.email);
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

// Served by the app as its home page: "Sign in" and "Get started" go to its sign-in page.
// Hosted on its own, the site keeps its links (to the installation) and shows no "Sign in".
function appLinks() {
  if (!SITE.app) return;
  $$("[data-app]").forEach((el) => { el.href = SITE.app + el.dataset.app; el.hidden = false; });
}

// The hero's desk under the text (narrow screens): the stage is scaled to the width it has
function desk() {
  const box = $(".desk");
  if (!box) return;
  const fit = () => box.style.setProperty("--desk-s", String(box.getBoundingClientRect().width / 1344));
  const wide = window.matchMedia("(min-width: 1101px)");
  const update = () => { if (wide.matches) box.style.removeProperty("--desk-s"); else fit(); };
  new ResizeObserver(update).observe(box);
  wide.addEventListener("change", update);
}

// "See it in action": the app answering, in 15 s, in a loop. Everything depends on one time t
// (0 to 15,000 ms), as in the mockup. Paused under the pointer and off screen; with reduced
// motion, the final state, without the cursor.
const DEMO_QUESTION = t("What is the difference between a process and a thread?");
// {word}: in bold; {1}, {2}: the citations
const DEMO_ANSWER = t("A {process} is a program in execution with its own memory space {1}. A {thread} runs inside a process and shares its memory {2}, which makes it cheaper to create.");
const DEMO_LENGTH = 15000;
const DEMO_STEP = 50;

function demoTokens() {
  const tokens = [];
  DEMO_ANSWER.split(/(\{[^}]+\})/).filter(Boolean).forEach((part) => {
    const marked = part.match(/^\{(.+)\}$/);
    if (marked) tokens.push({ text: marked[1], cls: /^\d+$/.test(marked[1]) ? "os-cite tk-c" : "tk-b" });
    else part.split(/(?<= )/).forEach((piece) => tokens.push({ text: piece, cls: "" }));
  });
  return tokens;
}

// The state of the window at time t (same table as demoVals() in the mockup)
function demoState(t, tokens) {
  let cursor = [80, 22];
  if (t >= 600) cursor = [38, 89];
  if (t >= 4400) cursor = [94.6, 89];
  if (t >= 6000) cursor = [70, 60];
  if (t >= 10000) cursor = [43, 46];
  if (t >= 13600) cursor = [80, 22];
  const clickAt = [1500, 5200, 10900].find((start) => t >= start && t < start + 500);
  const nTyped = t < 1800 ? 0 : Math.min(DEMO_QUESTION.length, Math.floor((t - 1800) / 42));
  const typed = t < 5300 ? DEMO_QUESTION.slice(0, nTyped) : "";
  const nTokens = t < 6800 ? 0 : Math.min(tokens.length, Math.floor((t - 6800) / 80) + 1);
  return {
    cursor, clickAt, typed, nTokens,
    focus: t >= 1500 && t < 5300,
    empty: t < 5300,
    sent: t >= 5300,
    thinking: t >= 5500 && t < 6800,
    answer: t >= 6800,
    writing: t >= 6800 && nTokens < tokens.length,
    sources: t >= 9600,
    sourceOn: t >= 11000,
    fading: t >= 13800,
  };
}

function demo() {
  const win = $("#demo-win");
  if (!win) return;
  const part = (name) => $(`[data-demo="${name}"]`, win);
  const tokens = demoTokens();
  const words = part("tokens");
  tokens.forEach(({ text, cls }) => {
    const span = document.createElement("span");
    span.textContent = text;
    if (cls) span.className = cls;
    span.hidden = true;
    words.appendChild(span);
  });
  const spans = [...words.children];
  let lastClick = null;

  const render = (t) => {
    const s = demoState(t, tokens);
    const cursor = part("cursor");
    // Right to left, the window is mirrored: so is the way of the cursor
    cursor.style.left = `${RTL ? 100 - s.cursor[0] : s.cursor[0]}%`;
    cursor.style.top = `${s.cursor[1]}%`;
    if (s.clickAt !== lastClick) {
      const click = part("click");
      click.classList.remove("on");
      if (s.clickAt !== undefined) { void click.offsetWidth; click.classList.add("on"); }
      lastClick = s.clickAt;
    }
    part("typed").textContent = s.typed;
    part("ph").hidden = Boolean(s.typed);
    part("input-caret").hidden = !s.focus;
    part("composer").classList.toggle("is-focus", s.focus);
    part("send").classList.toggle("os-send--ready", s.typed.length > 0);
    part("empty").hidden = !s.empty;
    part("sent").hidden = !s.sent;
    part("thinking").hidden = !s.thinking;
    part("answer").hidden = !s.answer;
    spans.forEach((span, i) => { span.hidden = i >= s.nTokens; });
    part("caret").hidden = !s.writing;
    part("sources").hidden = !s.sources;
    part("src1").setAttribute("aria-current", String(s.sourceOn));
    part("main").classList.toggle("is-fading", s.fading);
  };

  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    render(11600);
    return;
  }
  let t = 0;
  let hovered = false;
  let visible = false;
  let timer = null;
  const tick = () => { t = (t + DEMO_STEP) % DEMO_LENGTH; render(t); };
  const update = () => {
    const run = visible && !hovered && !document.hidden;
    if (run && !timer) timer = setInterval(tick, DEMO_STEP);
    if (!run && timer) { clearInterval(timer); timer = null; }
  };
  win.addEventListener("mouseenter", () => { hovered = true; update(); });
  win.addEventListener("mouseleave", () => { hovered = false; update(); });
  document.addEventListener("visibilitychange", update);
  new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; update(); }).observe(win);
  render(0);
}

// Guide: the section being read is marked in the table of contents.
function guideContents() {
  const links = $$(".guide-toc a");
  if (!links.length) return;
  const sections = links.map((a) => document.getElementById(a.getAttribute("href").slice(1)));
  const mark = () => {
    const line = window.innerHeight / 3;
    let on = 0;
    sections.forEach((section, i) => { if (section.getBoundingClientRect().top <= line) on = i; });
    links.forEach((a, i) => { if (i === on) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current"); });
  };
  addEventListener("scroll", mark, { passive: true });
  mark();
}

translatePage();
$$("[data-year]").forEach((el) => { el.textContent = new Date().getFullYear(); });
languageMenu();
appLinks();
fillConfig();
desk();
demo();
glow();
quiz();
contact();
guideContents();
