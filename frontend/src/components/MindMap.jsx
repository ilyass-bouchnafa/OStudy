import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useT } from "../i18n";
import {
  ChevronLeft, ChevronRight, ChevronsDownUp, ChevronsUpDown, Crosshair, Maximize2, Minimize2, Minus, Network, Plus,
} from "lucide-react";

// Mind map drawn as a tree from left to right: the subject, its main notions,
// then their parts. It opens one level at a time (the round button on a
// node's right edge), moves with the mouse and zooms. A click on a node shows
// the page it comes from, below the map.

// Calm hues of the brand family (both themes); a branch is also told by its place and label
const COLORS = [1, 2, 3, 4, 5, 6].map(n => `var(--branch-${n})`);
const TEXT_MAX = 210;               // text width before it wraps (px)
const PAD_X = 14, PAD_Y = 8, LINE = 18, MAX_LINES = 3;
const TOGGLE_ROOM = 10;            // the button of a node with parts covers its right edge, not its text
const GAP_X = 70, GAP_Y = 10, MARGIN = 28;
const ZOOM_MIN = 0.3, ZOOM_MAX = 2;

let context;
function textWidth(text, bold, size) {
  if (context === undefined) {
    try {
      context = document.createElement("canvas").getContext("2d");
    } catch {
      context = null;
    }
  }
  if (!context) return text.length * size * 0.56;
  context.font = `${bold ? 600 : 400} ${size}px 'DM Sans', sans-serif`;
  return context.measureText(text).width;
}

// The map as a tree with ids ("r", "0", "0.1"...), each node's size, and its branch color
function buildTree(map) {
  const make = (node, id, depth, color) => {
    const size = depth === 0 ? 15 : depth === 1 ? 13.5 : 13;
    const width = textWidth(node.label, depth <= 1, size);
    const lines = Math.min(MAX_LINES, Math.max(1, Math.ceil(width / TEXT_MAX)));
    return {
      id, depth, color, label: node.label, source: node.source,
      w: Math.ceil(Math.min(width, TEXT_MAX)) + 2 * PAD_X + 2 + (node.children?.length ? TOGGLE_ROOM : 0), h: lines * LINE + 2 * PAD_Y,
      children: (node.children || []).map((c, i) => make(c, depth === 0 ? `${i}` : `${id}.${i}`, depth + 1,
                                                       depth === 0 ? COLORS[i % COLORS.length] : color)),
    };
  };
  return make({ label: map.title, source: null, children: map.branches }, "r", 0, "var(--teal-strong)");
}

// Positions of the visible nodes: columns by depth, each parent centred on its children
function layout(tree, open) {
  const visible = [];
  const visit = (n) => { visible.push(n); if (open.has(n.id)) n.children.forEach(visit); };
  visit(tree);
  const colW = [];
  visible.forEach(n => { colW[n.depth] = Math.max(colW[n.depth] || 0, n.w); });
  const colX = [MARGIN];
  for (let d = 1; d < colW.length; d++) colX[d] = colX[d - 1] + colW[d - 1] + GAP_X;
  const heights = new Map();
  const height = (n) => {
    let h = n.h;
    if (open.has(n.id) && n.children.length) {
      const kids = n.children.reduce((sum, c) => sum + height(c), 0) + GAP_Y * (n.children.length - 1);
      h = Math.max(h, kids);
    }
    heights.set(n.id, h);
    return h;
  };
  const total = height(tree);
  const pos = new Map();
  const place = (n, top) => {
    const h = heights.get(n.id);
    pos.set(n.id, { x: colX[n.depth], y: top + h / 2 - n.h / 2 });
    if (open.has(n.id) && n.children.length) {
      const kids = n.children.reduce((sum, c) => sum + heights.get(c.id), 0) + GAP_Y * (n.children.length - 1);
      let y = top + (h - kids) / 2;
      n.children.forEach(c => { place(c, y); y += heights.get(c.id) + GAP_Y; });
    }
  };
  place(tree, MARGIN);
  const edges = [];
  visible.forEach(n => {
    if (!open.has(n.id)) return;
    const p = pos.get(n.id);
    n.children.forEach(c => {
      const q = pos.get(c.id);
      const x1 = p.x + n.w, y1 = p.y + n.h / 2, x2 = q.x, y2 = q.y + c.h / 2, mx = (x1 + x2) / 2;
      edges.push({ id: c.id, color: c.color, d: `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}` });
    });
  });
  return {
    visible, pos, edges,
    width: colX[colX.length - 1] + colW[colW.length - 1] + MARGIN + 24, height: total + 2 * MARGIN,
  };
}

