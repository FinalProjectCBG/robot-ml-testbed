"""Turn a recorded demo video (.webm) into an H.264 .mp4, on a Mac, with nothing new to install.

    python scripts/to_mp4.py demo/video/demo-20261203-192659.webm      # writes demo-20261203-192659.mp4 beside it

Playwright's own ffmpeg (from `playwright install ffmpeg`) splits the .webm into PNG frames at a
steady frame rate; macOS's AVFoundation encodes them as H.264 (scripts/frames_to_mp4.swift, run
with the `swift` that comes with the Xcode command-line tools). Playwright's ffmpeg build can only
write WebM, so the two are used together.
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SWIFT_SCRIPT = ROOT / "scripts" / "frames_to_mp4.swift"


def playwright_ffmpeg():
    found = sorted(Path.home().glob("Library/Caches/ms-playwright/ffmpeg-*/ffmpeg-mac"))
    if not found:
        raise SystemExit("Playwright's ffmpeg is missing: run 'playwright install ffmpeg'")
    return str(found[-1])


def to_mp4(source, target=None, fps=25):
    source = Path(source)
    target = Path(target) if target else source.with_suffix(".mp4")
    with tempfile.TemporaryDirectory() as frames:
        subprocess.run([playwright_ffmpeg(), "-loglevel", "error", "-y", "-i", str(source), "-r", str(fps),
                        str(Path(frames) / "f%06d.png")], check=True)
        subprocess.run(["swift", str(SWIFT_SCRIPT), frames, str(target), str(fps)], check=True)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description="Convert a .webm demo video to an H.264 .mp4 (macOS).")
    parser.add_argument("video")
    parser.add_argument("--out", default=None, help="the .mp4 to write (default: beside the video)")
    parser.add_argument("--fps", type=int, default=25)
    args = parser.parse_args(argv)
    print(f"MP4: {to_mp4(args.video, args.out, args.fps)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
