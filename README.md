<div align="center">
    <picture>
      <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.github.com/reponomics/treestamp/main/assets/BANNER_DARK.png">
      <source media="(prefers-color-scheme: light)" srcset="https://raw.github.com/reponomics/treestamp/main/assets/BANNER_LIGHT.png">
      <img alt="treestamp banner" src="https://raw.github.com/reponomics/treestamp/main/assets/BANNER_LIGHT.png">
    </picture>
</div>

<br>

![OSSF-Scorecard Score](https://img.shields.io/ossf-scorecard/github.com/reponomics/treestamp?style=flat&label=OpenSSF%20Scorecard)
[![OpenSSF Baseline](https://www.bestpractices.dev/projects/15900/baseline)](https://www.bestpractices.dev/projects/15900)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/15900/badge)](https://www.bestpractices.dev/projects/15900)

[![CodeQL](https://github.com/reponomics/treestamp/actions/workflows/github-code-scanning/codeql/badge.svg)](https://github.com/reponomics/treestamp/actions/workflows/github-code-scanning/codeql)
[![OSV dependency scan](https://github.com/reponomics/treestamp/actions/workflows/osv-scanner.yml/badge.svg)](https://github.com/reponomics/treestamp/actions/workflows/osv-scanner.yml)
[![codecov](https://codecov.io/gh/reponomics/treestamp/graph/badge.svg?token=78VE3E2VZ0)](https://codecov.io/gh/reponomics/treestamp)
[![Dependabot Updates](https://github.com/reponomics/treestamp/actions/workflows/dependabot/dependabot-updates/badge.svg)](https://github.com/reponomics/treestamp/actions/workflows/dependabot/dependabot-updates)


# treestamp

treestamp is an open source editor for creating and maintaining annotated directory trees for project documentation. It offers a few conveniences over manually drafting and updating file trees, or using `tree`. The interactive editor allows users to:

- select which files and folders to include via a visual interface.
- add brief annotations to rows in the file tree.
- reload the tree into the editor when it's time to update it.
- automatically detect when the displayed tree needs to be updated.
- easily maintain an SVG-based rendering of the tree.

The same core application is available in the terminal and in the hosted web editor.

<br>

<p align="center">
<img src="https://raw.githubusercontent.com/reponomics/treestamp/main/assets/demos/quicktour.gif" alt="Quicktour of the TUI, the web editor, and how to create a new treestamp." width="600">
</p>


<p>
<h3 align="center">Try it now:</h3>
<h3 align="center"><a href="https://treestamp.reponomics.org">treestamp web editor</a></h3>
<h3 align="center">Or go straight to a specific project:</h3>
<h4 align="center"><code>https://treestamp.reponomics.org/USERNAME/REPO</code></h4>
</p>

<p><h3 align="center"><a href="#project-structure">See this repo's treestamp 🌲</a></h3></p>

## Quickstart

### 1. Generate a treestamp

#### In the browser

[Open the web editor](https://treestamp.reponomics.org/), enter a public GitHub repository URL (or `OWNER/REPONAME`), and choose **Create** for a new tree at its root. The server reads the repository's default branch. After editing the treestamp, copy it to your clipboard and paste it into your project's documentation.

#### In the terminal

treestamp is available on PyPI. It requires Python 3.11+ and Git, and is distributed with a Textual TUI for cross-platform support.

```bash
python -m pip install treestamp
treestamp
```

Homebrew users on macOS or Linux can install from the [Reponomics tap](https://github.com/reponomics/homebrew-tap). Homebrew manages Python, Git, and the application's dependencies:

```bash
brew install reponomics/tap/treestamp
treestamp
```

Invoke from anywhere within a Git repository. You can also run it directly without a persistent installation:

```
pipx run treestamp
```

For new users, `treestamp` opens the editor with a tree rooted at the current working directory. If you already have a treestamp at `./README.md`, it will load that document for editing. Use `treestamp new path/to/dir` to create a treestamp rooted in some other directory, or `treestamp load path/to/doc.md` to edit an existing treestamp located elsewhere.

> [!TIP]
> The terminal editor captures the Git index, so stage additions, deletions, and renames before opening it; untracked files and unstaged changes are not included.

### 2. Edit the tree

Use the editor to expand the important parts of the directory tree, hide the dotfiles or any other distractions, and add helpful notes.

Enable **Align annotations** in the web editor's settings to align notes in its editor pane and generated text and SVG treestamps. In the terminal editor, press <kbd>A</kbd> to align generated output.

**Terminal**

![Terminal editor: hide a directory, annotate the entry point, and preview the finished tree.](https://raw.githubusercontent.com/reponomics/treestamp/main/assets/demos/terminal.gif)

**Web Editor**

![Web editor: expand source files, hide tooling, add a note, and copy the complete treestamp.](https://raw.githubusercontent.com/reponomics/treestamp/main/assets/demos/web.gif)

### 3. Add it to your README

To insert a new treestamp from the terminal editor, press **w**, choose an existing document, then select a line in its numbered source view and press **Enter**. The block is inserted before that line; **End of file** selects an append position. Subsequent writes update that document. You can also choose **Copy** in the terminal editor or **Copy Markdown** on the web and paste the block manually. treestamp renders directory trees inside a pair of HTML comment boundary markers:

`<!-- treestamp:start -->`

`<!-- treestamp:end -->`

These markers help the application recognize existing treestamps, and make sure that everything outside the boundaries stays the same.

Paste the whole block, including the markers, anywhere in your project's document.

````markdown
<!-- treestamp:start -->

```sh
./
├── docs/ (2 files)
├── src/  # Application code
│   ├── app.py
│   ├── search.py
│   └── storage.py
├── LICENSE
└── README.md
```

<!-- treestamp:end -->
````

Files may contain several named or anonymous treestamps. Use `treestamp load README.md --id overview` to select a unique ID. See [multiple treestamps](https://github.com/reponomics/treestamp/blob/main/docs/cli-reference.md#multiple-treestamps) for creation, naming, and targeted maintenance.

#### SVG instead of a text block

Export an editable SVG instead of a text block. Select SVG in the web editor, or press `e` in the terminal editor. Both offer Adaptive, Light, and Dark appearance and optional built-in file-type icons. Adaptive uses a transparent image that adjusts to light and dark mode; embedded treestamp data lets you load the SVG again.

In the terminal, choose Save to select a repository directory and filename, or Copy SVG to copy its source. Saving a fresh tree makes the SVG the write target; exporting from a loaded document preserves that source. After creating an untracked SVG, you can stage it and insert an image reference into an existing document. See [SVG export](https://github.com/reponomics/treestamp/blob/main/docs/cli-reference.md#svg-export) for commands, insertion choices, and file-safety rules.

#### The config block

The treestamp may also contain a configuration comment after the top boundary marker. For example:

```html
<!-- treestamp:config
hidden = ["tests"]
-->
```

The `hidden` array records paths that are tracked in git, but that you wish to exclude from the rendered tree, so that when the treestamp is reloaded, the application can remember: "don't render these in the output." These hidden paths can always be viewed and unhidden in the editor interface.

### 4. Update an existing treestamp

To load an existing treestamp for editing, run `treestamp load path/to/doc.md`, or `treestamp load` for `./README.md`. The CLI path is relative to your current directory (absolute paths also work), and the document selects its containing repository. The editor will load the treestamp with the same editorial decisions (hidden paths, collapsed directories), and will attempt to update the draft if it has drifted from the repo's actual file structure:

(i) paths that are rendered in the tree but are no longer tracked in Git will be removed;

(ii) paths that are found in the git index but are not in the rendered tree will be added if they are children of a directory that is not collapsed. If the path is a directory, it will appear collapsed when first added.

**Transfer any displaced annotations**

If a file or folder that had annotations in the treestamp is moved or renamed, treestamp will ask you to reassign those notes from the old path to the new one. This allows you to preserve a file's annotation even as the project structure changes.

### Include a treestamp footer (optional)

We know that you will probably like this software, and you may be eager to tell others about it as well. To include an attribution footer, select **Add “Maintained with treestamp” footer** (or press <kbd>t</kbd> in the terminal). When enabled, the following line appears below the rendered tree and before the closing boundary marker:

```markdown
Maintained with [treestamp](https://github.com/reponomics/treestamp)
```

## Check your README automatically

treestamp can help you keep your documentation up to date. `treestamp check` compares the treestamp with the staged directory structure (the Git index) and exits 1 when an update would change the document. With no document argument, it checks `README.md` in your current directory; an explicit document path is also relative to that directory, or absolute. Add it as a pre-commit hook, and you can be notified whenever the treestamp has drifted from the state of the repo. treestamp can automatically update the tree, but we recommend that if you wish to follow this method, use the automation as a drift checker, and then open the editor to update the treestamp according to your preferences.

**GitHub Actions:** after checking out your repository and setting up Python 3.11+, add this step:

<!-- x-release-please-start-version -->
```yaml
- name: Check the README tree
  run: |
    python -m pip install "treestamp==2.2.0"
    treestamp check README.md
```
<!-- x-release-please-end -->

**Local pre-commit:** add this to `.pre-commit-config.yaml`, then run `pre-commit install`:

<!-- x-release-please-start-version -->
```yaml
repos:
  - repo: https://github.com/reponomics/treestamp
    rev: v2.2.0
    hooks:
      - id: treestamp-check
```
<!-- x-release-please-end -->


<details>
<summary>Windows</summary>

Use a terminal and font that display Unicode tree characters, or choose ASCII output. Treestamp emits UTF-8. New output uses LF line endings; printing a loaded region or writing into an existing document preserves its LF or CRLF convention. Windows filesystem restrictions still apply. See [CONTRIBUTING](https://github.com/reponomics/treestamp/blob/main/.github/CONTRIBUTING.md) for development setup.

</details>

## Technical details

Textual treestamps use fenced Unicode, conventional ASCII, or ASCII `+--` branches. Choose the branch style in either editor.

The editor has to define a reserved sequence to be the delimiter between a filename and the annotation that follows it. In this case, it's `  # ` (space-space-hash-space). The problem is: this sequence is legal within a filename. This creates the potential for ambiguity for the parser. To avoid this, and maintain support for these uncommon filenames, pathnames whose final segment contains that sequence are stored in the config block in a `special_paths` array (see [special-path-resolution](https://github.com/reponomics/treestamp/blob/main/docs/special-path-resolution.md)).

The same exact-path registrations protect filenames containing ` -> ` or ending in ` [gitlink]`, so an ordinary file cannot be confused with a symlink or Git-link entry. The registration rule applies to every entry kind and output style.

Trailing whitespace in filenames and symlink targets is emitted as visible escape sequences so a formatter does not trim it away. Preserve those sequences when editing a document. Rendering fails if parsing the result would change the tree's identity or facts.

When a loaded treestamp has notes whose rows disappeared, the terminal and web editors offer to transfer them before ordinary editing. One source stays at the top while you navigate the updated tree: Enter places it, <kbd>s</kbd> skips it, and <kbd>u</kbd> undoes the last decision. Placing a directory also carries annotations at matching relative paths inside it, recursively; unmatched or conflicting descendants remain in the queue. Declining placement or skipping annotations leaves them out of the written tree. Placement is a one-time preparation step; restoring a saved web draft opens the editor directly. The CLI's `check` and `update` commands retain annotations at matching paths with the same entry kind; renamed paths require manual transfer. `update` refuses to write if notes would still be omitted; use `--skip-notes-transfer` only when you explicitly want to leave those notes out. `check` reports the proposed changes and unmatched notes without writing. `treestamp load DOCUMENT --print` extracts the saved treestamp without updating it or checking for note transfer.

treestamp's ability to track changes when updating a document and comparing it to a new checkout depends on preserving the generated tree and configuration between its boundary markers. Manual edits to annotations are supported. Use the editor to change the tree or its settings. Hand-editing the generated config block beyond equivalent TOML formatting is unsupported and can make the treestamp invalid. Formatting changes such as rewrapping arrays are accepted when the TOML remains valid and the parsed settings are unchanged.

New output includes a blank line after the start marker, between the configuration comment (when present) and the tree, and before the end marker. `treestamp check` accepts either zero or one blank line at each of these boundaries, independently. The terminal and web editors preserve this spacing when loading and exporting an existing treestamp; writes and `treestamp update` preserve the destination document's spacing and line endings. Newly created documents use the default blank lines. This allows Markdown formatters to adjust these boundaries without making an otherwise current tree fail its check.

Configuration arrays use compact wrapping with an 80-character target: short arrays stay inline, and longer arrays fit several entries per line where possible. Individual entries are never split, so a long path or record may exceed the target. Existing UTF-8 TOML formatting, including comments and multiline arrays, is preserved while the configuration values remain unchanged and does not cause `check` to fail. When those values change, or retained configuration text contains non-UTF-8 bytes, the configuration is regenerated using the default layout; comments within that configuration are not retained. Both editors apply this normalization without changing configuration values or surrounding Markdown bytes. Non-UTF-8 comment bytes alone do not cause `treestamp check` to report a stale tree. The configuration must still use supported settings and valid values inside the `treestamp:config` comment wrapper.

The [document format reference](https://github.com/reponomics/treestamp/blob/main/docs/design.md#document-format) describes the current formatting rules.

## Project Structure

<!-- treestamp:start -->
<!-- treestamp:config
hidden = [
    ".dockerignore", ".github/.release-please-manifest.json",
    ".github/CODEOWNERS", ".github/CODE_OF_CONDUCT.md",
    ".github/CONTRIBUTING.md", ".github/DCO.txt", ".github/ISSUE_TEMPLATE",
    ".github/PULL_REQUEST_TEMPLATE.md", ".github/SECURITY.md",
    ".github/dependabot.yml", ".github/release-please-config.json",
    ".gitignore", ".nvmrc", ".pre-commit-config.yaml", ".pre-commit-hooks.yaml",
    ".python-version", ".tool-versions", "CHANGELOG.md", "LICENSE", "Makefile",
    "PRIVACY.md", "README.treestamp.svg", "THIRD_PARTY_NOTICES", "codecov.yml",
    "docs/GOVERNANCE.md", "docs/MAINTENANCE.md", "docs/ROADMAP.md",
    "docs/cli-reference.md", "docs/design.md", "docs/homebrew-tap.md",
    "docs/security-assessment.md", "docs/special-path-resolution.md",
    "docs/testing.md", "docs/ui-flow.md", "docs/ui-patterns.md",
    "docs/ui-review.md", "docs/verifying-releases.md", "osv-scanner.toml",
    "pyproject.toml", "uv.lock", "vex", "web/Dockerfile", "web/README.md",
    "web/fly.preview.toml", "web/fly.toml", "web/package.json",
    "web/pyproject.toml",
]
-->
```sh
./
├── .github/  # GitHub Actions workflows and community docs
│   └── workflows/ (11 files)
├── assets/ (2 files, 1 folder)
├── docs/  # Project documentation
│   ├── adr/ (11 files)
│   └── planning/ (2 files)
├── scripts/ (10 files, 1 folder)  # Installed-package acceptance
├── src/
│   └── treestamp/ (38 files)  # Shared model and terminal editor
├── tests/ (58 files, 1 folder)  # Contract and integration tests
├── web/  # Hosted editor: a FastAPI adapter over the same package
│   ├── scripts/ (3 files)
│   ├── src/
│   │   └── treestamp_web/ (18 files, 2 folders)
│   └── tests/ (25 files, 3 folders)
└── README.md
```

Maintained with [treestamp](https://github.com/reponomics/treestamp)
<!-- treestamp:end -->

The alternate styles below are generated from the same tree and checked for freshness in CI.

<!-- readme-styles:start -->
<details>
<summary>View ASCII style</summary>

```sh
./
|-- .github/  # GitHub Actions workflows and community docs
|   `-- workflows/ (11 files)
|-- assets/ (2 files, 1 folder)
|-- docs/  # Project documentation
|   |-- adr/ (11 files)
|   `-- planning/ (2 files)
|-- scripts/ (10 files, 1 folder)  # Installed-package acceptance
|-- src/
|   `-- treestamp/ (38 files)  # Shared model and terminal editor
|-- tests/ (58 files, 1 folder)  # Contract and integration tests
|-- web/  # Hosted editor: a FastAPI adapter over the same package
|   |-- scripts/ (3 files)
|   |-- src/
|   |   `-- treestamp_web/ (18 files, 2 folders)
|   `-- tests/ (25 files, 3 folders)
`-- README.md
```

Maintained with [treestamp](https://github.com/reponomics/treestamp)

</details>

<details>
<summary>View ASCII +-- style</summary>

```sh
./
+-- .github/  # GitHub Actions workflows and community docs
|   +-- workflows/ (11 files)
+-- assets/ (2 files, 1 folder)
+-- docs/  # Project documentation
|   +-- adr/ (11 files)
|   +-- planning/ (2 files)
+-- scripts/ (10 files, 1 folder)  # Installed-package acceptance
+-- src/
|   +-- treestamp/ (38 files)  # Shared model and terminal editor
+-- tests/ (58 files, 1 folder)  # Contract and integration tests
+-- web/  # Hosted editor: a FastAPI adapter over the same package
|   +-- scripts/ (3 files)
|   +-- src/
|   |   +-- treestamp_web/ (18 files, 2 folders)
|   +-- tests/ (25 files, 3 folders)
+-- README.md
```

Maintained with [treestamp](https://github.com/reponomics/treestamp)

</details>
<!-- readme-styles:end -->

<details>
<summary>View SVG style</summary>
<picture>
<img src="https://raw.githubusercontent.com/reponomics/treestamp/main/README.treestamp.svg" alt="treestamp project structure in SVG format">
</picture>
</details>

## Development and support

[Contributing](https://github.com/reponomics/treestamp/blob/main/.github/CONTRIBUTING.md) · [Testing](https://github.com/reponomics/treestamp/blob/main/docs/testing.md) · [Maintenance](https://github.com/reponomics/treestamp/blob/main/docs/MAINTENANCE.md) · [Governance](https://github.com/reponomics/treestamp/blob/main/docs/GOVERNANCE.md) · [Design](https://github.com/reponomics/treestamp/blob/main/docs/design.md) · [Roadmap](https://github.com/reponomics/treestamp/blob/main/docs/ROADMAP.md) · [Security assessment](https://github.com/reponomics/treestamp/blob/main/docs/security-assessment.md) · [Verifying releases](https://github.com/reponomics/treestamp/blob/main/docs/verifying-releases.md) · [Changelog](https://github.com/reponomics/treestamp/blob/main/CHANGELOG.md) · [Privacy](https://github.com/reponomics/treestamp/blob/main/PRIVACY.md)

Report bugs through [GitHub issues](https://github.com/reponomics/treestamp/issues), vulnerabilities through [private security reporting](https://github.com/reponomics/treestamp/security/advisories/new), and conduct concerns to [conduct@reponomics.org](mailto:conduct@reponomics.org).

[MIT licensed](https://github.com/reponomics/treestamp/blob/main/LICENSE).
