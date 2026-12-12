# Design

Treestamp produces a curated directory tree of a Git repository and maintains it inside a Markdown document or standalone SVG artifact. It ships as two released assets:

- the `treestamp` Python package on PyPI, providing the command-line interface, the terminal editor, and the pre-commit hooks
- the hosted web editor at <https://treestamp.reponomics.org>, a FastAPI service in `web/` that uses the same package and is deployed as a container on Fly.io

This document describes system boundaries, data flow, and interface contracts. The [CLI reference](cli-reference.md) describes terminal usage, [UI flow](ui-flow.md) describes browser interactions, and [UI patterns](ui-patterns.md) defines shared web controls. The [security assessment](security-assessment.md) builds on the boundaries described here.

## Product and editor boundaries

Treestamp's primary workflow is maintaining repository documentation for storage and rendering on GitHub. The local and hosted editors share document semantics: path identities, annotations, curation, and supported formatting. Given equivalent source snapshots and supported inputs, documents produced by either editor must remain usable by the other without losing those semantics. An editor's display capabilities do not define document validity; for example, SVG processing uses embedded document metadata independently of displaying the drawing.

The local interface acquires the staged index and can write files; the hosted interface acquires public GitHub content and provides exports. Acquisition and resource limits belong to those interfaces and can prevent an operation, but do not redefine the shared format. Neither interface may reject an otherwise valid document solely because preserved configuration text cannot be displayed or serialized directly; shared preparation handles the normalization described below. Checkout filters that change document bytes and GitHub API representation limits remain acquisition concerns, not evidence that different document semantics are supported.

## Actors

| Actor | Description |
| --- | --- |
| Local user | Runs the CLI or terminal editor against a checkout they control |
| Git | The local `git` executable, invoked as a subprocess to read the index and Git objects |
| Local filesystem | Holds the document Treestamp reads and, for `update` and **Write**, replaces |
| Clipboard | A native clipboard command (such as `pbcopy`) or the terminal, through OSC 52, receives copied output |
| Pre-commit and CI | Run `treestamp check` or `treestamp update` without user interaction |
| Web visitor | Uses the hosted editor in a browser |
| Hosted service | The FastAPI application, running on two Fly.io Machines |
| GitHub REST API | Supplies public repository metadata, trees, and blobs to the hosted service |
| Cloudflare and Fly.io | Provide DNS, TLS, and request routing in front of the hosted service |
| Contributor | Opens issues and pull requests; pull-request code runs in CI without secrets |
| Maintainer | Reviews and merges changes; see [GOVERNANCE.md](./GOVERNANCE.md) |
| Dependabot | Opens dependency update pull requests |
| Release Please | A GitHub App that opens release pull requests and, once they are merged, creates tags and GitHub Releases |
| GitHub Actions | Runs CI, scanning, Release Please, PyPI publication, and production deployment |
| PyPI | Distributes the package |

## Core package

The core modules are organized as follows:

| Module | Responsibility |
| --- | --- |
| `cli.py` | Parses arguments and dispatches to extraction, generation, maintenance, or the editor |
| `cli_inputs.py` | Resolves cwd-based source paths and prepares loaded or new sessions |
| `cli_maintenance.py` | Prepares automatic writes and detects notes omitted from their final output |
| `gitio.py` | Runs `git` and captures an immutable snapshot of the index |
| `sources.py` | Builds the same tree from GitHub Trees API records, without a checkout |
| `model.py`, `session.py` | Immutable tree data and the curation state (expanded, hidden, annotated) |
| `codec.py` | Renders and parses tree rows, and checks that parsing the output reproduces the authored tree |
| `maintenance.py` | Updates a printed tree against a newer snapshot, preserving curation at matching paths and entry kinds |
| `document.py` | Textual managed regions and shared atomic publication |
| `git_status.py` | Read-only Git visibility and unstaged structural differences for the terminal UI |
| `artifacts.py` | Container dispatch, source comparison/writing, and separate SVG export destinations |
| `svg_insertion.py` | Document-relative image syntax and guarded insertion referencing an already saved SVG |
| `svg_staging.py` | Targeted SVG path inclusion, guarded regeneration, and explicit staging of the saved export |
| `svg_metadata.py` | Bounded XML metadata and complete base64 textual payload |
| `svg_layout.py`, `svg.py` | Independent visual-style layouts and static SVG serialization |
| `editor.py`, `tui.py`, `tui_dialogs.py`, `tui_export.py`, `tui_svg_link.py`, `tui_insert.py` | The Textual terminal editor |

