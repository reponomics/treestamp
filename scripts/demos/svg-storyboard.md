# Create an SVG and put it in a README

The viewer's question is: “Can I create an SVG treestamp, include its new path in the tree, stage it, and put it in my README without a manual update-and-export cycle?” The recording follows one guided journey in a disposable local Atlas repository. No live project or GitHub repository is modified.

| Beat | Visible action | Result to understand |
| --- | --- | --- |
| Orient | Open the fresh tree and expand `docs/`. | The README has no image reference; the SVG does not exist. |
| Configure | Choose Adaptive appearance, file export, and `docs/treestamp.svg`. | The destination is relative to the displayed repository root. |
| Account for the new file | Accept staging, then update the treestamp before staging. | The final SVG includes its own path and its finished bytes are staged. |
| Insert | Choose `README.md`, retain the accessible image defaults, and select the line beneath Project structure. | The image reference is inserted at the selected boundary. |
| Confirm | Hold the completion state, then run `treestamp check docs/treestamp.svg`. | The SVG is current immediately after creation and staging. |
| Inspect the artifact | Show a six-second browser view of the generated local README preview. | The modified Markdown renders the actual saved SVG. |

Run `make svg-video` from the repository root, or `PYTHONPATH=src venv/bin/python scripts/demos/record_svg.py --output output/svg-export-demo`. The recorder creates a fresh fixture for each take, appends a real browser recording of the resulting README, and writes the combined `svg-export.mp4` and evidence beneath the ignored output directory. Choose a fresh `--output` directory for another take; existing media is preserved. `--vhs` chooses the VHS executable; `--browser` chooses the installed Playwright browser channel (Chrome by default). The tape uses 1120×800 pixels, a 23-pixel Menlo font, 15 frames per second, deliberate 180 ms typing, and reading holds at each decision.

`proof.json` records the application exit status, source revision and hashes, tape hash, and semantic checks: the SVG includes its own path; its saved and staged bytes match; the CLI check succeeds; the README reference resolves; surrounding prose survives; and the README's staged content stays unchanged. The actual result files are retained as `README.md` and `docs/treestamp.svg`. `README.html` renders that modified Markdown locally; it does not simulate a GitHub upload or prove behavior on a remote service.

The native VHS recording is the first choice. If its encoder exits without producing the requested MP4, use `--frames` in a fresh output directory; the recorder composes the paired PNG sequences at the original 15 fps before appending the browser view. The recorder fully decodes the combined MP4 and records its dimensions, duration, and hash. Media integrity and semantic proof do not establish readability: inspect the important transitions and payoff at normal speed, and check playback before delivering it. Review artifacts and intermediate frames can be removed after the final video is verified.
