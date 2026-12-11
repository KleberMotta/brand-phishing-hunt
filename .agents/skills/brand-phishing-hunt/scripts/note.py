#!/usr/bin/env python3
"""Record a decision of the analyst, in one or two sentences.

The scripts log what they ran. They cannot log why you chose something. Use
this at the four moments where a later reader would otherwise have to guess:

  brand           how brand.json was filled or changed (domains, words, fingerprints)
  triage          the rule used to choose what entered the case and what stayed out
  classification  why a borderline host went up, down or out
  deviation       a step of the skill that was skipped or done another way, and why
  limit           something that could not be done (blocked page, failed source)

The note goes to decisions.md, for people, and to runs.jsonl, so it appears in
the timeline between the runs it explains. Pass --session with the id of the
agent conversation when there is one: it is the only way to find the commands
and helper scripts that never touched these scripts.

Usage: note.py --case cases/<case> --kind triage "kept hosts that answer and carry the brand in the title"
"""
import argparse
import os

from common import append_log, now_local


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--kind", required=True, choices=["brand", "triage", "classification", "deviation", "limit", "other"])
    ap.add_argument("--session", default="", help="id of the agent conversation, if any")
    ap.add_argument("text")
    a = ap.parse_args()
    at = now_local()
    text = " ".join(a.text.split())
    case = os.path.abspath(a.case)
    os.makedirs(case, exist_ok=True)
    with open(os.path.join(case, "decisions.md"), "a", encoding="utf-8") as f:
        f.write(f"- {at} [{a.kind}] {text}\n")
    entry = {"kind": "note", "note_kind": a.kind, "started_at": at, "text": text}
    if a.session:
        entry["session"] = a.session
    append_log(case, entry)
    print(f"noted [{a.kind}]")


if __name__ == "__main__":
    main()
