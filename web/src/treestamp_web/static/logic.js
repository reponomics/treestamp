// Pure decisions for the page: no DOM, no fetch. Tested with `node --test`.

export const DEFAULT_DOCUMENT = "README.md";
export const ACCEPTED = "Accepted forms: owner/repo, github.com/owner/repo, or any https://github.com/owner/repo link. The editor reads the default branch.";
export const validTreestampId = value => typeof value === "string" && value.length > 0 && !/[^A-Za-z0-9_.-]/.test(value);
export function generateTreestampId(random = globalThis.crypto) {
  const bytes = random.getRandomValues(new Uint8Array(4));
  return "tree-" + [...bytes].map(byte => "abcdefghijklmnopqrstuvwxyz234567"[byte & 31]).join("");
}

export function draftId(state) {
  return Object.hasOwn(state, "draft_id") ? state.draft_id : state.source?.id ?? null;
}

export function sourceQueryMatches(query, source) {
  if (query.has("region")) return /^[1-9][0-9]*$/.test(query.get("region")) && Number(query.get("region")) === source.region && !query.has("id");
  return (query.get("id") ?? undefined) === source.id && !(source.region !== undefined && source.id === undefined);
}

// ---------- keyboard navigation (matches the TUI's Cursor)

function treeParent(rows, index, expanded) {
  const row = rows[index];
  if (row.path && row.files + row.dirs > 0 && expanded.includes(row.path)) {
    return { index, operation: "collapse" };
  }
  for (let parent = index - 1; parent >= 0; parent--) {
    if (rows[parent].depth < row.depth) return { index: parent };
  }
  return { index };
}

function treeChild(rows, index, expanded) {
  const row = rows[index];
  if (row.path && !expanded.includes(row.path)) return { index, operation: "expand" };
  const child = rows[index + 1];
  return { index: child && child.depth > row.depth ? index + 1 : index };
}

export function treeNavigation(rows, expanded, index, key, pageSize = 1) {
  const steps = { ArrowUp: -1, ArrowDown: 1, Home: -rows.length, End: rows.length, PageUp: -pageSize, PageDown: pageSize };
  if (key in steps) return { index: Math.max(0, Math.min(rows.length - 1, index + steps[key])) };
  if (key === "ArrowLeft") return treeParent(rows, index, expanded);
  const row = rows[index];
  if (row.kind !== "dir") return { index };
  if (key === " " && row.path) return { index, operation: "toggle" };
  if (key === "ArrowRight") return treeChild(rows, index, expanded);
  return { index };
}

// ---------- settings

// Source selection belongs to Open/New; presentation changes edit the draft.
export function previewParams(values) {
  const params = new URLSearchParams();
  params.set("root", String(values.root || "."));
  params.set("document", String(values.document || ""));
  if (values.region) params.set("region", values.region);
  else if (values.id) params.set("id", values.id);
  return params;
}

// An unchanged display of a byte path retains the complete source identity.
export function sourceSelection(values, original = {}) {
  const preserve = (text, path) => path && typeof path !== "string" && text === displayPath(path) ? path : text;
  return {
    root: preserve(String(values.root || "."), original.root),
    document: preserve(String(values.document || ""), original.document),
    ...(values.region ? { region: Number(values.region) } : values.id ? { id: values.id } : {}),
  };
}

export function settingsFromValues(base, values) {
  return { ...base, style: values.style, show_counts: Boolean(values.show_counts), attribution: Boolean(values.attribution), align_annotations: Boolean(values.align_annotations) };
}

export function valuesFromQuery(query) {
  for (const key of query.keys()) {
    if (!["root", "document", "id", "region"].includes(key)) throw new Error(`Unsupported document option: ${key}`);
  }
  const values = {};
  if (query.has("root")) values.root = query.get("root");
  if (query.has("document")) values.document = query.get("document");
  if (query.has("id")) {
    values.id = query.get("id");
    if (!validTreestampId(values.id)) throw new Error("Invalid treestamp ID.");
  }
  if (query.has("region")) {
    const region = query.get("region");
    if (query.has("id") || !/^[1-9][0-9]*$/.test(region) || !Number.isSafeInteger(Number(region))) throw new Error("Invalid treestamp selection.");
    values.region = Number(region);
  }
  return values;
}

export function valuesFromSettings(settings) {
  return { root: displayPath(settings.root), style: settings.style, show_counts: settings.show_counts, attribution: Boolean(settings.attribution), align_annotations: Boolean(settings.align_annotations) };
}

// A DOM identity is independent of replacement characters in a displayed byte name.
export function pathKey(value) {
  return typeof value === "string" ? value : `/git/${value.git_bytes}`;
}

export function displayPath(value) {
  if (typeof value === "string") return value;
  return new TextDecoder().decode(Uint8Array.from(value.git_bytes.match(/../g) || [], hex => parseInt(hex, 16)));
}

// ---------- state in the URL fragment

