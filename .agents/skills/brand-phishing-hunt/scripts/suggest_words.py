#!/usr/bin/env python3
"""Suggest keywords and words that the first search revealed and brand.json lacks.

The first run of the name variation only knows the words you gave it. The
public captures then show how the fake sites really name themselves: a
nickname of the brand, a campaign, a service. This script reads the hosts
and titles of urlscan-hosts.tsv and lists the pieces that repeat and are not
in brand.json yet. Add the ones that make sense, then run permute.py and the
checks again: that second pass is what finds the unreported hosts that use
them.

It only suggests. A frequent piece is not necessarily about the brand.

Usage: suggest_words.py --brand brand.json --case cases/<case> [--top 25]
"""
import argparse
import os
import re
from collections import Counter, defaultdict

from common import FREE_HOSTING, RunLog, load_brand, read_tsv

STOP = {"www", "com", "net", "org", "app", "site", "online", "shop", "store", "html", "index", "the", "and", "for", "para", "com", "que",
        "uma", "seu", "sua", "dos", "das", "por", "de", "da", "do", "em", "no", "na", "os", "as", "br"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--case", required=True)
    ap.add_argument("--top", type=int, default=25)
    a = ap.parse_args()
    with RunLog("suggest_words.py", os.path.abspath(a.case), brand=a.brand) as log:
        brand = load_brand(a.brand)
        known = set(brand["keywords"]) | {w.lower() for w in brand.get("words", [])}
        rows = read_tsv(os.path.join(a.case, "evidence", "raw", "urlscan-hosts.tsv"))[1]
        in_names, in_titles, example = Counter(), Counter(), defaultdict(str)
        no_keyword, unnamed = 0, []
        for r in rows:
            host = r["host"]
            for s in FREE_HOSTING:
                if host.endswith("." + s):
                    host = host[: -len(s) - 1]
            labels = host.split(".")[:-1] if "." in host and host == r["host"] else host.split(".")
            text = " ".join(labels)
            if not any(k in text for k in brand["keywords"]):
                no_keyword += 1
                if any(k.lower() in r["title"].lower() for k in brand.get("title_keywords", brand["keywords"])):
                    unnamed.append((r["host"], r["title"][:70]))
            for k in brand["keywords"]:
                text = text.replace(k, " ")
            for piece in set(re.findall(r"[a-z]{3,}", text)):
                if piece not in known and piece not in STOP:
                    in_names[piece] += 1
                    example[piece] = example[piece] or r["host"]
            for piece in set(re.findall(r"[a-zà-ú]{4,}", r["title"].lower())):
                if piece not in known and piece not in STOP:
                    in_titles[piece] += 1
        top = [(w, n) for w, n in in_names.most_common(a.top) if n >= 2]
        log.stats(hosts=len(rows), suggested=len(top), hosts_without_keyword=no_keyword)
        print(f"{len(rows)} captured hosts, {no_keyword} without any brand keyword in the name (found by title only).")
        print("\nPieces that repeat in host names and are not in brand.json (count, example):")
        for w, n in top:
            print(f"  {w:<18} {n:>3}  {example[w]}")
        print("\nWords that repeat in page titles (count):")
        print("  " + ", ".join(f"{w} {n}" for w, n in in_titles.most_common(a.top) if n >= 3))
        # A nickname of the brand hides inside longer names, where counting pieces does not find it.
        print("\nHosts with the brand in the title and no keyword in the name. Read the names: a short form or nickname of the brand shows here.")
        for h, title in unnamed[:a.top]:
            print(f"  {h:<44} {title}")
        print("\nA short piece that names the brand goes to 'keywords'. A word that sits next to the brand goes to 'words'.")


if __name__ == "__main__":
    main()
