#!/usr/bin/env python3
"""Daily section queue.

  python next_section.py          -> print the next section as GitHub step outputs
  python next_section.py advance  -> move the pointer to the following section
"""
import json
import os
import sys
from pathlib import Path

SECTIONS = json.loads(Path("sections.json").read_text())
STATE = Path("state.json")


def load():
    return json.loads(STATE.read_text()) if STATE.exists() else {"next": 0}


def main():
    st = load()
    secs = SECTIONS["sections"]
    if len(sys.argv) > 1 and sys.argv[1] == "advance":
        st["next"] = st.get("next", 0) + 1
        STATE.write_text(json.dumps(st, indent=2) + "\n")
        print(f"next = {st['next']} of {len(secs)}")
        return
    i = st.get("next", 0)
    if i >= len(secs):
        out = {"done": "true"}
    else:
        s = secs[i]
        out = {"done": "false", "url": s["url"], "start": s["start"], "end": s["end"],
               "creator": s["creator"], "index": str(i),
               "hashtags": SECTIONS.get("campaigns", {}).get(
                   s.get("campaign") or SECTIONS.get("default_campaign", ""), SECTIONS).get(
                   "hashtags", SECTIONS.get("hashtags", ""))}
    gh = os.environ.get("GITHUB_OUTPUT")
    lines = "".join(f"{k}={v}\n" for k, v in out.items())
    if gh:
        with open(gh, "a") as f:
            f.write(lines)
    print(lines, end="")


if __name__ == "__main__":
    main()
