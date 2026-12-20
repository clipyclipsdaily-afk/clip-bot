#!/usr/bin/env python3
"""Prepare Marvel Contest of Champions (MCOC) campaign posts.

Uses only the campaign's approved footage (BloxClips footage library).
Keeps original audio, adds an on-screen text hook when the source has none,
a light zoom so each upload is a fresh edit, and shrinks each file to fit
the browser upload limit. Writes out/post/manifest.json for the poster.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

MAX_BYTES = int(3.6 * 1024 * 1024)
UA = {"User-Agent": "Mozilla/5.0 (clip-bot)"}


def get(url, path=None):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=300) as r:
        data = r.read()
    if path:
        with open(path, "wb") as f:
            f.write(data)
    return data


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def ass_escape(t):
    return t.replace("\\", "").replace("{", "(").replace("}", ")")


def write_hook_ass(path, hook, seconds):
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Hook,DejaVu Sans,66,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,1,0,0,0,100,100,0,0,3,18,0,8,90,90,250,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    end = f"0:00:{seconds:05.2f}"
    with open(path, "w", encoding="utf-8") as f:
        f.write(head)
        f.write(f"Dialogue: 0,0:00:00.00,{end},Hook,,0,0,0,,{{\\fad(0,250)}}{ass_escape(hook)}\n")


def render(src, dst, hook, dur, workdir):
    vf = "scale=1124:-2,crop=1080:1920,setsar=1"
    if hook:
        ass = os.path.join(workdir, "hook.ass")
        write_hook_ass(ass, hook, min(5.0, dur))
        vf += f",subtitles={ass}"
    audio_k = 96
    total_k = MAX_BYTES * 8 / 1000 / dur * 0.94
    vk = int(total_k - audio_k)
    size = "720:1280" if vk >= 650 else "540:960"
    for _ in range(6):
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", src,
               "-vf", f"{vf},scale={size}:flags=lanczos,fps=30",
               "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-pix_fmt", "yuv420p",
               "-b:v", f"{vk}k", "-maxrate", f"{int(vk * 1.3)}k", "-bufsize", f"{vk * 2}k",
               "-c:a", "aac", "-b:a", f"{audio_k}k", "-ar", "48000", "-ac", "2",
               "-movflags", "+faststart", dst]
        subprocess.run(cmd, check=True)
        b = os.path.getsize(dst)
        if b <= MAX_BYTES:
            return b, size
        vk = int(vk * 0.85)
    raise RuntimeError(f"could not shrink {dst} under limit")


def humanize(name):
    base = os.path.splitext(name)[0]
    base = re.sub(r"[_\-]+", " ", base)
    base = re.sub(r"([a-z])([A-Z])", r"\1 \2", base)
    return re.sub(r"\s+", " ", base).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=2)
    ap.add_argument("--hooks", default="mcoc_hooks.json")
    ap.add_argument("--state", default="mcoc_state.json")
    ap.add_argument("--out", default="out/post")
    ap.add_argument("--work", default="work_mcoc")
    ap.add_argument("--only", default="", help="comma separated source names (manual run, state untouched)")
    a = ap.parse_args()

    cfg = json.load(open(a.hooks))
    state = json.load(open(a.state)) if os.path.exists(a.state) else {"done": []}
    os.makedirs(a.out, exist_ok=True)
    os.makedirs(a.work, exist_ok=True)

    camp = json.loads(get(cfg["campaign_json"]))
    files = {}
    for f in camp.get("files", []):
        if f.get("kind") == "video" and f["name"] not in files:
            files[f["name"]] = f

    queue = [n for n in cfg["order"] if n in files]
    queue += sorted(n for n in files if n not in queue)  # new footage goes last
    skip = set(cfg.get("skip", []))
    if a.only:
        picks = [n for n in a.only.split(",") if n in files]
    else:
        picks = [n for n in queue if n not in skip and n not in state["done"]][: a.max]

    clips = []
    for i, name in enumerate(picks, 1):
        meta = cfg["videos"].get(name, {"hook": "", "title": f"{humanize(name)} | MCOC"})
        src = os.path.join(a.work, re.sub(r"[^A-Za-z0-9._-]", "_", name))
        if not os.path.exists(src):
            get(cfg["files_base"] + urllib.parse.quote(files[name]["url"]), src)
        dur = probe_duration(src)
        if dur < 15:
            print(f"skip {name}: {dur:.1f}s is under 15s")
            if not a.only:
                state["done"].append(name)
            continue
        out_name = f"mcoc_{i:02d}.mp4"
        dst = os.path.join(a.out, out_name)
        b, size = render(src, dst, meta.get("hook", ""), dur, a.work)
        platforms = ["youtube", "tiktok"] if dur >= 31 else ["tiktok"]
        title = meta["title"]
        clips.append({
            "file": out_name,
            "bytes": b,
            "seconds": round(dur, 1),
            "resolution": size,
            "platforms": platforms,
            "title": title,
            "youtube_title": f"{title} #shorts"[:100],
            "caption": f"{title} {cfg['hashtags']}",
            "hook": meta.get("hook", ""),
            "source": name,
        })
        print(f"made {out_name} from {name}: {dur:.1f}s {b / 1e6:.2f}MB {size} {platforms}")
        if not a.only:
            state["done"].append(name)

    left = [n for n in queue if n not in skip and n not in state["done"]]
    manifest = {
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": os.environ.get("GITHUB_RUN_ID", "local"),
        "campaign": "Marvel Contest of Champions (BloxClips)",
        "rules": "English. Approved footage only. Caption must name MCOC and use #mcoc. Never tag @marvelchampions. Submit link within 30 minutes of posting.",
        "queue_left": len(left),
        "clips": clips,
    }
    json.dump(manifest, open(os.path.join(a.out, "manifest.json"), "w"), indent=2, ensure_ascii=False)
    if not a.only:
        json.dump(state, open(a.state, "w"), indent=2)

    summ = os.environ.get("GITHUB_STEP_SUMMARY")
    if summ:
        with open(summ, "a") as f:
            f.write(f"## MCOC posts ({len(clips)} made, {len(left)} left in queue)\n\n| file | seconds | MB | platforms | title |\n|---|---|---|---|---|\n")
            for c in clips:
                f.write(f"| {c['file']} | {c['seconds']} | {c['bytes'] / 1e6:.2f} | {', '.join(c['platforms'])} | {c['title']} |\n")
    if not left:
        print("::warning::MCOC queue is empty. Add new footage names or switch campaign.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
