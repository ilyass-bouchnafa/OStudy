import React, { useState } from "react";
import { ChevronDown, ChevronRight, Network } from "lucide-react";

// Mind map: the subject, its main notions (one colored card each) and their
// parts, which open and close. Every node shows the page it comes from.

const COLORS = ["#6366f1", "#0ea5e9", "#16a34a", "#d97706", "#db2777", "#7c3aed", "#0d9488", "#dc2626"];

function Node({ node, path, closed, onToggle, renderSource }) {
  const hasChildren = node.children?.length > 0;
  const open = hasChildren && !closed.has(path);
  return (
    <li className="mm-node">
      <div className="mm-row">
        {hasChildren ? (
          <button className="mm-toggle" onClick={() => onToggle(path)} aria-expanded={open}
                  title={open ? "Hide its parts" : "Show its parts"}>
            {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          </button>
        ) : <span className="mm-dot" />}
        <span className="mm-label">{node.label}</span>
        {renderSource(node.source)}
      </div>
      {open && (
        <ul className="mm-children">
          {node.children.map((child, i) => (
            <Node key={i} node={child} path={`${path}.${i}`} closed={closed} onToggle={onToggle} renderSource={renderSource} />
          ))}
        </ul>
      )}
    </li>
  );
}

export default function MindMap({ map, renderSource }) {
  const [closed, setClosed] = useState(() => new Set());
  const toggle = (path) => setClosed(c => {
    const next = new Set(c);
    if (next.has(path)) next.delete(path); else next.add(path);
    return next;
  });
  const allPaths = [];
  const collect = (nodes, prefix) => nodes.forEach((n, i) => {
    const path = `${prefix}${i}`;
    if (n.children?.length) { allPaths.push(path); collect(n.children, `${path}.`); }
  });
  collect(map.branches, "");
  const anyClosed = closed.size > 0;

  return (
    <div className="mm">
      <div className="mm-head">
        <span className="mm-title"><Network size={14} /> {map.title}</span>
        <button className="edit-btn" onClick={() => setClosed(anyClosed ? new Set() : new Set(allPaths))}>
          {anyClosed ? "Open all" : "Close all"}
        </button>
      </div>
      <div className="mm-branches">
        {map.branches.map((branch, i) => (
          <div key={i} className="mm-branch" style={{ "--mm-color": COLORS[i % COLORS.length] }}>
            <ul className="mm-root">
              <Node node={branch} path={`${i}`} closed={closed} onToggle={toggle} renderSource={renderSource} />
            </ul>
          </div>
        ))}
      </div>
      <style>{`
        .mm { display: flex; flex-direction: column; gap: 12px; }
        .mm-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
        .mm-title {
          display: inline-flex; align-items: center; gap: 6px; font-family: var(--font-display); font-weight: 600;
          font-size: 15px; color: var(--text); padding: 6px 14px; border-radius: 999px; background: var(--accent-glow);
          border: 1px solid var(--border-hi);
        }
        .mm-head .edit-btn { padding: 3px 10px; }
        .mm-branches { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 10px; }
        .mm-branch {
          border: 1px solid var(--border-hi); border-top: 3px solid var(--mm-color); border-radius: 10px;
          padding: 8px 10px; background: var(--surface);
        }
        .mm-root, .mm-children { list-style: none; margin: 0; padding: 0; }
        .mm-children { margin-left: 9px; padding-left: 10px; border-left: 1.5px solid color-mix(in srgb, var(--mm-color) 35%, transparent); }
        .mm-node { margin: 3px 0; }
        .mm-row { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; font-size: 13px; color: var(--text-2); }
        .mm-root > .mm-node > .mm-row { font-weight: 600; font-size: 14px; color: var(--text); }
        .mm-root > .mm-node > .mm-row .mm-label { color: var(--mm-color); }
        .mm-toggle {
          display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px; border-radius: 4px;
          border: none; background: none; color: var(--text-3); cursor: pointer; flex-shrink: 0;
        }
        .mm-toggle:hover { background: var(--surface-2); color: var(--mm-color); }
        .mm-dot { width: 6px; height: 6px; border-radius: 3px; background: var(--mm-color); opacity: 0.6; margin: 0 6px; flex-shrink: 0; }
        .mm .source-chip { padding: 0 6px 0 2px; font-size: 10.5px; height: 18px; }
        .mm .source-file, .mm .source-chip-icon { display: none; }
      `}</style>
    </div>
  );
}
