#!/usr/bin/env python3
"""Shrink rendered clips to upload size (under 3.8 MB) and write
manifest.json with a ready caption for each clip.

  python make_post.py --out out --creator Nogla --hashtags "#fortnitecreative #uefn"
"""
import argparse
import csv
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

LIMIT = 3.7 * 1024 * 1024  # bytes, under the 3.8 MB upload cap


def duration(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(p)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def shrink(src, dst):
    dur = duration(src)
    factor = 0.92
    for _ in range(4):
        total = LIMIT * 8 / dur * factor
        v = max(300_000, int(total - 96_000))
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src),
                        "-vf", "scale=720:1280", "-c:v", "libx264", "-preset", "medium",
                        "-b:v", str(v), "-maxrate", str(int(v * 1.15)), "-bufsize", str(v * 2),
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
                        "-movflags", "+faststart", str(dst)], check=True)
        if dst.stat().st_size <= LIMIT:
            return
        factor *= 0.85
    raise SystemExit(f"Could not shrink {src.name} under the limit")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    ap.add_argument("--creator", default="Nogla")
    ap.add_argument("--hashtags", default="#fortnitecreative #uefn #fortnite #gaming")
    a = ap.parse_args()

    out = Path(a.out)
    post = out / "post"
    post.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(open(out / "clips.csv", encoding="utf-8")))
    tag = "#" + a.creator.lower()
    items = []
    for r in rows:
        src = out / r["file"]
        dst = post / r["file"]
        shrink(src, dst)
        hook = (r.get("hook") or "").strip()
        title = hook if hook else f"{a.creator} did NOT expect this \U0001F602"
        caption = f"{title} | clip from {a.creator}'s stream {tag} {a.hashtags}"
        items.append({
            "file": r["file"],
            "bytes": dst.stat().st_size,
            "title": title[:95],
            "caption": caption,
            "vod_start": r["vod_start"],
            "vod_end": r["vod_end"],
            "transcript": r.get("transcript", "")[:300],
        })
        print(f"{r['file']}: {dst.stat().st_size / 1e6:.2f} MB")
    manifest = {
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": os.environ.get("GITHUB_RUN_ID", "local"),
        "creator": a.creator,
        "clips": items,
    }
    (post / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"manifest: {len(items)} clips")


if __name__ == "__main__":
    main()
