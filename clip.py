#!/usr/bin/env python3
"""Stream clipper: download a VOD section, transcribe it, find highlights,
and render vertical 9:16 clips with burned-in captions (no watermark).

Usage examples:
  python clip.py --url https://www.twitch.tv/videos/2928889524 --start 00:30:00 --end 01:00:00
  python clip.py --source local.mp4 --picks '[{"start":"00:12:05","end":"00:12:40","hook":"He did NOT see that coming"}]'
"""
import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

HYPE_WORDS = {
    "oh my god", "no way", "what the", "let's go", "lets go", "bro", "dude",
    "no no no", "wait", "what", "help", "run", "dead", "insane", "crazy",
    "how", "why", "stop", "yes", "noo", "nooo", "wow", "holy",
}

# ---------------------------------------------------------------- helpers

def hms_to_s(t):
    """'01:02:03' / '62:03' / '3723' -> seconds (float)."""
    if t is None or t == "":
        return None
    if isinstance(t, (int, float)):
        return float(t)
    parts = [float(p) for p in str(t).split(":")]
    s = 0.0
    for p in parts:
        s = s * 60 + p
    return s


def s_to_hms(s):
    s = max(0.0, float(s))
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    sec = s % 60
    return f"{h:02d}:{m:02d}:{sec:06.3f}"


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run(cmd, check=True, **kw)


def duration_of(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True).stdout.strip()
    return float(out)

# ---------------------------------------------------------------- 1. download

def download(url, start, end, out_dir):
    out = out_dir / "source.mp4"
    cmd = ["yt-dlp", "-f", "best[height<=720]/best", "--no-part",
           "-o", str(out), "--merge-output-format", "mp4"]
    if start or end:
        sec = f"*{start or '0'}-{end or 'inf'}"
        cmd += ["--download-sections", sec]
    cmd.append(url)
    run(cmd)
    if not out.exists():
        cands = sorted(out_dir.glob("source*"))
        if not cands:
            sys.exit("Download produced no file")
        cands[0].rename(out)
    return out

# ---------------------------------------------------------------- 2. transcribe

def transcribe(src, model_name, out_dir):
    cache = out_dir / "words.json"
    if cache.exists():
        return json.loads(cache.read_text())
    from faster_whisper import WhisperModel
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        str(src), language="en", word_timestamps=True, vad_filter=True,
        beam_size=1)
    segs = []
    for seg in segments:
        words = [{"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2)}
                 for w in (seg.words or []) if w.word.strip()]
        segs.append({"s": round(seg.start, 2), "e": round(seg.end, 2),
                     "text": seg.text.strip(), "words": words})
        print(f"[{s_to_hms(seg.start)}] {seg.text.strip()}", flush=True)
    cache.write_text(json.dumps(segs, ensure_ascii=False))
    return segs

# ---------------------------------------------------------------- 3. score

def loudness_per_second(src):
    """Mono 8 kHz audio -> RMS dB for each second."""
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(src), "-ac", "1", "-ar", "8000",
         "-f", "s16le", "-"], capture_output=True, check=True)
    a = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32)
    n = len(a) // 8000
    if n == 0:
        return np.zeros(1)
    a = a[: n * 8000].reshape(n, 8000)
    rms = np.sqrt((a ** 2).mean(axis=1)) + 1e-6
    return 20 * np.log10(rms)


def zscore(x):
    sd = x.std()
    return (x - x.mean()) / sd if sd > 1e-9 else np.zeros_like(x)


def score_seconds(src, segs):
    loud = loudness_per_second(src)
    n = len(loud)
    rate = np.zeros(n)
    hype = np.zeros(n)
    for seg in segs:
        for w in seg["words"]:
            i = int(w["s"])
            if 0 <= i < n:
                rate[i] += 1
        txt = seg["text"].lower()
        hits = sum(1 for k in HYPE_WORDS if k in txt)
        hits += txt.count("!")
        if hits:
            for i in range(int(seg["s"]), min(n, int(seg["e"]) + 1)):
                hype[i] += min(hits, 4)
    # Loud spikes matter most; fast talk and hype words add.
    score = 1.0 * zscore(loud) + 0.5 * zscore(rate) + 0.4 * hype
    return score


