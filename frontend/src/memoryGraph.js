// The memory as three rings, for components/MemoryGraph.jsx: the synthesis (L3) at the centre, the
// notes and facts (L2) around it, the traces (L1) outside. Each sheet has its sector, wide enough
// for its traces; a note or a fact sits in the sector of its sheet, a trace in the sector of what
// rests on it (else in "recent"), so that the links stay short.

export const SHEETS = ["profile", "preferences", "knowledge", "recent"];
const NOTE_SHEET = { level: "profile", difficulty: "profile", explanation: "preferences", format: "preferences", about: "profile" };
export const RADIUS = { sheet: 34, fact: 92, trace: 146 };
const MIN_SECTOR = 55;

const point = (radius, degrees) => {
  const a = ((degrees - 90) * Math.PI) / 180;      // 0 is the top, clockwise
  return { x: Math.round(radius * Math.cos(a) * 10) / 10, y: Math.round(radius * Math.sin(a) * 10) / 10 };
};

export function memoryGraph({ traces = [], facts = [], notes = [] }) {
  const second = [
    ...notes.map(n => ({ id: `note-${n.id}`, kind: "note", sheet: NOTE_SHEET[n.category] || "profile", data: n,
                         rests: new Set(n.evidence.map(e => e.ref)) })),
    ...facts.map(f => ({ id: `fact-${f.drive_id}-${f.notion}`, kind: "fact", sheet: "knowledge", data: f,
                         rests: new Set(traces.filter(x => (x.kind === "quiz" || x.kind === "flashcard")
                           && x.notion === f.notion && (x.drive_id || null) === (f.drive_id || null)).map(x => x.ref)) })),
  ];
  const first = traces.map(x => {
    const parent = second.find(s => s.rests.has(x.ref));
    return { id: x.ref, kind: "trace", data: x, parent, sheet: parent?.sheet || "recent" };
  });

  const share = Object.fromEntries(SHEETS.map(s => [s, first.filter(n => n.sheet === s).length
                                                      + 2 * second.filter(n => n.sheet === s).length]));
  const all = SHEETS.reduce((sum, s) => sum + share[s], 0) || 1;
  const free = 360 - MIN_SECTOR * SHEETS.length;
  const nodes = [];
  const sectors = [];
  let start = 0;
  for (const sheet of SHEETS) {
    const width = MIN_SECTOR + (share[sheet] / all) * free;
    const middle = start + width / 2;
    sectors.push({ sheet, start, end: start + width });
    nodes.push({ id: sheet, kind: "sheet", sheet, ...point(RADIUS.sheet, middle) });
    const spread = (list, radius) => list.forEach((node, i) => {
      const angle = start + ((i + 1) / (list.length + 1)) * width;
      // Many traces: two rows, so that they stay apart
      const out = radius === RADIUS.trace && list.length > 12 && i % 2 ? 14 : 0;
      nodes.push({ id: node.id, kind: node.kind, sheet, data: node.data, ...point(radius + out, angle) });
    });
    const here = second.filter(n => n.sheet === sheet);
    spread(here, RADIUS.fact);
    // The traces of one note or fact stay side by side, in front of it
    const order = new Map(here.map((n, i) => [n.id, i]));
    spread(first.filter(n => n.sheet === sheet).sort((a, b) => (order.get(a.parent?.id) ?? 99) - (order.get(b.parent?.id) ?? 99)),
           RADIUS.trace);
    start += width;
  }

  const shown = new Set(first.map(n => n.id));
  const links = second.flatMap(n => [
    { from: n.sheet, to: n.id },
    ...[...n.rests].filter(ref => shown.has(ref)).map(ref => ({ from: n.id, to: ref })),
  ]);
  // The traces nothing rests on yet still belong to the recent work
  links.push(...first.filter(n => !n.parent).map(n => ({ from: "recent", to: n.id })));
  return { nodes, links, sectors };
}

// What lights up with a node: what it rests on, and what rests on it
export function connected(id, links) {
  const reached = new Set([id]);
  const follow = (from, to) => {
    const queue = [id];
    while (queue.length) {
      const at = queue.pop();
      for (const link of links) {
        if (link[from] === at && !reached.has(link[to])) { reached.add(link[to]); queue.push(link[to]); }
      }
    }
  };
  follow("from", "to");
  follow("to", "from");
  return reached;
}