### Local actions

Local source acquisition captures an immutable Git index snapshot. The editor derives curation state from that snapshot and an optional loaded document; subsequent edits do not reread the filesystem tree. The terminal SVG export flow can construct a new snapshot containing only its saved path after explicit consent; it does not recapture unrelated index changes. Stored paths are repository-relative, while displayed paths are relative to the selected subtree. Document operations stay within the selected repository and reject symlink traversal and submodule-boundary crossings.

Document reads locate a Markdown marked region or SVG metadata payload and validate its tree and metadata. Loading into an editor applies automatic maintenance against the snapshot and retains unmatched notes for explicit transfer decisions. Extraction reads the stored region without acquiring a source snapshot. The [CLI reference](cli-reference.md) defines how commands choose these operations and handle unmatched notes.

Writes render a replacement region while preserving surrounding bytes and supported document formatting. Preparation records the destination's content; publication refuses the write if that content has changed. A temporary file in the same directory replaces the destination atomically. The terminal editor updates its loaded document, or inserts a new Markdown treestamp into a selected existing text document at a selected source line. Insertion captures the document before line selection and uses the same conflict-checked publication path; only a successful write adopts the destination. Draft edits remain in memory until exported or written.

Document discovery uses existing filesystem entries intersected with Git's indexed paths and non-ignored untracked paths, including ancestors needed to reach tracked exceptions to ignore rules. Discovery does not define load/write permission: explicit repository-owned untracked or ignored documents remain valid inputs and destinations. Informational terminal notices distinguish untracked artifacts from unstaged structural differences under the selected tree root. These read-only Git queries do not change the index or the session snapshot. Missing working files remain part of the index-derived tree but cannot serve as existing document destinations.

Clipboard output uses a native clipboard command from `PATH`, falling back to terminal OSC 52.

SVG source writes regenerate the complete artifact from its embedded document and appearance, while text source writes preserve surrounding prose. SVG artifacts are generated files: editing their drawing or metadata outside treestamp is unsupported. Defensive checks for changed files do not establish support for concurrent external SVG editing. Terminal export keeps theme selection local to the dialog, separates Copy SVG from Save SVG, and uses a repository-rooted directory picker plus a filename field. A fresh tree adopts a successfully saved SVG and its chosen appearance; exports from loaded documents preserve the existing source and baseline. Copy never changes either. Export destinations must identify a different file from the loaded source, including on case-insensitive filesystems. Incoming SVG drawing markup is discarded and never executed. CLI exports remain separate copies without editor-state adoption.

After creating an untracked SVG, terminal export offers to stage that file explicitly. Replacements retain their existing staging state. Before staging a new file, the editor compares the current rendering with a candidate containing only that path. If rendering changes, including collapsed-directory counts, the user chooses whether to retain the saved tree or update it before staging. The candidate preserves curation and does not import unrelated staged changes. It becomes the accepted draft only after guarded SVG replacement succeeds. A replacement failure preserves the first saved SVG and original draft without staging. A staging failure retains the saved SVG and any completed draft update. Both failures offer retry or continuation without staging; external changes stop replacement or staging. This is a targeted export operation, not a general snapshot refresh or Git-management interface.

Optional reference insertion follows saving and the staging decision. It selects an existing document, image syntax (HTML Picture by default), alt text, and an insertion line. References are relative to the containing document, with URL encoding and syntax-specific alt-text escaping. Link insertion does not affect source adoption and never stages the document. Cancelling insertion retains the saved artifact, completed staging, and any draft update, and reports the completed outcome. A retry inserts only the reference after checking that both captured files remain current. Saving, updating the SVG, staging, and inserting a reference are separate guarded actions with visible partial success.

The core package makes no network requests.

## Hosted editor

The service in `web/src/treestamp_web/` adapts the core package to HTTP:

