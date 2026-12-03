"""Render a test report, or a campaign's comparison, as Markdown.

    python scripts/render_report.py out/report.json            # one report, to stdout
    python scripts/render_report.py out/report.json -o out/report.md
    python scripts/render_report.py campaign-out/               # a campaign folder (has campaign.json)

The JSON is the only input: nothing is re-run or looked up elsewhere.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from testbed.campaign import render_campaign_folder  # noqa: E402
from testbed.render import render_report  # noqa: E402


def render(path):
    path = Path(path)
    if path.is_dir():
        if (path / "campaign.json").is_file():
            return render_campaign_folder(path)
        path = path / "report.json"
    return render_report(json.loads(path.read_text()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", help="a report.json, a folder holding one, or a campaign output folder")
    parser.add_argument("-o", "--output", help="write here instead of to stdout")
    args = parser.parse_args(argv)
    text = render(args.path)
    if args.output:
        Path(args.output).write_text(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
