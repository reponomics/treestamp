"""Record SVG creation, targeted staging, and README insertion in a fresh repo."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from record_reconcile import record

from treestamp.artifacts import parse_artifact

ROOT = Path(__file__).resolve().parents[2]
SVG_PATH = "docs/treestamp.svg"
README_PREFIX = (
    "# Atlas\n\n"
    "A small service for collecting and sharing field notes.\n\n"
    "## Project structure\n"
)
README_SUFFIX = "\n## Development\n\nRun `python -m atlas` to start the service.\n"
README = README_PREFIX + README_SUFFIX
WIDTH, HEIGHT, FPS = 1120, 800, 15

# Every wait observes output from the application, rather than echoed shell input.
# Deliberate holds let the viewer read the decision before its answer is entered.
TAPE = """# Run only in the disposable fixture prepared by record_svg.py.
Set Shell "bash"
Set Width 1120
Set Height 800
Set FontFamily "Menlo"
Set FontSize 23
Set Padding 18
Set Theme "Catppuccin Mocha"
Set TypingSpeed 180ms
Set Framerate 15
Set CursorBlink false

Hide
Type@0ms "export PS1='atlas $ '; unset PROMPT_COMMAND; clear; run-demo"
Enter
Wait+Screen /New treestamp/
Show
Sleep 3s
Down
Right
Sleep 2s

# Choose the appearance, then the file-export route.
Type "e"
Wait+Screen /Adaptive/
Sleep 3s
Tab@500ms 2
Sleep 700ms
Enter
Wait+Screen /Save SVG/
Sleep 2500ms
Enter
Wait+Screen /relative to repository root/
Sleep 3s
Ctrl+E
Sleep 300ms
Ctrl+U
Sleep 700ms
Type "docs/treestamp.svg"
Sleep 2500ms
Enter

# Include the new file in the tree before staging the finished SVG.
Wait+Screen /Stage.*SVG/
Sleep 3s
Enter
Wait+Screen /Update.*treestamp/
Sleep 3500ms
Enter
Wait+Screen /Add.*image/
Sleep 3s
Enter

# Choose the README and keep the accessible default image settings.
Wait+Screen /Choose a document/
Sleep 3s
Enter
Wait+Screen /Alt text/
Sleep 3s
Enter
Wait+Screen /Insert before line/
Sleep 2500ms
Down@600ms 5
Sleep 3s
Enter
Wait+Screen /Saved SVG:/
Sleep 5s

# Exit the editor and show the current SVG check, without setup noise.
Hide
Type "q"
Wait+Screen /CAPTURE_FINISHED/
Type@0ms "clear"
Enter
Show
Type "treestamp check docs/treestamp.svg"
Enter
Wait+Screen /Current:/
Sleep 5s
"""


def git(repository: Path, *args: str) -> bytes:
    return subprocess.run(
        [
            "git",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "core.hooksPath=/dev/null",
            "-C",
            str(repository),
            *args,
        ],
        check=True,
        capture_output=True,
        timeout=30,
    ).stdout


def prepare(repository: Path, output: Path) -> None:
    git(repository, "init", "-q", "-b", "main")
    files = {
        "README.md": README,
        "docs/guide.md": "# Atlas guide\n\nCollect field notes and share reports.\n",
        "src/atlas/__main__.py": 'print("Atlas field notes")\n',
        "src/atlas/reports.py": '"""Build a report from collected field notes."""\n',
        "pyproject.toml": '[project]\nname = "atlas"\nversion = "0.1.0"\n',
    }
    for name, content in files.items():
        path = repository / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    git(repository, "add", ".")
    (output / "before.md").write_text(README, encoding="utf-8")
    launcher = output / "bin/run-demo"
    launcher.parent.mkdir()
    launcher.write_text(
        "#!/bin/sh\n"
        f"{shlex.quote(sys.executable)} -m treestamp new .\n"
        "capture_status=$?\n"
        "printf '%s\\n' \"$capture_status\" > "
        f"{shlex.quote(str(output / 'app-exit.txt'))}\n"
        "printf '\\nCAPTURE_FINISHED\\n'\n"
        'exit "$capture_status"\n',
        encoding="utf-8",
    )
    launcher.chmod(0o700)


def write_preview(output: Path, markdown: str) -> None:
    from markdown_it import MarkdownIt

    rendered = MarkdownIt("commonmark", {"html": True}).render(markdown)
    page = (
        """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Atlas · README preview</title>
