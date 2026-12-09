import fs from "fs";
import path from "path";
import en from "./en";
import fr from "./fr";
import ar from "./ar";
import es from "./es";
import { applyLanguage, translate } from "./index";

const SRC = path.join(__dirname, "..");
const DICTS = { fr, ar, es };

function sources() {
  const out = [];
  const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).forEach((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full);
    else if (/\.(js|jsx)$/.test(entry.name) && !/\.test\.js$/.test(entry.name) && !full.includes(`${path.sep}i18n${path.sep}`)) out.push(full);
  });
  walk(SRC);
  return out;
}

// Every literal key passed to t("..."): the texts the interface can show
function keysInCode() {
  const keys = new Map();
  for (const file of sources()) {
    const code = fs.readFileSync(file, "utf8");
    for (const match of code.matchAll(/\bt\(\s*"((?:[^"\\]|\\.)*)"/g)) {
      keys.set(JSON.parse(`"${match[1]}"`), path.relative(SRC, file));
    }
  }
  return keys;
}

const variables = (text) => [...text.matchAll(/\{(\w+)\}/g)].map(m => m[1]).sort().join(",");
const forms = (value) => (typeof value === "string" ? [value] : Object.values(value));

test("every text of the interface is translated in French, Arabic and Spanish", () => {
  const missing = [];
  for (const [key, file] of keysInCode()) {
    for (const [lang, dict] of Object.entries(DICTS)) {
      if (!(key in dict)) missing.push(`${lang}: ${JSON.stringify(key)} (${file})`);
    }
  }
  expect(missing).toEqual([]);
});

test("a translation keeps the variables of its text", () => {
  const wrong = [];
  for (const [lang, dict] of Object.entries({ ...DICTS, en })) {
    for (const [key, value] of Object.entries(dict)) {
      // A plural form may leave the number out ("un seul fichier"), never add a variable
      const fits = (form) => (typeof value === "string" ? variables(form) === variables(key)
        : variables(form).split(",").every(v => !v || variables(key).split(",").includes(v)));
      for (const form of forms(value)) {
        if (!fits(form)) wrong.push(`${lang}: ${JSON.stringify(key)} -> ${JSON.stringify(form)}`);
      }
    }
  }
  expect(wrong).toEqual([]);
});

test("no translation is left that the code no longer shows", () => {
  const used = keysInCode();
  const unused = Object.entries({ ...DICTS, en }).flatMap(([lang, dict]) => Object.keys(dict).filter(k => !used.has(k)).map(k => `${lang}: ${k}`));
  expect(unused).toEqual([]);
});

// Text written straight in the JSX would stay in English: it goes through t()
const ALLOWED = [/^[\s·•—–:,.()/+×%…→←|0-9-]*$/, /^(PDF|DOCX|PPTX|TXT|MD|RAG|OCR|OStudy|Google Drive|Ollama|JSON|URL|API|Markdown|Word|ID)$/,
                 /^(Word|Markdown) \(\.\w+\)$/, /^python -m [\w.]+$/, /^(\.env|ollama\.com)$/];   // names, formats, commands
test("no English text is written straight in the JSX", () => {
  const raw = [];
  for (const file of sources().filter(f => f.endsWith(".jsx"))) {
    const code = fs.readFileSync(file, "utf8").replace(/<style>\{`[\s\S]*?`\}<\/style>/g, "");
    for (const match of code.matchAll(/(?<![=-])>([^<>{}]*[A-Za-z]{2,}[^<>{}]*)</g)) {
      const text = match[1].trim();
      if (text && !/=>|&&|\|\||\?\s|===|\);|^[=;,]|^\s*\/\//.test(text) && !ALLOWED.some(re => re.test(text))) raw.push(`${path.relative(SRC, file)}: ${text}`);
    }
    for (const match of code.matchAll(/\b(title|placeholder|aria-label|label|alt)="([^"]*[A-Za-z]{2,}[^"]*)"/g)) {
      if (!ALLOWED.some(re => re.test(match[2]))) raw.push(`${path.relative(SRC, file)}: ${match[1]}="${match[2]}"`);
    }
  }
  expect(raw).toEqual([]);
});

test("the language sets the page's direction, plural forms follow the number", () => {
  applyLanguage("ar");
  expect(document.documentElement.dir).toBe("rtl");
  expect(document.documentElement.lang).toBe("ar");
  applyLanguage("fr");
  expect(document.documentElement.dir).toBe("ltr");
  applyLanguage("xx");
  expect(document.documentElement.lang).toBe("en");
  expect(translate("fr", "Settings")).toBe("Réglages");
  expect(translate("fr", "A text nobody translated")).toBe("A text nobody translated");
  expect(translate("en", "{n} files", { n: 2 })).toBe("2 files");
  expect(translate("en", "{n} documents ready", { n: 1 })).toBe("1 document ready");
  expect(translate("ar", "{n} documents ready", { n: 2 })).not.toContain("{n}");
});