def pick_clips(score, segs, max_clips, min_len, max_len, target_len):
    n = len(score)
    k = max(1, int(target_len))
    kernel = np.ones(k) / k
    smooth = np.convolve(score, kernel, mode="same")
    # Short window finds the exact climax second inside each hot stretch.
    short = np.convolve(score, np.ones(3) / 3, mode="same")
    order = np.argsort(-smooth)
    picks = []
    for c in order:
        if len(picks) >= max_clips:
            break
        lo, hi = max(0, c - k), min(n, c + k)
        peak = int(lo + np.argmax(short[lo:hi]))
        # The clip builds up to the climax and ends right after it.
        end = min(float(n), peak + 2.0)
        start = max(0.0, end - target_len)
        if any(not (end + 5 < p["start"] or start > p["end"] + 5) for p in picks):
            continue
        start, end = snap(start, end, segs, min_len, max_len, n, peak)
        picks.append({"start": start, "end": end, "peak": float(peak),
                      "score": float(smooth[c]), "hook": ""})
    picks.sort(key=lambda p: p["start"])
    return picks


def snap(start, end, segs, min_len, max_len, n, peak=None):
    """Move cut points to sentence boundaries so lines are not chopped,
    without letting the ending drift far past the climax."""
    starts = [s["s"] for s in segs]
    ends = [s["e"] for s in segs]
    if starts:
        before = [s for s in starts if s <= start + 1.0]
        if before and start - before[-1] < 6:
            start = before[-1]
    if ends:
        after = [e for e in ends if e >= end - 0.5]
        limit = 2.5 if peak is not None else 6
        if after and after[0] - end < limit:
            end = after[0] + 0.3
    if end - start < min_len:
        start = max(0.0, end - min_len)
    if end - start > max_len:
        start = end - max_len
    return round(max(0.0, start), 2), round(min(float(n), end), 2)

# ---------------------------------------------------------------- 4. render

def ass_time(t):
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def ass_escape(text):
    return text.replace("\\", "").replace("{", "(").replace("}", ")")


def build_ass(segs, start, end, hook, path, words_per_line=3):
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,DejaVu Sans,82,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,60,60,520,1
Style: Hook,DejaVu Sans,70,&H0000F0FF,&H0000F0FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,8,60,60,230,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    words = [w for s in segs for w in s["words"] if w["e"] > start and w["s"] < end]
    for i in range(0, len(words), words_per_line):
        grp = words[i:i + words_per_line]
        g_end = grp[-1]["e"] - start
        if i + words_per_line < len(words):
            g_end = min(max(g_end, grp[0]["s"] - start + 0.25), words[i + words_per_line]["s"] - start)
        for j, w in enumerate(grp):
            # Spoken word lights up yellow, the rest of the line stays white.
            s = max(0.0, w["s"] - start)
            e = grp[j + 1]["s"] - start if j + 1 < len(grp) else g_end
            if e <= s:
                continue
            parts = [("{\\c&H00E5FF&}" + ass_escape(x["w"]).upper() + "{\\c&HFFFFFF&}")
                     if k == j else ass_escape(x["w"]).upper() for k, x in enumerate(grp)]
            text = re.sub(r"\s+([,.!?])", r"\1", " ".join(parts))
            lines.append(f"Dialogue: 1,{ass_time(s)},{ass_time(e)},Cap,,0,0,0,,{text}")
    if hook:
        lines.append(f"Dialogue: 2,{ass_time(0)},{ass_time(min(4.0, end - start))},"
                     f"Hook,,0,0,0,,{ass_escape(hook).upper()}")
    Path(path).write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


def render_part(src, segs, start, end, hook, out, preset):
    ass = out.with_suffix(".ass")
    build_ass(segs, start, end, hook, ass)
    fc = ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
          "scale=270:480,boxblur=10:2,scale=1080:1920,eq=brightness=-0.08[bg];"
          "[0:v]scale=1080:-2[fg];"
          f"[bg][fg]overlay=(W-w)/2:(H-h)/2-80,fps=30,ass={ass.as_posix()}[v]")
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}",
         "-i", str(src), "-filter_complex", fc, "-map", "[v]", "-map", "0:a?",
         "-c:v", "libx264", "-preset", preset, "-crf", "21", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", str(out)])
    ass.unlink(missing_ok=True)
    return out


def render_clip(src, segs, clip, idx, out_dir, preset, teaser=True):
    """Render one clip. With a peak and teaser on, the clip opens with a
    2-second flash of the climax, then plays the build-up into it."""
    start, end = float(clip["start"]), float(clip["end"])
    hook = clip.get("hook", "")
    out = out_dir / f"clip_{idx:02d}.mp4"
    peak = clip.get("peak")
    if not (teaser and peak is not None and start + 4 < peak < end + 1):
        tmp = render_part(src, segs, start, end, hook, out_dir / f"_main_{idx:02d}.mp4", preset)
        run(["ffmpeg", "-y", "-v", "error", "-i", str(tmp), "-c", "copy",
             "-movflags", "+faststart", str(out)])
        tmp.unlink(missing_ok=True)
        return out
    t0, t1 = max(0.0, peak - 1.0), peak + 1.0
    tease = render_part(src, segs, t0, t1, hook or "WAIT FOR IT...",
                        out_dir / f"_tease_{idx:02d}.mp4", preset)
    main = render_part(src, segs, start, end, hook, out_dir / f"_main_{idx:02d}.mp4", preset)
    lst = out_dir / f"_list_{idx:02d}.txt"
    lst.write_text(f"file '{tease.name}'\nfile '{main.name}'\n")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
         "-c", "copy", "-movflags", "+faststart", str(out)])
    for f in (tease, main, lst):
        f.unlink(missing_ok=True)
    return out


