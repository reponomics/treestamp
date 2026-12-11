# Four feature requests

Local implementation and decision note for issues [#54](https://github.com/reponomics/treestamp/issues/54), [#71](https://github.com/reponomics/treestamp/issues/71), [#70](https://github.com/reponomics/treestamp/issues/70), and [#83](https://github.com/reponomics/treestamp/issues/83).

## Order

Implement annotation alignment, the additional text style, SVG icons, then multiple treestamps per document. There are no hard dependencies. Two independent reviewers proposed different orders: one preferred region identity first to establish selection invariants; the other preferred presentation features first to contain integration risk. Presentation first lets alignment and icons share width semantics, then tests region isolation against all completed settings. Alignment comes before the new style while its irregular example is clarified.

## #54: aligned annotations

Plan: add a strictly validated `align_annotations` boolean to presentation settings, defaulting to false in documents and older session states. Persist true in the existing TOML config rather than guessing from whitespace. Align annotation delimiters after the widest visible row head, including indentation, names, symlink targets, and collapsed counts. Use character display width for non-ASCII names; preserve the existing two-space delimiter. Parse generated padding without consuming escaped filename whitespace or annotation content, and validate round trips for reserved names and targets.

Expose the setting in both editors using existing controls. Rendering, dirty detection, reset, maintenance, Markdown exports, and embedded SVG payloads must retain it. SVG annotations should share a column when enabled. Keep unannotated rows free of trailing padding. Test semantic round trips and changed behavior at the codec, document, session, editor, CLI maintenance, hosted-state, and SVG boundaries. Run affected checks, review the UI with the prescribed screenshot sweep, clean artifacts, then commit.

Scope: this setting governs generated text, SVG, and the web editor pane. The terminal editor retains its existing row layout. Text measures combining marks as zero columns and East Asian wide/fullwidth characters as two; ambiguous-width characters use one column, so terminal font/locale choices may vary. SVG retains its separate conservative sizing policy.

The web editor uses a shared intrinsic column after visible row heads, including guides, names, targets, and counts. Opening or closing folders adjusts the annotation column; long rows scroll horizontally. Layout follows accepted settings, including after restoration or a rejected update. Regression coverage includes phone and desktop geometry, selection width, and keyboard navigation.

Review: both reviewers approved. Their constraints are to remove only ASCII-space padding beside an actual delimiter, consume registered names before suffix parsing, preserve legacy parsing when alignment is disabled, keep terminal width separate from conservative SVG sizing, and exclude the attribution footer from the shared annotation column.

Implementation complete. Independent source and maintainability reviews approved; SVG alignment uses a focused helper. Final extracted-branch validation: core 1,578 passed (2 skipped), 98.06% coverage; hosted 457 passed, 99.56% coverage; JavaScript 36 passed, 100% logic coverage; browser 307 passed. Formatting, lint, strict types, documentation links, managed README checks, toolchain/lock/workflow checks, wheel/source-package acceptance, installed editor workflows, repository hooks, staged-file non-test checks, and the hosted container build passed. Full suites ran separately from the staged-file hooks.

Decision: reuse exact-path registrations for names ending in ` ->` only when alignment is enabled. Padding otherwise makes such a literal filename indistinguishable from an empty-target symlink. After consuming registered names, annotation parsing preserves the empty target's structural arrow separator. A new empty-target escape syntax was rejected because existing registration machinery resolves the collision without changing target notation or disabled output bytes. The independent reviewer approved this refinement.

The extracted PR received a fresh visual review after the rollback correction: all 69 states captured, all four contact sheets inspected, and aligned editor views inspected at full size at each viewport. Desktop Markdown/SVG and phone settings were also inspected at full size. Phone notes outside the horizontal viewport, content below the fold, and the failed provisional-load layout were not visually reviewed; rollback is covered by the browser regression. No introduced defect was found. Captures and the temporary findings sheet were removed.

Extraction review found that a failed provisional load restored previous rows without restoring their alignment class. The DOM snapshot now restores row-list attributes too; the existing note-transfer rollback regression fails before the correction and passes afterward. The independent reviewer approved the extracted implementation.

## PR sequencing

Prepare four PRs against `main` in the order above, creating each after its predecessor merges. The first PR includes the later web editor alignment follow-up. Keep the complete implementation on `codex/feature-requests` while reviewing the ID policy; the multiple-region PR will include its policy revisions rather than introduce the superseded strict behavior.
