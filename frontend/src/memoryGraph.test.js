import { connected, memoryGraph, RADIUS, SHEETS } from "./memoryGraph";

const trace = (ref, more = {}) => ({ ref, kind: "question", notion: "César", drive_id: "c", ...more });
const memory = {
  traces: [trace("T1"), trace("T2"), trace("E1", { kind: "quiz" }), trace("T3", { notion: "SQL" })],
  notes: [{ id: 7, category: "difficulty", evidence: [{ ref: "T1" }, { ref: "T2" }, { ref: "T99" }] }],
  facts: [{ drive_id: "c", notion: "César" }],
};
const at = (graph, id) => graph.nodes.find(n => n.id === id);
const distance = (n) => Math.round(Math.hypot(n.x, n.y));

test("the synthesis is at the centre, the notes and facts around it, the traces outside", () => {
  const graph = memoryGraph(memory);
  expect(graph.nodes.filter(n => n.kind === "sheet").map(n => n.id)).toEqual(SHEETS);
  expect(distance(at(graph, "profile"))).toBe(RADIUS.sheet);
  expect(distance(at(graph, "note-7"))).toBe(RADIUS.fact);
  expect(distance(at(graph, "T1"))).toBe(RADIUS.trace);
  expect(graph.sectors[0].start).toBe(0);
  expect(Math.round(graph.sectors[3].end)).toBe(360);
});

test("a trace sits in the sector of what rests on it, the others in recent", () => {
  const graph = memoryGraph(memory);
  expect(["T1", "E1", "T3"].map(id => at(graph, id).sheet)).toEqual(["profile", "knowledge", "recent"]);
});

test("links go from a sheet to its notes and from a note to its evidence still shown", () => {
  expect(memoryGraph(memory).links).toEqual([
    { from: "profile", to: "note-7" }, { from: "note-7", to: "T1" }, { from: "note-7", to: "T2" },
    { from: "knowledge", to: "fact-c-César" }, { from: "fact-c-César", to: "E1" },
    { from: "recent", to: "T3" },                     // nothing rests on it yet: recent work
  ]);
});

test("a trace lights up what rests on it, not its neighbours; a sheet, everything under it", () => {
  const { links } = memoryGraph(memory);
  expect([...connected("T1", links)].sort()).toEqual(["T1", "note-7", "profile"]);
  expect([...connected("profile", links)].sort()).toEqual(["T1", "T2", "note-7", "profile"]);
});

test("fifty traces never share a place, and an empty memory keeps its four sheets", () => {
  const many = memoryGraph({ traces: Array.from({ length: 50 }, (_, i) => trace(`T${i}`)) });
  expect(new Set(many.nodes.map(n => `${n.x},${n.y}`)).size).toBe(54);
  expect(memoryGraph({}).nodes).toHaveLength(4);
});