def clip_text(segs, start, end):
    return " ".join(s["text"] for s in segs if s["e"] > start and s["s"] < end).strip()

# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", help="VOD URL (Twitch/YouTube)")
    ap.add_argument("--source", help="Local video instead of --url")
    ap.add_argument("--start", default="", help="Section start HH:MM:SS")
    ap.add_argument("--end", default="", help="Section end HH:MM:SS")
    ap.add_argument("--picks", default="", help="JSON list of {start,end,hook} (times relative to the section) or a .json file")
    ap.add_argument("--max-clips", type=int, default=5)
    ap.add_argument("--min-len", type=float, default=15)
    ap.add_argument("--max-len", type=float, default=45)
    ap.add_argument("--target-len", type=float, default=28)
    ap.add_argument("--model", default="small.en")
    ap.add_argument("--creator", default="Nogla")
    ap.add_argument("--hashtags", default="#nogla #fortnitecreative #uefn #fortnite #gaming")
    ap.add_argument("--preset", default="veryfast")
    ap.add_argument("--no-teaser", action="store_true", help="Skip the climax flash at the start")
    ap.add_argument("--out", default="out")
    a = ap.parse_args()

    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if a.source:
        src = Path(a.source)
    elif a.url:
        src = download(a.url, a.start, a.end, out_dir)
    else:
        sys.exit("Give --url or --source")

    segs = transcribe(src, a.model, out_dir)

    if a.picks:
        raw = Path(a.picks).read_text() if a.picks.endswith(".json") else a.picks
        picks = [{"start": hms_to_s(p["start"]), "end": hms_to_s(p["end"]),
                  "peak": hms_to_s(p.get("peak")),
                  "hook": p.get("hook", ""), "score": None} for p in json.loads(raw)]
    else:
        score = score_seconds(src, segs)
        picks = pick_clips(score, segs, a.max_clips, a.min_len, a.max_len, a.target_len)

    # Full transcript with timestamps, for choosing better moments by hand.
    with open(out_dir / "transcript.txt", "w", encoding="utf-8") as f:
        for s in segs:
            f.write(f"[{s_to_hms(s['s'])} - {s_to_hms(s['e'])}] {s['text']}\n")

    offset = hms_to_s(a.start) or 0.0
    rows = []
    for i, clip in enumerate(picks, 1):
        out = render_clip(src, segs, clip, i, out_dir, a.preset, not a.no_teaser)
        said = clip_text(segs, clip["start"], clip["end"])
        caption = f"{a.creator} moment \U0001F602 {a.hashtags}"
        rows.append({
            "file": out.name,
            "vod_start": s_to_hms(offset + clip["start"]),
            "vod_end": s_to_hms(offset + clip["end"]),
            "length_s": round(clip["end"] - clip["start"], 1),
            "score": "" if clip["score"] is None else round(clip["score"], 2),
            "hook": clip.get("hook", ""),
            "suggested_caption": caption,
            "transcript": said[:500],
        })
        print(f"Rendered {out.name}: {rows[-1]['vod_start']} -> {rows[-1]['vod_end']}", flush=True)

    with open(out_dir / "clips.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()) if rows else ["file"])
        w.writeheader()
        w.writerows(rows)

    # Run page summary: clip list plus the transcript, so moments can be
    # chosen by hand for the next run without downloading anything.
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("## Clips\n\n| file | VOD start | VOD end | len | transcript |\n|---|---|---|---|---|\n")
            for r in rows:
                txt = r["transcript"][:160].replace("|", "/")
                f.write(f"| {r['file']} | {r['vod_start']} | {r['vod_end']} | {r['length_s']} | {txt} |\n")
            f.write("\n## Transcript (times inside the section)\n\n```\n")
            body = (out_dir / "transcript.txt").read_text(encoding="utf-8")
            f.write(body[:900_000])
            f.write("\n```\n")

    if a.url and not a.source and os.environ.get("KEEP_SOURCE") != "1":
        (out_dir / "source.mp4").unlink(missing_ok=True)
    print(f"Done: {len(rows)} clips in {out_dir}/")


if __name__ == "__main__":
    main()
