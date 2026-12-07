// Frame shared by the viewers: side panel, toolbar, notes and states
export const VIEWER_CSS = `
  .pv-backdrop {
    position: fixed; inset: 0; z-index: 60;
    background: rgba(15, 15, 26, 0.32);
    display: flex; justify-content: flex-end;
  }
  .pv-panel {
    width: min(860px, 100%); height: 100%;
    background: var(--surface-2); border-left: 1px solid var(--border-hi);
    display: flex; flex-direction: column;
    box-shadow: -12px 0 32px rgba(15, 15, 26, 0.1);
  }
  .pv-header {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 10px 14px; background: var(--surface); border-bottom: 1px solid var(--border);
  }
  .pv-title { font-weight: 600; font-size: 14px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .pv-tools { display: flex; align-items: center; gap: 2px; flex-shrink: 0; }
  .pv-btn {
    display: inline-flex; align-items: center; justify-content: center;
    width: 30px; height: 30px; border: none; border-radius: 6px; background: none;
    color: var(--text-2); cursor: pointer;
  }
  .pv-btn:hover:not(:disabled) { background: var(--surface-2); color: var(--accent-2); }
  .pv-btn:disabled { opacity: 0.3; cursor: default; }
  .pv-page { font-size: 13px; color: var(--text-2); min-width: 64px; text-align: center; display: inline-flex; gap: 6px; align-items: center; justify-content: center; }
  .pv-back {
    border: 1px solid var(--border-hi); border-radius: 999px; background: var(--surface);
    font: inherit; font-size: 11px; padding: 0 7px; color: var(--accent-2); cursor: pointer;
  }
  .pv-note { font-size: 12px; color: var(--amber); padding: 6px 14px; background: rgba(217,119,6,0.08); }
  .pv-note--ocr { color: var(--text-2); background: var(--surface-2); }
  .pv-ocr-text {
    margin: 6px 0 2px; padding: 6px 10px; border-left: 3px solid rgba(250, 204, 21, 0.8); background: var(--surface);
    color: var(--text); white-space: pre-line; max-height: 140px; overflow-y: auto;
  }
  .pv-body { flex: 1; overflow: auto; padding: 16px; }
  .pv-loading { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; min-height: 200px; min-width: 200px; color: var(--text-3); }
  .pv-spin { animation: pvSpin 0.9s linear infinite; }
  @keyframes pvSpin { to { transform: rotate(360deg); } }
  .pv-error { display: flex; align-items: center; gap: 8px; color: var(--red); font-size: 13px; padding: 12px; }
  @media (max-width: 560px) {
    .pv-header { flex-wrap: wrap; }
    .pv-body { padding: 8px; }
  }
`;