| Module | Responsibility |
| --- | --- |
| `app.py` | Routes, error mapping, security headers, rate limits, and structured logs |
| `links.py` | Parses user-entered repository links into a validated owner, name, and ref |
| `github.py` | GitHub REST client with response-size caps, timeouts, and a shared request budget |
| `cache.py` | Temporary in-memory snapshot retention (one hour, renewed by successful edits) |
| `preview.py`, `envelope.py`, `source_selection.py` | Opens and edits a document against one snapshot |
| `export.py` | Stateless bounded SVG generation from a complete textual region and validated preferences |
| `svg_work.py` | Export rendering thread, admission, and render-time budget |
| `limits.py` | Per-client token-bucket rate limits, held in process memory |
| `proxy.py` | Accepts a visitor address from `CF-Connecting-IP` only when the peer is a configured Cloudflare range |
| `routing.py` | Fly.io session affinity, so a session's requests reach the Machine holding its snapshot |
| `static/` | The browser application, served from the same origin |

### Hosted actions

1. The visitor enters a repository link. The service confirms through the GitHub API that the repository is public, resolves its default branch to a commit and tree, and fetches the complete recursive tree listing. Private repositories, branches, and tags are refused; the service opens the current default-branch HEAD or an available cached commit. An uncached pinned commit can be acquired only if it still matches that HEAD.
2. The service fetches the blobs it needs: symlink targets in the selected subtree, up to a configured limit, and the selected document, up to 1 MiB.
3. The service returns the rendered tree, display rows, and a session state envelope to the browser. The browser holds the curation state; the server keeps only the cached snapshot.
4. Each edit sends the state envelope and one operation to the service, which validates both, applies the operation, and returns the new state. Requests for a snapshot that is no longer cached fail with `410` rather than reading a newer commit.
5. The visitor copies Markdown or selects SVG to request an appearance bundle for preview, download, or source copying. The export endpoint prepares one validated document and layout, then serializes all supported appearances. The browser selects complete variants locally.

In production, the service authenticates to GitHub as a GitHub App, using the App's private key to obtain installation tokens; [web/README.md](../web/README.md) lists the options for local development. It logs structured events containing the repository name, commit, result, and request budget, not document contents.

Hosted change detection compares decoded document semantics for both source formats. Editing, reconciliation, and Discard operate independently of export rendering; source appearance initializes export preferences.

The browser's **Resume session** action is an ephemeral convenience for brief return visits, with no recovery guarantee. State-bearing URLs and local records do not constitute durable saved sessions or a supported session-sharing workflow. Cache layout, retention, and reacquisition rules are implementation details, not public persistence promises. Requests must preserve the validated source identity and must not silently substitute another commit when source data is unavailable. See [Web UI flow](ui-flow.md#returning-to-recent-work). Exported document formats are independent of this convenience.

## Build and release

[MAINTENANCE.md](./MAINTENANCE.md) describes CI, releases, PyPI publication, and deployment of the hosted editor.

## External interfaces

The Python modules are not a supported library interface.

### Command line

The CLI exposes source creation, document loading and extraction, read-only comparison, guarded updates, and separate SVG export. It selects repository context before invoking the shared engine. The [CLI reference](cli-reference.md) owns command syntax, path defaults, exit status, and terminal editor controls.

### Document format