<style>
:root { color-scheme: light dark; font: 20px/1.55 system-ui, sans-serif; }
body { margin: 0; background: light-dark(#f6f8fa, #0d1117); }
main { box-sizing: border-box; max-width: 960px; margin: 36px auto; padding: 32px 44px;
       background: light-dark(#fff, #161b22); color: light-dark(#1f2328, #e6edf3);
       border: 1px solid light-dark(#d1d9e0, #30363d); border-radius: 8px; }
h1, h2 { line-height: 1.25; padding-bottom: .35em;
         border-bottom: 1px solid light-dark(#d1d9e0, #30363d); }
.file-label { color: light-dark(#59636e, #9198a1); font-size: .75em; }
h1 { margin-top: .4em; } h2 { margin-top: 1.4em; font-size: 1.3em; }
img { max-width: 100%; height: auto; }
code { padding: .15em .3em; background: light-dark(#eff1f3, #30363d);
       border-radius: 4px; }
@media (max-width: 640px) { main { margin: 12px; padding: 20px; } }
</style><main><div class="file-label">README.md · Local preview</div>"""
        + rendered
        + "</main></html>\n"
    )
    (output / "README.html").write_text(page, encoding="utf-8")


def verify(repository: Path, output: Path) -> dict[str, object]:
    svg = (repository / SVG_PATH).read_bytes()
    artifact = parse_artifact(svg, location=SVG_PATH)
    paths = {node.path for node in artifact.document.tree.walk()}
    assert SVG_PATH in paths, "The SVG does not include its newly created path"
    assert artifact.appearance.theme == "adaptive"
    assert git(repository, "show", f":{SVG_PATH}") == svg
    assert git(repository, "show", ":README.md") == README.encode()
    markdown = (repository / "README.md").read_text(encoding="utf-8")
    assert markdown.startswith(README_PREFIX) and markdown.endswith(README_SUFFIX)
    inserted = markdown[len(README_PREFIX) : -len(README_SUFFIX)]
    assert inserted.count('<img src="docs/treestamp.svg"') == 1
    assert 'alt="Project structure"' in inserted
    assert (output / "app-exit.txt").read_text(encoding="utf-8").strip() == "0"
    checked = subprocess.run(
        [sys.executable, "-m", "treestamp", "check", SVG_PATH],
        cwd=repository,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    saved = output / SVG_PATH
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_bytes(svg)
    (output / "README.md").write_text(markdown, encoding="utf-8")
    write_preview(output, markdown)
    return {
        "application_exit": 0,
        "svg_check_exit": checked.returncode,
        "svg_check_output": checked.stdout.strip(),
        "svg_contains_its_own_path": True,
        "staged_svg_matches_saved_bytes": True,
        "readme_reference_resolves": True,
        "surrounding_markdown_preserved": True,
        "readme_index_unchanged": True,
        "svg_sha256": hashlib.sha256(svg).hexdigest(),
        "readme_sha256": hashlib.sha256(markdown.encode()).hexdigest(),
    }


def environment(output: Path) -> None:
    for name in tuple(os.environ):
        if name.startswith("GIT_") or name == "NO_COLOR":
            os.environ.pop(name)
    os.environ["VHS_PUBLISH"] = "false"
    os.environ["PYTHONPATH"] = str(ROOT / "src")
    os.environ["PATH"] = os.pathsep.join(
        (str(output / "bin"), str(Path(sys.executable).parent), os.environ["PATH"])
    )


def compose_frames(frames: Path, terminal: Path) -> None:
    """Recover native VHS paired frames without changing their timing."""
    count = len(list(frames.glob("frame-text-*.png")))
    if not count:
        raise RuntimeError("No VHS frames were produced")
    for kind in ("text", "cursor"):
        names = sorted(path.name for path in frames.glob(f"frame-{kind}-*.png"))
        expected = [f"frame-{kind}-{index:05d}.png" for index in range(1, count + 1)]
        if names != expected:
            raise RuntimeError(f"Incomplete VHS {kind} frame sequence")
    inputs = []
    for kind in ("text", "cursor"):
        inputs += ["-framerate", str(FPS), "-i", str(frames / f"frame-{kind}-%05d.png")]
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            *inputs,
            "-filter_complex",
            "[0:v][1:v]overlay=shortest=1,"
            f"scale={WIDTH - 36}:{HEIGHT - 36}:force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=0x1e1e2e,"
            "setsar=1,format=yuv420p",
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-preset",
            "fast",
            "-movflags",
            "+faststart",
            str(terminal),
        ],
        check=True,
        timeout=180,
    )


def record_readme(output: Path, channel: str) -> tuple[Path, float, str]:
    """Record the actual modified Markdown rendered with the saved SVG."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=channel or None)
        context = browser.new_context(
            viewport={"width": WIDTH, "height": HEIGHT},
            record_video_size={"width": WIDTH, "height": HEIGHT},
            record_video_dir=str(output / "browser-raw"),
            color_scheme="light",
        )
        started = time.monotonic()
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            page.goto((output / "README.html").as_uri())
            page.get_by_role("heading", name="Atlas", exact=True).wait_for()
            image = page.get_by_role("img", name="Project structure", exact=True)
            image.wait_for(state="visible")
            page.wait_for_function(
                "() => { const i = document.querySelector('img'); "
                "return i?.complete && i.naturalWidth > 0; }"
            )
            assert image.get_attribute("src") == SVG_PATH
            bounds = image.bounding_box()
            assert bounds and bounds["height"] > 0
            assert bounds["y"] + bounds["height"] <= HEIGHT
            ready = time.monotonic() - started
            page.wait_for_timeout(7000)
            assert not errors, errors
        finally:
            context.close()
            browser.close()
        assert page.video is not None
        return Path(page.video.path()), ready, browser.version


def finish_video(terminal: Path, browser: Path, ready: float, output: Path) -> dict:
    destination = output / "svg-export.mp4"
    staged = output / "svg-export.pending.mp4"
    normalize = (
        f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,"
        f"setsar=1,fps={FPS},format=yuv420p,setpts=PTS-STARTPTS"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(terminal),
            "-i",
            str(browser),
            "-filter_complex",
            f"[0:v]{normalize}[terminal];"
            f"[1:v]trim=start={ready + 0.2:.3f}:duration=6,{normalize}[readme];"
            "[terminal][readme]concat=n=2:v=1:a=0[video]",
            "-map",
            "[video]",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-movflags",
            "+faststart",
            str(staged),
        ],
        check=True,
        timeout=180,
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-xerror", "-i", str(staged), "-f", "null", "-"],
        check=True,
        timeout=180,
    )
    metadata = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(staged),
            ],
            text=True,
            encoding="utf-8",
            timeout=30,
        )
    )
    stream = metadata["streams"][0]
    assert (stream["width"], stream["height"]) == (WIDTH, HEIGHT)
    assert stream["codec_name"] == "h264" and stream["pix_fmt"] == "yuv420p"
    staged.replace(destination)
    return {
        "decoded": True,
        "duration_seconds": float(metadata["format"]["duration"]),
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "browser_image_loaded": True,
        "browser_preview_seconds": 6,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "output/svg-export-demo")
    parser.add_argument("--vhs", default="vhs")
    parser.add_argument("--frames", action="store_true")
    parser.add_argument("--browser", default="chrome")
    args = parser.parse_args()
    output = args.output.resolve()
    media = output / ("frames.png" if args.frames else "terminal.mp4")
    if media.exists() or (output / "svg-export.mp4").exists():
        parser.error("Media already exists; choose a fresh --output directory.")
    launcher_directory = output / "bin"
    if launcher_directory.exists() or launcher_directory.is_symlink():
        parser.error("Output contains bin; choose a fresh --output directory.")
    output.mkdir(parents=True, exist_ok=True)
    environment(output)
    tape = output / "svg-export.tape"
    tape.write_text(TAPE, encoding="utf-8")
    sources = {
        str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (ROOT / "src/treestamp").glob("*.py")
    }
    with tempfile.TemporaryDirectory(
        prefix="ts-svg-", dir=Path("/tmp").resolve()
    ) as tmp:
        repository = Path(tmp) / "atlas"
        repository.mkdir()
        prepare(repository, output)
        record([args.vhs, str(tape), "--output", str(media)], repository, output)
        proof = verify(repository, output)
    shutil.rmtree(output / "bin")
    proof.update(
        source_sha256=sources,
        tape_sha256=hashlib.sha256(tape.read_bytes()).hexdigest(),
        revision=git(ROOT, "rev-parse", "HEAD").decode().strip(),
        vhs_version=subprocess.check_output(
            [args.vhs, "--version"], text=True, encoding="utf-8", timeout=10
        ).strip(),
        dimensions=[WIDTH, HEIGHT],
        frame_rate=FPS,
        typing_delay_ms=180,
        fixture="Disposable local Atlas repository; README.html is a local preview.",
    )
    (output / "proof.json").write_text(
        json.dumps(proof, indent=2) + "\n", encoding="utf-8"
    )
    if not media.exists():
        raise RuntimeError(
            "VHS completed without media; retry --frames in a fresh output directory"
        )
    terminal = output / "terminal.mp4"
    if args.frames:
        compose_frames(media, terminal)
    browser, ready, version = record_readme(output, args.browser)
    proof["browser_version"] = version
    proof["browser_channel"] = args.browser
    proof["ffmpeg_version"] = subprocess.check_output(
        ["ffmpeg", "-version"], text=True, encoding="utf-8", timeout=10
    ).splitlines()[0]
    proof["media"] = finish_video(terminal, browser, ready, output)
    (output / "proof.json").write_text(
        json.dumps(proof, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Recorded and verified: {output / 'svg-export.mp4'}")
    print(f"Local README preview: {output / 'README.html'}")


if __name__ == "__main__":
    main()
