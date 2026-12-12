# CLI reference

## Commands

```text
treestamp [--id ID | --region N] [--print]
treestamp new [DIRECTORY] [--id ID | --no-id] [--print]
treestamp load [DOCUMENT] [--id ID | --region N] [--print]
treestamp check [DOCUMENT] [--id ID | --region N]
treestamp update [DOCUMENT] [--id ID | --region N] [--skip-notes-transfer]
treestamp export [--load DOCUMENT] [--id ID | --region N] --format svg (--stdout | --output PATH) [--theme adaptive|light|dark] [--icons | --no-icons] [--replace]
treestamp export [--load DOCUMENT] [--id ID | --region N] --format markdown --stdout
treestamp help [COMMAND]
treestamp --version
treestamp --help
```

The CLI is designed such that when it is invoked with implicit arguments or commands, it applies default assumptions about what behavior is most likely to serve the most common use case, which is considered to be: creating a treestamp whose root is the current working directory (`cwd`), or loading a treestamp from the file that's most likely to have one, `./README.md`. `treestamp new` is equivalent to `treestamp new .`; `treestamp load` is equivalent to `treestamp load ./README.md`; and `treestamp` on its own does the following: if `./README.md` contains treestamp markers, it tries `treestamp load ./README.md`, and fails if the loaded treestamp is malformed; else, it does `treestamp new .`; if invoked outside of a git repo altogether, it also fails.

Paths can be absolute or relative to cwd and can select another checkout. `new` requires an existing directory; use `load` for a document. Paths may include `..` but cannot pass through symlinks. To work inside a nested repository or initialized submodule, select it directly; a parent repository's tree cannot extend into it.

New trees and updates use a snapshot of the Git index. Stage additions, deletions, and renames before creating or updating a treestamp. The editor keeps that snapshot for the session. SVG export can explicitly add its newly saved path to the draft and stage that SVG; this targeted operation does not load unrelated index changes or provide a general refresh command.

## Multiple treestamps

Fresh treestamps receive an ID such as `tree-k7qm`: `tree-` plus four random lowercase Base32 characters. Use `treestamp new --id overview` to choose a name, or `treestamp new --no-id` for an anonymous tree. Independent creation generates a new ID; loading, editing, changing the root, saving, copying, and exporting preserve it. Explicit anonymous creation or naming also supports reproducible command-line output.

IDs are optional, case-sensitive, nonempty strings of ASCII letters, digits, dots, underscores, or hyphens, in any order. There is no required prefix or leading character. Use `--id=-` for a name that looks like an option. Both editors let you assign, change, or clear an ID. In the terminal, press `I` or search for **Set treestamp ID**; **Assign ID** fills a candidate and **Apply** accepts it. In the web metadata controls, **Assign ID** generates and applies a name immediately; **Apply ID** accepts a typed value. Clearing omits the TOML `id` field. Existing anonymous treestamps remain anonymous until explicitly named.

A file may contain any mixture of named and anonymous treestamps. A sole region opens without a selector. A unique requested ID selects its region even beside anonymous regions or unrelated duplicate IDs. An interactive load needing a choice opens a picker with source order, ID, root, line range, and a read-only preview of the stored tree before automatic updates. Narrow layouts use separate list and preview steps. Damaged candidates remain visible with diagnostics and cannot be opened normally; long previews indicate truncation.

Headless operations require an unambiguous selection. Select by ID or by the one-based position among recognized marker pairs, never both:

```bash
treestamp load README.md --id overview --print
treestamp load README.md --region 2 --print
treestamp check README.md --id overview
treestamp update README.md --region 2
treestamp export --load README.md --id overview --format svg --stdout
```

An unknown explicit selector never selects another region or creates a new tree. Duplicate requested IDs require an explicit region choice. Unreadable sibling metadata can prevent proving an ID unique, while a healthy region can still be selected by position. Malformed boundary markers remain an error. SVG files contain one treestamp and accept a matching ID or `--region 1`.

