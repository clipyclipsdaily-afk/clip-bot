#!/usr/bin/env python3
"""Prepare rendered stream clips for posting at full quality and write
manifest.json with a ready title and caption for each clip.

  python make_post.py --out out --creator "Girlies Cup" --hashtags "#GirliesCup #fortnite"

Clips stay 1080x1920. The poster uploads big files in pieces, so nothing is
shrunk. Titles come from the clip's hook, else from the rotating list in
sections.json ("titles").
"""
import argparse
import csv
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path


def campaign_for(allcfg, index, creator):
    """Campaign settings for this section (per-section "campaign" key), else the default."""
    camps = allcfg.get("campaigns") or {}
    secs = allcfg.get("sections") or []
    key = None
    if 0 <= index < len(secs):
        sec = secs[index]
        if not creator or sec.get("creator", "").lower() == creator.lower():
            key = sec.get("campaign")
    key = key or allcfg.get("default_campaign")
    return camps.get(key, allcfg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    ap.add_argument("--creator", default="")
    ap.add_argument("--hashtags", default="")
    ap.add_argument("--sections", default="sections.json")
    ap.add_argument("--index", type=int, default=0, help="section index, picks the title rotation")
    a = ap.parse_args()

    allcfg = json.loads(Path(a.sections).read_text()) if Path(a.sections).exists() else {}
    cfg = campaign_for(allcfg, a.index, a.creator)
    titles = cfg.get("titles") or [f"{a.creator} did NOT expect this"]
    out = Path(a.out)
    post = out / "post"
    post.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(open(out / "clips.csv", encoding="utf-8")))
    tag = "#" + re.sub(r"[^a-z0-9]", "", a.creator.lower()) if a.creator else ""
    items = []
    for n, r in enumerate(rows):
        src = out / r["file"]
        dst = post / r["file"]
        shutil.copyfile(src, dst)
        hook = (r.get("hook") or "").strip()
        title = hook if hook else titles[(a.index * 3 + n) % len(titles)]
        tags = a.hashtags if tag.lower() in a.hashtags.lower() else f"{tag} {a.hashtags}".strip()
        caption = f"{title} | {a.creator} {tags}".strip()
        items.append({
            "file": r["file"],
            "bytes": dst.stat().st_size,
            "platforms": ["youtube", "tiktok"],
            "title": title[:95],
            "youtube_title": f"{title[:90]} #shorts",
            "caption": caption,
            "vod_start": r["vod_start"],
            "vod_end": r["vod_end"],
            "transcript": r.get("transcript", "")[:300],
        })
        print(f"{r['file']}: {dst.stat().st_size / 1e6:.2f} MB")
    manifest = {
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": os.environ.get("GITHUB_RUN_ID", "local"),
        "campaign": cfg.get("campaign", ""),
        "campaign_url": cfg.get("campaign_url", ""),
        "rules": cfg.get("rules", ""),
        "creator": a.creator,
        "clips": items,
    }
    (post / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"manifest: {len(items)} clips")


if __name__ == "__main__":
    main()