export function encodeState(state) {
  const bytes = new TextEncoder().encode(JSON.stringify(state));
  let binary = "";
  bytes.forEach((b) => { binary += String.fromCharCode(b); });
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

// Deeper states would overflow JSON.stringify when the session is restored.
export const MAX_STATE_DEPTH = 32;

function withinDepth(value) {
  const pending = [[value, 0]];
  while (pending.length) {
    const [item, depth] = pending.pop();
    if (item === null || typeof item !== "object") continue;
    if (depth >= MAX_STATE_DEPTH) return false;
    for (const child of Object.values(item)) pending.push([child, depth + 1]);
  }
  return true;
}

export function decodeState(text) {
  try {
    const binary = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
    const bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
    const parsed = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) && withinDepth(parsed) ? parsed : null;
  } catch (_) {
    return null;
  }
}

// /owner/repo, /owner/repo@sha, with optional #s=state.
export function parseRoute(pathname, hash) {
  const match = pathname.match(/^\/([^/@]+)\/([^/@]+)(?:@([0-9a-f]{40}))?\/?$/);
  if (!match) return null;
  const saved = hash.startsWith("#s=") ? decodeState(hash.slice(3)) : null;
  return { owner: match[1], repo: match[2], sha: match[3] || null, saved };
}

// The address to show for a response: path and query only, on this origin.
export function addressFor(permalink, state, origin) {
  const target = new URL(permalink, origin);
  return `${target.pathname}${target.search}#s=${encodeState(state)}`;
}

// Validate a complete candidate before the page replaces its accepted draft.
function validPath(value) {
  return typeof value === "string" || Boolean(value && typeof value.git_bytes === "string" && /^(?:[0-9a-f]{2})+$/.test(value.git_bytes));
}

function validSettings(settings) {
  return Boolean(settings) && ["unicode", "ascii", "ascii-plus"].includes(settings.style) && typeof settings.show_counts === "boolean"
    && (settings.attribution === undefined || typeof settings.attribution === "boolean")
    && (settings.align_annotations === undefined || typeof settings.align_annotations === "boolean") && validPath(settings.root);
}

export function isDisplayableSession(saved) {
  const source = saved?.source;
  return Boolean(source && validPath(source.root) && validPath(source.document)
    && (source.id === undefined || validTreestampId(source.id))
    && (source.region === undefined || Number.isSafeInteger(source.region) && source.region > 0)
    && ["draft_id", "initial_id"].every(key => saved[key] === undefined || saved[key] === null || validTreestampId(saved[key]))
    && validSettings(saved.curation?.settings));
}

export function isPristineExampleState(saved, bundled) {
  if (!isDisplayableSession(saved)) return false;
  const opening = saved.source.id ?? null;
  const initial = Object.hasOwn(saved, "initial_id") ? saved.initial_id : opening;
  if (draftId(saved) !== opening || initial !== opening) return false;
  const comparable = state => {
    const value = structuredClone(state);
    delete value.source.id;
    delete value.draft_id;
    delete value.initial_id;
    return JSON.stringify(value, (_key, item) => item && typeof item === "object" && !Array.isArray(item)
      ? Object.fromEntries(Object.entries(item).sort(([a], [b]) => a.localeCompare(b))) : item);
  };
  return comparable(saved) === comparable(bundled);
}

export function capturedValues(saved) {
  return isDisplayableSession(saved) ? { ...valuesFromSettings(saved.curation.settings), ...(saved.source.id ? { id: saved.source.id } : {}) } : null;
}

function validRow(row) {
  return row && validPath(row.path) && typeof row.name === "string"
    && ["dir", "file", "symlink", "gitlink"].includes(row.kind)
    && Number.isInteger(row.depth) && row.depth >= 0 && row.depth < 1024;
}

function validatePreviewOutput(data) {
  if (!data || typeof data.region !== "string" || !data.region.startsWith("<!-- treestamp:start")) {
    throw new Error("The replacement tree has no valid output. Your previous tree is unchanged.");
  }
}

function validatePreviewSettings(data) {
  const paths = data?.state?.curation;
  if (!validSettings(paths?.settings) || !validPath(data.root) || !validPath(data.document)
      || ![paths.expanded, paths.hidden, paths.annotations].every(Array.isArray)) {
    throw new Error("The replacement tree has invalid editing settings. Your previous tree is unchanged.");
  }
}

const INCOMPLETE = "The replacement tree is incomplete. Your previous tree is unchanged.";

function validatePreviewSource(data) {
  if (!data.repository || ![data.repository.owner, data.repository.name, data.repository.url, data.ref?.commit, data.permalink].every(value => typeof value === "string")
      || !isDisplayableSession(data.state)
      || !Array.isArray(data.rows) || !data.rows.length || !data.rows.every(validRow)) {
    throw new Error(INCOMPLETE);
  }
}

const GITHUB_OWNER = /^[A-Za-z0-9][A-Za-z0-9-]*$/;
const GITHUB_REPOSITORY_NAME = /^[A-Za-z0-9_.-]+$/;
const COMMIT_ID = /^[0-9a-f]{40}$/;