const withChildren = (tree) => {
  const ids = [];
  const visit = (n) => { if (n.children.length) { ids.push(n.id); n.children.forEach(visit); } };
  visit(tree);
  return ids;
};

export default function MindMap({ map, renderSource }) {
  const t = useT();
  const tree = useMemo(() => buildTree(map), [map]);
  const byId = useMemo(() => {
    const all = new Map();
    const visit = (n, path) => { all.set(n.id, { node: n, path }); n.children.forEach(c => visit(c, [...path, n.label])); };
    visit(tree, []);
    return all;
  }, [tree]);
  const [open, setOpen] = useState(() => new Set(["r"]));
  const [view, setView] = useState({ x: 0, y: 0, k: 1 });
  const [selected, setSelected] = useState(null);
  const [full, setFull] = useState(false);
  const viewport = useRef(null);
  const anchor = useRef(null);            // a node that must stay in place while the map grows or shrinks
  const drag = useRef(null);
  const placed = useMemo(() => layout(tree, open), [tree, open]);

  const fit = useCallback(() => {
    const el = viewport.current;
    const vw = el?.clientWidth || 0, vh = el?.clientHeight || 0;
    if (!vw || !vh) { setView({ x: 0, y: 0, k: 1 }); return; }
    const k = Math.max(ZOOM_MIN, Math.min(1, vw / placed.width, vh / placed.height));
    setView({ x: (vw - placed.width * k) / 2, y: (vh - placed.height * k) / 2, k });
  }, [placed.width, placed.height]);
  const fitRef = useRef(fit);
  fitRef.current = fit;
  const refit = useRef(true);

  useLayoutEffect(() => {
    if (refit.current) {
      refit.current = false;
      fitRef.current();
      return;
    }
    const a = anchor.current;
    anchor.current = null;
    const now = a && placed.pos.get(a.id);
    if (now) setView(v => ({ ...v, x: v.x - (now.x - a.x) * v.k, y: v.y - (now.y - a.y) * v.k }));
  }, [placed]);
  useLayoutEffect(() => { refit.current = false; fitRef.current(); }, [full]);

  useEffect(() => {
    if (!full) return undefined;
    const escape = (e) => { if (e.key === "Escape") setFull(false); };
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [full]);

  const zoom = useCallback((factor, cx, cy) => setView(v => {
    const el = viewport.current;
    const px = cx ?? (el?.clientWidth || 0) / 2, py = cy ?? (el?.clientHeight || 0) / 2;
    const k = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, v.k * factor));
    return { k, x: px - ((px - v.x) * k) / v.k, y: py - ((py - v.y) * k) / v.k };
  }), []);

  useEffect(() => {
    const el = viewport.current;
    if (!el) return undefined;
    // Ctrl + wheel zooms; the wheel alone keeps scrolling the conversation
    const wheel = (e) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      const box = el.getBoundingClientRect();
      zoom(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX - box.left, e.clientY - box.top);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, [zoom, full]);

  const toggle = (id) => {
    const p = placed.pos.get(id);
    anchor.current = p ? { id, ...p } : null;
    setOpen(o => {
      const next = new Set(o);
      if (next.has(id)) {
        [...next].forEach(other => { if (other === id || other.startsWith(`${id}.`)) next.delete(other); });
        if (id === "r") next.clear();
      } else next.add(id);
      return next;
    });
  };
  const openAll = () => { refit.current = true; setOpen(new Set(withChildren(tree))); };
  const closeAll = () => { refit.current = true; setOpen(new Set(["r"])); setSelected(null); };
  const allOpen = withChildren(tree).every(id => open.has(id));

  const down = (e) => {
    if (e.button !== 0 || e.target.closest("button")) return;
    drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const move = (e) => {
    const d = drag.current;
    if (!d) return;
    setView(v => ({ ...v, x: d.vx + e.clientX - d.x, y: d.vy + e.clientY - d.y }));
  };
  const up = () => { drag.current = null; };

  const chosen = selected && byId.get(selected);
  const content = (
    <>
      {full && <div className="mm-backdrop" onClick={() => setFull(false)} />}
      <div className={`mm${full ? " mm--full" : ""}`}>
        <div className="mm-head">
          <span className="mm-title"><Network size={14} /> {map.title}</span>
          <div className="mm-tools">
            <button className="mm-tool mm-tool--text" onClick={allOpen ? closeAll : openAll}>
              {allOpen ? <><ChevronsDownUp size={13} /> {t("Close all")}</> : <><ChevronsUpDown size={13} /> {t("Open all")}</>}
            </button>
            <span className="mm-sep" />
            <button className="mm-tool" onClick={() => zoom(1 / 1.2)} title={t("Zoom out")}><Minus size={14} /></button>
            <span className="mm-zoom">{Math.round(view.k * 100)}%</span>
            <button className="mm-tool" onClick={() => zoom(1.2)} title={t("Zoom in")}><Plus size={14} /></button>
            <button className="mm-tool" onClick={fit} title={t("Fit to the window")}><Crosshair size={14} /></button>
            <button className="mm-tool" onClick={() => setFull(f => !f)} title={full ? t("Leave full screen") : t("Full screen")}>
              {full ? <Minimize2 size={14} /> : <Maximize2 size={14} />}
            </button>
          </div>
        </div>

        <div ref={viewport} className="mm-viewport" dir="ltr"
             onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
          <div className="mm-canvas"
               style={{ width: placed.width, height: placed.height,
                        transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})` }}>
            <svg className="mm-edges" width={placed.width} height={placed.height} aria-hidden="true">
              {placed.edges.map(e => (
                <path key={e.id} d={e.d} style={{ d: `path("${e.d}")`, stroke: e.color }} />
              ))}
            </svg>
            {placed.visible.map(n => {
              const p = placed.pos.get(n.id);
              const isOpen = open.has(n.id);
              return (
                <div key={n.id} className={`mm-node mm-node--d${Math.min(n.depth, 2)}${selected === n.id ? " mm-node--on" : ""}`}
                     style={{ width: n.w, height: n.h, transform: `translate(${p.x}px, ${p.y}px)`, "--c": n.color }}>
                  <button className={`mm-label${n.children.length ? " mm-label--parts" : ""}`} title={n.label}
                          onClick={() => setSelected(s => (s === n.id || n.id === "r" ? null : n.id))}>
                    {n.label}
                  </button>
                  {n.children.length > 0 && (
                    <button className={`mm-toggle${isOpen ? " mm-toggle--open" : ""}`} onClick={() => toggle(n.id)}
                            aria-expanded={isOpen} title={isOpen ? t("Hide its parts") : t("Show its parts")}>
                      {isOpen ? <ChevronLeft size={12} /> : <><span>{n.children.length}</span><ChevronRight size={11} /></>}
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        <div className="mm-foot">
          {chosen ? (
            <div className="mm-detail" style={{ "--c": chosen.node.color }}>
              <span className="mm-path">{chosen.path.join(" › ")} ›</span>
              <strong>{chosen.node.label}</strong>
              {chosen.node.source && renderSource(chosen.node.source)}
            </div>
          ) : (
            <span className="mm-hint">{t("Click a notion to see its page · drag to move · Ctrl + wheel to zoom")}</span>
          )}
        </div>
      </div>
      <style>{`
        .mm {
          display: flex; flex-direction: column; border: 1px solid var(--border); border-radius: 14px;
          background: var(--surface); overflow: hidden; width: 100%;
        }
        .mm--full { position: fixed; inset: 24px; z-index: 1001; width: auto; box-shadow: 0 24px 80px var(--shadow-tint); }
        .mm-backdrop { position: fixed; inset: 0; z-index: 1000; background: var(--overlay); }
        .mm-head {
          display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 10px 12px;
          border-bottom: 1px solid var(--border);
        }
        .mm-title {
          display: inline-flex; align-items: center; gap: 6px; min-width: 0; font-family: var(--font-display);
          font-weight: 600; font-size: 14px; color: var(--text);
        }
        .mm-title svg { color: var(--accent); flex-shrink: 0; }
        .mm-tools { display: flex; align-items: center; gap: 2px; flex-shrink: 0; }
        .mm-tool {
          display: inline-flex; align-items: center; justify-content: center; gap: 5px; min-width: 28px; height: 28px;
          padding: 0 6px; border: none; border-radius: 7px; background: none; color: var(--text-2); cursor: pointer;
          font: inherit; font-size: 12px;
        }
        .mm-tool:hover { background: var(--surface-2); color: var(--accent-2); }
        .mm-tool--text { padding: 0 9px; font-weight: 500; }
        .mm-sep { width: 1px; height: 18px; background: var(--border); margin: 0 4px; }
        .mm-zoom { min-width: 38px; text-align: center; font-size: 11px; color: var(--text-3); font-variant-numeric: tabular-nums; }
        .mm-viewport {
          position: relative; height: 440px; overflow: hidden; cursor: grab; touch-action: none;
          background-color: var(--surface-2);
          background-image: radial-gradient(circle, var(--hairline) 1px, transparent 1px);
          background-size: 20px 20px;
        }
        .mm--full .mm-viewport { flex: 1; height: auto; }
        .mm-viewport:active { cursor: grabbing; }
        .mm-canvas { position: absolute; top: 0; left: 0; transform-origin: 0 0; }
        .mm-edges { position: absolute; top: 0; left: 0; overflow: visible; pointer-events: none; }
        .mm-edges path {
          fill: none; stroke-width: 2; stroke-opacity: 0.55; stroke-linecap: round;
          transition: d 0.3s cubic-bezier(0.16,1,0.3,1); animation: mm-in 0.3s ease;
        }
        .mm-node {
          position: absolute; top: 0; left: 0; display: flex; align-items: center;
          transition: transform 0.3s cubic-bezier(0.16,1,0.3,1); animation: mm-in 0.3s ease;
        }
        .mm-label {
          width: 100%; height: 100%; padding: ${PAD_Y}px ${PAD_X}px; border-radius: 12px; cursor: pointer;
          font: inherit; font-size: 13px; line-height: ${LINE}px; text-align: left; color: var(--text);
          background: var(--surface); border: 1.5px solid color-mix(in srgb, var(--c) 45%, transparent);
          box-shadow: var(--shadow-xs); overflow: hidden;
          display: -webkit-box; -webkit-line-clamp: ${MAX_LINES}; -webkit-box-orient: vertical;
          transition: box-shadow 0.15s, border-color 0.15s;
        }
        .mm-label--parts { padding-right: ${PAD_X + TOGGLE_ROOM}px; }
        .mm-label:hover { box-shadow: var(--shadow-sm); border-color: var(--c); }
        .mm-node--d0 .mm-label {
          font-size: 15px; font-weight: 600; color: var(--on-teal); background: var(--c); border-color: var(--c);
          border-radius: 14px; cursor: default;
        }
        .mm-node--d1 .mm-label {
          font-size: 13.5px; font-weight: 600; color: color-mix(in srgb, var(--c) 75%, var(--ink));
          background: color-mix(in srgb, var(--c) 12%, var(--surface));
        }
        .mm-node--on .mm-label { border-color: var(--c); box-shadow: 0 0 0 3px color-mix(in srgb, var(--c) 25%, transparent); }
        .mm-toggle {
          position: absolute; right: -12px; top: 50%; transform: translateY(-50%); z-index: 1;
          display: inline-flex; align-items: center; justify-content: center; gap: 1px; height: 22px; min-width: 22px;
          padding: 0 5px; border-radius: 11px; border: 1.5px solid var(--c); background: var(--surface);
          color: var(--c); font: inherit; font-size: 10.5px; font-weight: 700; cursor: pointer;
          box-shadow: var(--shadow-xs); transition: background 0.15s, color 0.15s;
        }
        .mm-toggle:hover, .mm-toggle--open { background: var(--c); color: var(--on-teal); }
        .mm-node--d0 .mm-toggle { border-color: var(--canvas); }
        .mm-foot {
          display: flex; align-items: center; min-height: 40px; padding: 8px 12px; border-top: 1px solid var(--border);
          font-size: 12.5px;
        }
        .mm-hint { color: var(--text-3); font-size: 11.5px; }
        .mm-detail { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; min-width: 0; }
        .mm-path { color: var(--text-3); font-size: 11.5px; }
        .mm-detail strong { color: color-mix(in srgb, var(--c) 75%, var(--ink)); }
        @keyframes mm-in { from { opacity: 0; } to { opacity: 1; } }
      `}</style>
    </>
  );
  // Full screen above everything, outside the message (whose layout would hold it)
  return full ? createPortal(content, document.body) : content;
}