Changing a loaded ID edits the originally selected region; it does not select a different write target. Assigning a new nonempty ID or inserting a named region checks for collisions in the known destination. Content-only edits preserve unrelated pre-existing naming problems, and clearing an ID or inserting an anonymous region is allowed. Commands preserve sibling bytes and still reject intervening file changes. See [Document format](design.md#document-format) for the source and publication rules.

## Interactive editor

```bash
treestamp
treestamp new docs
treestamp load docs/structure.md
treestamp load /path/to/another/checkout/README.md
```

New treestamps show the selected directory's immediate children, with subdirectories collapsed. Loading updates a draft of the saved tree while retaining its annotations, hidden entries, and expanded directories where possible.

The header shows the repository, tree root, loaded document and its format (or a new treestamp), and the draft's save state. The footer exposes editing, appearance, copy, export, and print actions directly, wrapping into additional rows in narrower terminals. The `w` action is labeled Insert for a fresh tree and Save for a loaded document; Copy MD identifies the copied format, and Print & exit states its effect. The compact summary shows the number of hidden entries regardless of whether they are revealed for browsing. Ordinary opening messages appear briefly as notifications. Routine action messages clear after six seconds; empty-tree guidance, SVG warnings, and unresolved action errors remain visible. Navigating the tree does not erase an unresolved error.

The document picker shows existing tracked files and non-ignored untracked files, along with their containing directories. It uses Git's ignore rules, including nested rules and local/global excludes. Tracked files remain reachable even if their paths match ignore patterns. Ignored entries are omitted from browsing; an explicit CLI path can still load an ignored document. Untracked documents can be written and immediately loaded without staging. For untracked documents within the selected tree root, selection, opening, or saving explains the consequence: saving the document does not add its path to the captured tree. This notice is omitted for destinations outside the selected subtree.

At startup, a notice explains when non-ignored untracked files or unstaged structural changes under the selected root are absent from the staged tree. These include deletions, renames, file-kind changes, and changed symlink targets; ordinary file-content or executable-bit edits alone do not trigger it. A tracked file deleted on disk can still appear in the staged tree but cannot be selected as an existing destination. If a document disappears after selection or loading, writing fails without recreating it or discarding the draft. Status inspection and notices do not stage files or refresh the captured tree.

Dialogs show actions and useful shortcuts together in a single row. Tab follows normal focus navigation; Enter activates the focused control, so focusing Cancel or Back does not accidentally accept the primary action. Destructive confirmations initially focus the non-destructive choice.

Press `Ctrl+P` or click the header menu to search editor commands or change the application theme. Changing the application theme only changes the terminal interface. The palette is available in the main editor; finish or cancel an open dialog before using it.

| Keys | Action |
| --- | --- |
| `Ctrl+P` | Search editor commands |
| Arrow keys, Space, Home/End, Page Up/Down | Navigate and expand or collapse directories |
| `h`, `H`, `S` | Hide/unhide an entry, reveal hidden entries for browsing, unhide all |
| `a` | Edit the selected entry's annotation |
| `c`, `s`, `t` | Toggle counts, cycle Unicode/ASCII/ASCII `+--` style, toggle attribution footer |
| `A` | Align annotations in generated text and SVG output |
| `I` | Assign, change, or clear the treestamp ID (also in the command palette) |
| `w` | Insert a new treestamp into a document, or write back to the loaded Markdown or SVG document |
| `e` | Choose SVG theme and file-type icons, save or copy, then optionally insert an image |
| `v`, `y`, `p` | Preview text, copy Markdown, print Markdown and exit |
| `?`, `q` / Escape | Help, quit |

If a loaded tree has notes whose original paths are gone or have changed kind, a **Transfer notes?** dialog offers to move them to the updated tree. Enter starts transfer; Escape continues without those notes. Otherwise, the editor opens directly. The document is unchanged until you choose Write.

The transfer view presents one source note at a time above the destination tree. Navigate with the arrow keys, press Enter to transfer the note to the selected row, or `s` to skip it. A directory belongs on a directory; other notes belong on files or other leaf entries. Opening folders only changes browsing. Transferring reveals the destination in the saved draft so its annotation is included. `H` reveals hidden destinations for browsing. Replacing an existing annotation requires confirmation. `?` shows full paths and notes when a line is truncated.

Transferring a directory also carries its pending annotated descendants recursively when their full relative paths and entry kinds match. An unannotated removed directory can stand for its annotated descendants. Missing paths, kind changes, conflicting notes, and destinations already holding another transferred note remain for individual decisions. Skipping a directory leaves its descendants available individually.

`u` undoes the last decision, including every note carried by a directory transfer. Resolving the queue opens the editor automatically. Escape skips remaining items and starts editing. Transfer is a one-time step for each document load; skipped notes are omitted when writing.

For a new tree, press `w` to select a document in the file picker rooted at the target repository. The picker identifies the repository root and accepts paths relative to it, independently of the directory where treestamp was launched. It suggests a root README when available and initially shows Markdown and text documents; **Show all files** reveals other Git-visible candidates. Choose an existing UTF-8 text document, then use the arrow keys or mouse in the numbered source view to select a line. Enter or Insert writes the complete Markdown treestamp **before** that line. End of file selects an append position, including for an empty document. Escape returns to the document picker; cancelling leaves both the document and draft unchanged. If the file changes while you are choosing a line, insertion stops and offers Reopen document to read its current contents without leaving the line-selection step. Choose the insertion line again before retrying. After insertion, the document becomes the write target and subsequent `w` presses update its treestamp. Insertion rejects locations inside code fences or another treestamp and checks a newly inserted nonempty ID against the destination’s other regions. SVG files are not valid destination documents for Markdown insertion.

Copy Markdown and Print also produce the complete block, including markers and configuration, for manual insertion. Write to document updates the loaded source: it preserves surrounding Markdown prose or replaces the complete SVG from its embedded data. Unwritten changes require confirmation before quitting.

Export SVG (`e`) starts with a choice of **Adaptive**, **Light**, or **Dark**. The initial choice retains a loaded SVG's theme, or uses Adaptive for a fresh tree or Markdown source. Adaptive automatically adjusts to light and dark mode. **Continue** opens a separate choice between **Save SVG to file** and **Copy SVG source**. Copy uses the selected theme and returns to the draft after copying, without changing the document or writing a file.

Save SVG opens a directory picker and an **SVG path** field, explicitly relative to the displayed repository root. The suggestion is `treestamp.svg` unless that would identify the loaded source. Type a repository-relative path directly or highlight a directory to update the path field while retaining the filename. The resolved destination is shown before saving; long paths are available in full through their tooltips. Ignored directories are hidden, with tracked exceptions retained; non-ignored empty directories are available. **Back** returns to the action choice and retains the selected theme, filename, and directory. Saving failures remain on this screen for retry or cancellation. Replacing another existing SVG requires confirmation and refuses intervening changes. The loaded source cannot be overwritten through export.

After saving, the editor confirms the path. For a newly created, untracked SVG, **Stage the new SVG?** offers **Leave unstaged** and **Stage SVG**. Staging adds the SVG to Git's staging area; it does not create a commit. Replacing an existing SVG skips this question and leaves its staging state unchanged.

If staging the new SVG would change the rendered tree, **Update treestamp before staging?** identifies the new path and offers **Update and stage** and **Stage as saved**. Escape returns to the staging decision without updating or staging anything. Updating tentatively adds only the saved SVG's path to the captured tree, preserves existing edits and visibility rules, regenerates and safely replaces the saved SVG, retains the updated draft, and stages the final SVG. Counts in collapsed directories count as rendering changes. Stage as saved leaves the draft unchanged. If the rendering would not change, the question is skipped and the saved SVG is staged directly. No unrelated index changes are loaded.

If saving the updated SVG fails, the original draft and first saved SVG remain intact, and staging has not occurred. The editor offers retry or continuation without staging. If staging fails, it reports **SVG saved, but staging failed**, explains the reason, and offers retry or continuation without staging; the saved SVG and any completed draft update remain. The export is checked for external changes before replacement or staging, and a conflict stops that action.

Next, **Add the image to a document?** offers **Choose document** and **Finish**. Choosing a document opens the repository-rooted picker. Missing documents are rejected, never created. Skip insertion closes this optional step while retaining the saved SVG, completed staging, and any draft update. Edit **Alt text** (initially “Project structure”) and choose **Picture (HTML)** (the default), **Markdown**, or **Image (HTML)**. Only the selected format's explanation and live snippet are shown. The helper describes its behavior on GitHub: Picture displays the SVG without a clickable link; Markdown and Image link to the image file. The snippet updates with the alt text and uses a URL-escaped path relative to the selected document's directory. **Choose position** opens the numbered document source; the highlighted line and **Insert before line** indicator identify the insertion boundary. **Insert image** adds the reference there, or at the append position selected by **End of file**. Insertion never stages the document. Enter activates the focused control; Escape returns from image options or placement while retaining the chosen options.

Saving from a fresh tree makes the SVG the session's write target, whether or not an image reference is inserted. Subsequent `w` presses update that SVG. Exporting from an already loaded document preserves its write target, appearance, and dirty baseline; an accepted tree update can make that source draft dirty. Choosing an export theme does not change the loaded source's theme. Inserting an image into the loaded Markdown source records that document change without accepting unwritten tree edits, so a subsequent write can continue normally. These rules apply equally when insertion succeeds, fails, or is cancelled.

Cancelling before Save leaves files unchanged. Once saved, skipping later steps does not undo completed work. The document and SVG are checked for intervening changes before insertion. Reopen document rereads a changed document for a new line selection; it does not refresh the captured Git index. Retrying insertion writes only the reference and does not rewrite the SVG. Saving, optional tree replacement, staging, and reference insertion are separate guarded actions, not one atomic transaction.

## Print without opening the editor

```bash
treestamp --print
treestamp new docs --print
treestamp load docs/structure.md --print
```

`--print` writes a complete treestamp block to stdout without opening the editor or changing a document:

- `load --print` extracts the saved Markdown block unchanged, or renders the textual treestamp embedded in SVG metadata, even if its tree is stale. A missing, unmarked, or malformed document fails. To refresh the saved tree first, run `update`.
- `new --print` generates a tree for the selected directory from the staged Git index.
- Bare `treestamp --print` loads from cwd's `README.md` if it contains a treestamp, or generates a new tree at cwd if the README is absent or unmarked. A malformed treestamp remains an error.

Do not redirect output over the document being loaded: the shell can truncate it before treestamp reads it.

## SVG export

```bash
treestamp export --load README.md --format svg --output assets/treestamp.svg
treestamp export --load assets/treestamp.svg --format svg --stdout
treestamp export --load assets/treestamp.svg --format markdown --stdout
treestamp check assets/treestamp.svg
treestamp update assets/treestamp.svg
```

`export` loads and reconciles the source against the staged index, then produces a separate artifact. With no `--load`, it uses cwd’s README when available, otherwise a new tree rooted at cwd. Choose `--stdout` explicitly, or use `--output` with a repository-relative `.svg` path whose parent already exists. Existing destinations require `--replace`; the loaded source is never a valid export destination. Use `update` or TUI Write for that. `--theme` selects `adaptive`, `light`, or `dark`. Adaptive embeds both ink colors in one transparent SVG and selects them with an internal `prefers-color-scheme` media query. Without `--theme`, loaded SVG theme is retained and other inputs use Adaptive. `--icons` enables built-in file-type symbols; `--no-icons` disables them. Omitting both retains a loaded SVG’s choice and defaults to no icons for other inputs. Markdown export supports stdout only, for manual insertion into a document. Exporting does not alter the loaded source. If refreshing would omit unmatched notes, export stops before producing output. Use `treestamp load DOCUMENT` to transfer notes and write the result first, or explicitly omit them with `treestamp update DOCUMENT --skip-notes-transfer` before exporting.

For command-line exports, save the SVG in the repository and add its README reference manually, or use the terminal editor’s Export SVG flow:

```markdown
![Repository tree](assets/treestamp.svg)
```

The CLI export command does not insert that reference. The terminal insertion flow creates it once; subsequent SVG writes do not follow or update the reference. SVG source contains a complete textual treestamp in metadata and can be loaded again. Editing the SVG drawing or metadata outside treestamp is unsupported. Its drawing is regenerated from that metadata; an unsupported visual style fallback or a new renderer can make `check` report a change before editing. Updating replaces the drawing; a subsequent check with the same renderer is clean.

## Check and update

```bash
treestamp check
treestamp check docs/structure.md
treestamp update docs/structure.md
treestamp update docs/structure.md --skip-notes-transfer
```

Both commands read an existing, valid treestamp from disk and compare it with the captured index of its repository. With no document argument, they use `README.md` in cwd. `check` computes the proposed automatic replacement without writing it. It prints `Current: …` and exits `0` when unchanged, or a unified diff and exits `1` when an update would change the document, including generated formatting. If the replacement would omit notes, it reports that separately on stderr.

`update` retains notes at matching paths with the same entry kind; it does not infer renames. If any notes would be omitted, it exits nonzero without writing. Use `treestamp load DOCUMENT` to transfer those notes interactively, or `--skip-notes-transfer` to omit them while retaining matched notes. A successful update replaces only the managed region in Markdown, preserving surrounding bytes and line endings, or regenerates the complete SVG using its retained appearance and line endings. It prints `Updated: …` or `Current: …`.

`check` accepts the [supported blank-line and TOML formatting variations](design.md#document-format). Non-UTF-8 comment bytes alone do not cause `check` to fail. When `update` regenerates configuration because its values change or its text contains non-UTF-8 bytes, the original comments are lost.

## Output and exit status

When writing directly to a terminal, CLI output escapes control characters from document context and diagnostics; tabs and line breaks retain their layout. Redirected output retains its original bytes and line endings.

Output uses UTF-8, preserving undecodable Git bytes through redirected output. New regions use LF; extraction retains the stored region's LF or CRLF convention. Exported snippets omit a file-level UTF-8 BOM. Writing into an existing document preserves its line-ending convention and any original BOM. Diagnostics go to stderr.

| Exit status | Meaning |
| --- | --- |
| `0` | Success, including a current document |
| `1` | `check` found a change that `update` would make |
| `2` | Invalid arguments, document, path, settings, or an update requiring a note-transfer decision |
| `3` | Git or filesystem operation could not supply required facts |
| `130` | Interrupted |