// A public base URL makes the permalink absolute, so only its query is used.
function sessionAddress(data, origin) {
  const { owner, name, url } = data.repository;
  const commit = data.ref.commit;
  let target;
  try { target = new URL(data.permalink, origin); } catch (_) { throw new Error(INCOMPLETE); }
  const path = `/${owner}/${name}@${commit}`;
  if (!GITHUB_OWNER.test(owner) || !GITHUB_REPOSITORY_NAME.test(name) || !COMMIT_ID.test(commit)
      || url !== `https://github.com/${owner}/${name}` || target.pathname !== path
      || !sourceQueryMatches(target.searchParams, data.state.source)) {
    throw new Error(INCOMPLETE);
  }
  return `${path}${target.search}#s=${encodeState(data.state)}`;
}

export function preparePreview(data, origin) {
  validatePreviewOutput(data);
  validatePreviewSettings(data);
  validatePreviewSource(data);
  return {
    rows: data.rows.map(row => ({ ...row, identity: row.path, path: pathKey(row.path) })),
    address: sessionAddress(data, origin),
  };
}

// ---------- requests

function pathIdentity(key) {
  return key?.startsWith("/git/") ? { git_bytes: key.slice(5) } : key || "";
}

export function opBody(editor, settings, reveal, type, path, text) {
  return {
    owner: editor.owner,
    repo: editor.repo,
    ref: editor.ref,
    root: editor.root,
    document: editor.document,
    ...(editor.state.source?.id ? { id: editor.state.source.id } : {}),
    ...(editor.state.source?.region ? { region: editor.state.source.region } : {}),
    state: { ...editor.state, curation: { ...editor.state.curation, settings } },
    reveal: Boolean(reveal),
    op: { type, path: editor.rows?.find(row => row.path === path)?.identity ?? pathIdentity(path), text: text || "" },
  };
}

// ---------- messages

export function hintFor(code, status) {
  if (code === "snapshot_unavailable") return "This temporary snapshot is no longer available. Copy your current tree before reloading. Load the repository URL again to open its current public HEAD.";
  if (code === "root_not_found") return "Choose a folder from the repository tree. Your previous tree is unchanged.";
  if (code === "document_has_no_treestamp") return "Choose another document to load.";
  if (code === "curation") return "Your previous tree is unchanged. Check the reported entry or choose another subtree.";
  if (status === 400 && code === "invalid_link") return ACCEPTED;
  if (code === "state_too_large") return "This tree has more folds, hidden entries, and notes than the editor can send at once.";
  if (status === 404) return "Only public repositories can be opened, and only their default branch. Check the spelling.";
  if (status === 413) return "Large repositories can be curated locally with the treestamp command instead.";
  if (status === 503) return "GitHub is unavailable or the shared request budget is used up. Try again in a few minutes.";
  return "";
}

// The landing page shows a failure in place of the field's label, so known
// failures get one short line; anything else keeps the service's message.
const ENTRY_ERRORS = {
  invalid_link: "Use owner/repo or a github.com link",
  not_found: "Not found, or not a public repository",
  too_large: "Too large for the web editor",
  upstream_unavailable: "GitHub is unavailable. Try again shortly",
  upstream_timeout: "GitHub did not respond. Try again",
};

export function entryErrorText(code, message) {
  return Object.hasOwn(ENTRY_ERRORS, code) ? ENTRY_ERRORS[code] : message;
}

// ---------- the output region

function regionHeaderEnd(lines) {
  let headEnd = Math.min(1, lines.length);
  while (headEnd < lines.length && !lines[headEnd].trim()) headEnd++;
  if (lines[headEnd] && lines[headEnd].startsWith("<!-- treestamp:config")) {
    const close = lines.findIndex((line, index) => index > headEnd && line.replace(/\r$/, "") === "-->");
    if (close !== -1) headEnd = close + 1;
  }
  return headEnd;
}

// The region as display segments: the marker and config lines are quiet, the tree is not.
// Concatenating the segments' text reproduces the input exactly; only emphasis differs.
export function regionSegments(text) {
  const lines = text.split("\n");
  const headEnd = regionHeaderEnd(lines);
  let tailStart = lines.length;
  for (let i = lines.length - 1; i >= headEnd; i--) {
    if (lines[i].startsWith("<!-- treestamp:end")) { tailStart = i; break; }
  }
  const join = (from, to) => lines.slice(from, to).join("\n") + (to < lines.length && to > from ? "\n" : "");
  return [
    { text: join(0, headEnd), quiet: true },
    { text: join(headEnd, tailStart), quiet: false },
    { text: lines.slice(tailStart).join("\n"), quiet: true },
  ].filter((segment) => segment.text);
}

// ---------- rows

export function rowName(row) {
  return row.kind === "dir" ? `${row.name}/` : row.name;
}

export function rowSuffix(row) {
  if (row.kind === "gitlink") return "[gitlink]";
  if (row.kind === "symlink") return `-> ${row.target === null || row.target === undefined ? "null" : row.target}`;
  return "";
}
