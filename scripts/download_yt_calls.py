"""
Download real debt collection call audio from YouTube using yt-dlp.
Only downloads publicly posted content. All audio is for internal QA
training/evaluation purposes.

Install first:
  pip install yt-dlp

Usage:
  python scripts/download_yt_calls.py --query "debt collector call recording" --count 10
  python scripts/download_yt_calls.py --urls urls.txt --out data/real_calls
  python scripts/download_yt_calls.py --url "https://youtube.com/watch?v=..."

The script downloads audio-only (mp3), skips anything over 20 minutes,
and saves a metadata CSV for batch upload.
"""

import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path


# Good search queries for real debt collection calls
SEARCH_QUERIES = [
    "debt collector call recording compliance",
    "FDCPA debt collection call example",
    "debt collector phone call real",
    "collection agency phone call recorded",
    "debt collection training call",
    "credit card debt collector call",
    "medical debt collection call recording",
]


def check_ytdlp():
    try:
        result = subprocess.run(["yt-dlp", "--version"], capture_output=True, text=True)
        print(f"yt-dlp {result.stdout.strip()} found.")
        return True
    except FileNotFoundError:
        print("yt-dlp not found. Install it with:")
        print("  pip install yt-dlp")
        print("  or: winget install yt-dlp")
        return False


def download_audio(url: str, out_dir: Path, max_duration: int = 1200) -> dict | None:
    """Download a single YouTube video as mp3. Returns metadata dict or None."""
    # First get metadata only
    info_cmd = [
        "yt-dlp",
        "--dump-json",
        "--no-playlist",
        url,
    ]
    result = subprocess.run(info_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  Metadata fetch failed: {result.stderr[:200]}")
        return None

    try:
        info = json.loads(result.stdout)
    except json.JSONDecodeError:
        print("  Could not parse metadata")
        return None

    duration = info.get("duration", 0)
    title    = info.get("title", "unknown")
    uploader = info.get("uploader", "unknown")

    if duration > max_duration:
        print(f"  Skipping — {duration//60}min > {max_duration//60}min limit: {title[:60]}")
        return None

    if duration < 30:
        print(f"  Skipping — too short ({duration}s): {title[:60]}")
        return None

    # Download audio
    safe_title = "".join(c if c.isalnum() or c in "._- " else "_" for c in title)[:60]
    ts         = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename   = f"{ts}_{safe_title}"

    dl_cmd = [
        "yt-dlp",
        "-x",                        # audio only
        "--audio-format", "mp3",
        "--audio-quality", "96K",    # small file, good enough for Whisper
        "--no-playlist",
        "-o", str(out_dir / f"{filename}.%(ext)s"),
        url,
    ]

    print(f"  Downloading {duration//60}m{duration%60:02d}s — {title[:55]}...")
    dl_result = subprocess.run(dl_cmd, capture_output=True, text=True)

    if dl_result.returncode != 0:
        print(f"  Download failed: {dl_result.stderr[:200]}")
        return None

    mp3_path = out_dir / f"{filename}.mp3"
    if not mp3_path.exists():
        # Try to find any mp3 in the dir with matching stem
        matches = list(out_dir.glob(f"{filename}*.mp3"))
        if not matches:
            print(f"  File not found after download")
            return None
        mp3_path = matches[0]

    return {
        "filename":    mp3_path.name,
        "filepath":    str(mp3_path),
        "title":       title,
        "url":         url,
        "uploader":    uploader,
        "duration_s":  duration,
        "source":      "youtube",
    }


def search_youtube(query: str, count: int = 5) -> list[str]:
    """Search YouTube and return video URLs."""
    cmd = [
        "yt-dlp",
        f"ytsearch{count}:{query}",
        "--get-id",
        "--no-playlist",
        "--match-filter", "duration < 1200",  # under 20 min
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Search failed for '{query}': {result.stderr[:100]}")
        return []
    ids = [vid_id.strip() for vid_id in result.stdout.strip().split("\n") if vid_id.strip()]
    return [f"https://www.youtube.com/watch?v={vid_id}" for vid_id in ids]


def main():
    parser = argparse.ArgumentParser(description="Download real debt collection call recordings")
    parser.add_argument("--query",   type=str, default=None, help="YouTube search query")
    parser.add_argument("--queries", action="store_true",    help="Run all built-in search queries")
    parser.add_argument("--url",     type=str, default=None, help="Single YouTube URL to download")
    parser.add_argument("--urls",    type=str, default=None, help="Text file with one URL per line")
    parser.add_argument("--count",   type=int, default=5,    help="Results per search query")
    parser.add_argument("--out",     type=str, default="data/real_calls", help="Output directory")
    parser.add_argument("--max-min", type=int, default=20,   help="Max call duration in minutes")
    args = parser.parse_args()

    if not check_ytdlp():
        sys.exit(1)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Collect URLs
    urls = []
    if args.url:
        urls = [args.url]
    elif args.urls:
        urls = [u.strip() for u in Path(args.urls).read_text().splitlines() if u.strip()]
    elif args.query:
        print(f"Searching: {args.query}")
        urls = search_youtube(args.query, args.count)
    elif args.queries:
        for q in SEARCH_QUERIES:
            print(f"Searching: {q}")
            urls.extend(search_youtube(q, args.count))
    else:
        print("Provide --url, --urls <file>, --query, or --queries")
        parser.print_help()
        sys.exit(1)

    urls = list(dict.fromkeys(urls))  # deduplicate, preserve order
    print(f"\nDownloading {len(urls)} video(s) → {out_dir}/\n")

    metadata_rows = []
    for i, url in enumerate(urls, 1):
        print(f"[{i}/{len(urls)}] {url}")
        meta = download_audio(url, out_dir, max_duration=args.max_min * 60)
        if meta:
            metadata_rows.append(meta)
            print(f"  Saved: {meta['filename']}")

    # Write metadata CSV for batch upload
    if metadata_rows:
        csv_path = out_dir / "metadata.csv"
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["filename", "title", "url", "uploader", "duration_s", "source"])
            writer.writeheader()
            for row in metadata_rows:
                writer.writerow({k: row[k] for k in ["filename", "title", "url", "uploader", "duration_s", "source"]})
        print(f"\nMetadata CSV: {csv_path}")

    print(f"\nDone. {len(metadata_rows)}/{len(urls)} downloaded.")
    print(f"\nNext steps:")
    print(f"  1. Batch process: python scripts/batch_process.py --dir {out_dir}")
    print(f"  2. Or drag the mp3 files into the Upload page")


if __name__ == "__main__":
    main()