The [README](../README.md#3-add-it-to-your-readme) shows a complete region and describes its markers, drawing styles, and annotations. Text documents may contain several named or anonymous regions. The optional TOML `id` is editable metadata for selection within a document. See [Multiple treestamps](cli-reference.md#multiple-treestamps) for naming and selection rules. Generated textual output uses a code fence with Unicode, ASCII (`ascii`), or ASCII plus (`ascii-plus`) branches; these choices do not change the encoding of filenames. Markdown-list output and legacy list documents are no longer supported. A recognized list document fails explicitly on load rather than being treated as an absent treestamp. Bare tree rows remain usable by the internal tree codec; an unfenced root-only document is rejected as the former list representation.

The optional config comment holds TOML keys generated only when needed: `id`, the document-local name; `root`, the repository-relative subtree the tree displays (default `.`); `hidden`, the repository-relative paths of hidden entries; `special_paths`, records pairing a printed row number with the full path of an entry whose own name contains [reserved row syntax](special-path-resolution.md#reserved-syntax-in-filenames); and `align_annotations`, a boolean that defaults to false. Equivalent authored configuration may include explicit defaults. Other keys are rejected. Annotations follow a fixed `  # ` delimiter.

With `align_annotations = true`, only annotated rows receive padding, placing their delimiters after the widest visible row head, including indentation, symlink targets, and counts. Filenames and annotation text are preserved. Text columns count combining marks as zero, East Asian wide/fullwidth characters as two, and other characters as one. SVG annotations share a column.

Region scanning validates marker boundaries and ignores fenced examples outside regions. ID selection requires readable sibling identities and one unique match; a one-based region position can select a healthy region independently of sibling metadata. The captured source region remains separate from the editable output ID. Writes replace only that region and check the whole captured file for changes. New or changed nonempty IDs require a provably collision-free destination; unchanged IDs and clearing tolerate unrelated naming problems. Insertion also checks that the new region is recognized at its actual position. Explicit selectors never fall back to another region or a fresh tree.

New regions have one blank line after the start marker, between configuration and tree, and before the end marker. Existing regions retain zero or one blank line independently at each applicable boundary. Configuration text is retained while its validated TOML values are unchanged and its text is UTF-8, regardless of wrapping, comments, or quoting. Changed configuration, or configuration whose retained text contains non-UTF-8 bytes, is regenerated from validated values, dropping its comments, with short arrays inline and longer arrays compactly wrapped at an 80-character target. This shared normalization keeps configuration semantics and surrounding Markdown bytes intact, and applies to both editors. Individual entries are never split; the target is not a validation limit.

`prepare_content` applies these preservation rules before the complete byte comparison used by local `check` and terminal-editor dirty-state detection. For `check`, it also retains non-UTF-8 comment bytes in equivalent Markdown configuration so they do not affect freshness. It does not ignore arbitrary tree whitespace or bypass schema and identity validation. Loaded exports and existing-file writes preserve the document's LF or CRLF convention; new documents use LF. Both editors use the same preparation path for loaded exports; the terminal editor writes back to the loaded document or adopts a document after inserting a new treestamp. Session state carries no separate formatting preference.

The optional attribution footer is disabled by default. When present, the exact line `Maintained with [treestamp](https://github.com/reponomics/treestamp)` follows the closing code fence, separated by a blank line, before the end marker. The parser infers the attribution setting from this line, so it survives loading and maintenance without an additional config key. Session state carries the boolean `attribution` setting; older states that omit it default to false.

[Resolve special filenames by row](special-path-resolution.md) specifies the `special_paths` record format, how rows are numbered, and how registrations are validated. Manual tree edits are supported only for annotation text; treestamp owns filenames, structure, and generated path metadata. Equivalent TOML formatting and the supported boundary spacing may be changed by users or formatters without changing those values.

### SVG artifacts

SVG contains the complete textual treestamp as base64 in a `{urn:treestamp:svg:1}treestamp` element inside the root SVG’s `metadata`. Required attributes are `version="1"`, `codec="treestamp-text-v1"`, `encoding="base64"`, `text_style`, `show_counts`, `style`, and `theme`. The shared text codec validates the decoded document, preserving exact paths, annotations, and curation across Markdown/SVG conversion.

The `continuous` visual style draws connected branches and inline annotations on a transparent background. Appearance is separate from text notation: `adaptive` selects black or white ink through `prefers-color-scheme`; `light` and `dark` fix the ink color. New exports default to `adaptive`; loaded SVGs retain supported appearance settings. The optional `icons` metadata attribute accepts `true` or `false`, defaults to false when absent, and is emitted only when enabled. Unknown visual styles use a reported fallback; unsupported envelope or codec versions fail on load.

The embedded document is authoritative. Export generates the drawing; local writes replace the complete SVG. Local dirty-state and `check` comparisons use original file bytes, while hosted editing compares decoded document state. Layout styles share one metadata codec and serializer. Parsing and rendering bounds are defined in [svg_metadata.py](../src/treestamp/svg_metadata.py) and [svg_layout.py](../src/treestamp/svg_layout.py); import safety is described in the [security assessment](security-assessment.md).

### Pre-commit hooks

`.pre-commit-hooks.yaml` defines `treestamp` (runs `treestamp update`) and `treestamp-check` (runs `treestamp check`). Both run on every commit and receive no filenames.

### Hosted HTTP API

`POST /api/export/svg` requires `region`, `text_style`, `show_counts`, and graphical `style`, and accepts an optional boolean `icons` (default false). It returns `variants`, mapping `adaptive`, `light`, and `dark` to complete SVG strings. The request cap is 2 MiB for a textual payload capped at 256 KiB; each SVG is capped at 1 MiB, with at most 3 MiB of SVG data per bundle and a separate JSON transport bound. Export has a dedicated per-client rate limit and a background thread with a shared render-time budget. Excess work receives `503 svg_busy` with `Retry-After`. The browser retries transient capacity responses within a 30-second deadline. Generated output is retained only in the active browser export view; the endpoint has no server-side output cache.

The browser application uses these endpoints. They exist to serve that application and are not a supported public API.

| Endpoint | Input | Output |
| --- | --- | --- |
| `GET /` | None | The browser application |
| `GET /{owner}/{repo}` | A repository owner and name in the path | The browser application, which then opens that repository |
| `GET /api/browse` | Repository `url` | Source entries for selecting a root folder or document |
| `GET /api/preview` | Query parameters `url`, or `owner` and `repo`; optional `ref` (a commit id), `root`, `document`, `id` or `region`, and creation-only `no_id` | A preview: repository, resolved commit and tree, settings, rendered tree and region, display rows, warnings, permalink, and state envelope |
| `POST /api/preview` | The same fields as a JSON object | The same as `GET` |
| `POST /api/op` | JSON with `owner`, `repo`, `ref` (a 40-character commit id), `root`, `document`, optional captured `id` and `region`, `state` (the envelope), `op` (`type` plus `path` or `text`), and `reveal` | An updated preview |
| `POST /api/placement` | Captured source and opening `state`, bounded `decisions`, browsing `expanded` paths, and `reveal` | Provisional placement state and destination rows |
| `POST /api/export/svg` | Complete textual `region`, `text_style`, `show_counts`, graphical `style`, optional `icons` | Complete Adaptive/Light/Dark SVG variants |
| `GET /healthz` | None | Liveness, versions, build commit, credential type, last observed GitHub budget, and cache statistics |

The source envelope retains the opening ID and, for multiple or explicitly selected regions, a one-based `region` locator bound to the pinned document and baseline. Anonymous sources omit `id`. Mutable `draft_id` is separate; `initial_id` records the opening value for Discard. Explicit null means anonymous. Renaming changes exported metadata without changing the source selector or baseline. Captured URLs select the source region and carry unsaved metadata in state.

The state envelope carries the curation (expanded and hidden paths, annotations, and settings), the source it was created from, current and initial IDs, a document baseline (the text region for Markdown or metadata-only SVG), optional SVG appearance, an optional `initial_curation` baseline, and a revision counter. The browser sends the latest envelope with current presentation settings and the requested operation. Operation types:

| Type | Effect |
| --- | --- |
| `toggle`, `expand`, `collapse` | Change whether the directory at `path` is expanded |
| `hide`, `unhide` | Hide or show the entry at `path` |
| `unhide_all` | Show all hidden entries |
| `annotate` | Set the annotation of `path` to `text`; empty text removes it |
| `identifier` | Set the draft ID to `text`; empty text clears it |
| `assign_identifier` | Generate a short ID against known destination IDs and apply it |
| `present` | Re-render with the settings in the state, such as drawing style or counts |
| `restore` | Re-render a captured session without counting as an edit |
| `reset` | Restore `initial_curation`, captured after note placement, and the opening ID against the same snapshot |

An ambiguous load returns `409 selection_required` with a bounded candidate catalog and pinned source context. The picker previews stored trees as inert text and marks truncation; damaged candidates remain diagnostic entries. Prepared selection retains its snapshot and Machine affinity. Opening a region may acquire missing symlink blobs by immutable object ID; edits and restoration use cached data. Cached provenance enforces the captured region locator.

`reveal` controls whether display rows include hidden entries; it does not change the printed tree. Request bodies are limited to 256 KiB. Errors return a JSON object with a stable `code` and a message, using `400`, `404`, `409`, `410`, `413`, `422`, `429` (with `Retry-After`), `503`, or `504`.
