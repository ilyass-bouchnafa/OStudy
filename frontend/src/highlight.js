// Locating a cited passage in the text of a document (DOCX, PPTX, TXT, MD)
// and highlighting it in the page. The displayed text and the indexed text
// differ in spacing, punctuation, accents and markup (Markdown signs, table
// separators), so both are compared in a normalized form: lower case, no
// accents, letters and digits only, single spaces.

const WORD = /[a-z0-9]/;
const WINDOW_WORDS = 8;       // fallback: the passage is searched by overlapping word windows
const WINDOW_STEP = 4;
const MIN_WINDOW_CHARS = 24;  // shorter windows match too easily elsewhere
const LOCAL_SPAN = 3000;      // once anchored, the next windows are searched close by
const MAX_GAP = 40;           // a few unmatched words between two matches still belong to the passage

// Normalized text and, for each of its characters, the index of the original character
export function normalizeWithMap(text) {
  let norm = "";
  const map = [];
  for (let k = 0; k < text.length; k++) {
    const folded = text[k].normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
    for (const c of folded) {
      if (WORD.test(c)) {
        norm += c;
        map.push(k);
      } else if (norm && norm[norm.length - 1] !== " ") {
        norm += " ";
        map.push(k);
      }
    }
  }
  if (norm.endsWith(" ")) { norm = norm.slice(0, -1); map.pop(); }
  return { norm, map };
}

function windowSpans(norm, passage) {
  const words = passage.split(" ");
  const spans = [];
  let anchor = -1;
  for (let i = 0; i < words.length; i += WINDOW_STEP) {
    const window = words.slice(i, i + WINDOW_WORDS).join(" ");
    if (window.length < MIN_WINDOW_CHARS) continue;
    let at;
    if (anchor < 0) {
      at = norm.indexOf(window);
    } else {
      at = norm.indexOf(window, Math.max(0, anchor - LOCAL_SPAN));
      if (at > anchor + LOCAL_SPAN) at = -1;
    }
    if (at >= 0) {
      spans.push([at, at + window.length]);
      anchor = at + window.length;
    }
    if (i + WINDOW_WORDS >= words.length) break;
  }
  return spans;
}

// Ranges [start, end) of the original text that belong to the passages, sorted and merged
export function findPassageRanges(text, excerpts) {
  const { norm, map } = normalizeWithMap(text);
  if (!norm) return [];
  const spans = [];
  for (const excerpt of excerpts || []) {
    const passage = normalizeWithMap(excerpt || "").norm;
    if (!passage) continue;
    const at = norm.indexOf(passage);
    if (at >= 0) spans.push([at, at + passage.length]);
    else spans.push(...windowSpans(norm, passage));
  }
  spans.sort((a, b) => a[0] - b[0]);
  const merged = [];
  for (const [s, e] of spans) {
    const last = merged[merged.length - 1];
    if (last && s <= last[1] + MAX_GAP) last[1] = Math.max(last[1], e);
    else merged.push([s, e]);
  }
  return merged.map(([s, e]) => [map[s], map[e - 1] + 1]);
}

const BLOCKS = new Set(["P", "LI", "TD", "TH", "TR", "H1", "H2", "H3", "H4", "H5", "H6", "DIV", "PRE",
  "BLOCKQUOTE", "SECTION", "ARTICLE", "UL", "OL", "TABLE", "FIGCAPTION", "BODY"]);

function blockOf(node, root) {
  for (let el = node.parentNode; el && el !== root; el = el.parentNode) {
    if (BLOCKS.has(el.nodeName)) return el;
  }
  return root;
}

// Removes the marks added by highlightPassages and joins the text back
export function clearHighlights(root, className = "dv-mark") {
  if (!root) return;
  for (const mark of root.querySelectorAll(`mark.${className}`)) {
    mark.replaceWith(...mark.childNodes);
  }
  root.normalize();
}

// Wraps the passages found under root in <mark class=className>; returns the marks in reading order.
// Running it again gives the same result (earlier marks are removed first).
export function highlightPassages(root, excerpts, className = "dv-mark") {
  if (!root || !(excerpts || []).length) return [];
  clearHighlights(root, className);
  const doc = root.ownerDocument;
  const walker = doc.createTreeWalker(root, 4 /* NodeFilter.SHOW_TEXT */, {
    acceptNode: (n) => (n.parentNode && ["SCRIPT", "STYLE"].includes(n.parentNode.nodeName) ? 2 : 1),
  });
  // Text of the nodes, with a space between blocks (paragraphs, cells) but not
  // inside one, where a word can be split over two runs of formatting
  const nodes = [];
  let text = "";
  let block = null;
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const b = blockOf(n, root);
    if (block !== null && b !== block) text += " ";
    block = b;
    nodes.push({ node: n, start: text.length });
    text += n.nodeValue;
  }
  const ranges = findPassageRanges(text, excerpts);
  if (!ranges.length) return [];

  const marks = [];
  for (const { node, start } of nodes) {
    const end = start + node.nodeValue.length;
    const local = ranges
      .filter(([s, e]) => s < end && e > start)
      .map(([s, e]) => [Math.max(s, start) - start, Math.min(e, end) - start]);
    const wrapped = [];
    // From the end: splitting there keeps the earlier offsets of the node valid
    for (let i = local.length - 1; i >= 0; i--) {
      const [s, e] = local[i];
      if (!node.nodeValue.slice(s, e).trim()) continue;
      if (e < node.nodeValue.length) node.splitText(e);
      const part = s > 0 ? node.splitText(s) : node;
      const mark = doc.createElement("mark");
      mark.className = className;
      part.parentNode.insertBefore(mark, part);
      mark.appendChild(part);
      wrapped.unshift(mark);
    }
    marks.push(...wrapped);
  }
  return marks;
}
