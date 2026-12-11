#!/usr/bin/env python3
"""Generate candidate names for a brand. Nothing is sent to the network.

Two lists come out:
  names-domains.txt   registrable domains, built by dnstwist (typos, hyphens,
                      dictionary words around each brand keyword) over the
                      TLDs in brand.json
  names-freehost.txt  the same keyword and word combinations as subdomains of
                      free-hosting suffixes, which dnstwist does not cover

Usage: permute.py --brand brand.json --out cases/<case>/evidence/raw
"""
import argparse
import itertools
import json
import os
import sys

from common import FREE_HOSTING, RunLog, case_dir_of, is_official, load_brand, now_local

try:
    import dnstwist
except ImportError:
    sys.exit("dnstwist is not installed. Run: pip install -r requirements.txt")

# Typo fuzzers that stay small. Homoglyphs produce thousands of names per
# seed, so they run only when brand.json asks for them.
TYPO_FUZZERS = ["addition", "omission", "repetition", "replacement", "transposition",
                "insertion", "vowel-swap", "hyphenation"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    with RunLog("permute.py", case_dir_of(a.out), brand=a.brand) as log:
        brand = load_brand(a.brand)
        words = [w.lower() for w in brand.get("words", [])]
        tlds = [t.lower().lstrip(".") for t in brand.get("tlds", ["com"])]
        fuzzers = list(brand.get("fuzzers", TYPO_FUZZERS))
        if brand.get("homoglyphs"):
            fuzzers.append("homoglyph")

        domains, by_fuzzer = set(), {}
        for kw in brand["keywords"]:
            for i, tld in enumerate(tlds):
                fz = dnstwist.Fuzzer(f"{kw}.{tld}", dictionary=words)
                # Typos run once per keyword, on the first TLD. The word
                # combinations run on every TLD.
                fz.generate(fuzzers=(fuzzers if i == 0 else []) + ["dictionary", "*original"])
                for d in fz.domains:
                    name = d["domain"]
                    if is_official(name, brand) or name in domains:
                        continue
                    domains.add(name)
                    by_fuzzer[d["fuzzer"]] = by_fuzzer.get(d["fuzzer"], 0) + 1

        free = set()
        suffixes = brand.get("free_hosting", FREE_HOSTING)
        for kw in brand["keywords"]:
            labels = {kw}
            for w, sep in itertools.product(words, ("", "-")):
                labels.add(f"{kw}{sep}{w}")
                labels.add(f"{w}{sep}{kw}")
            for label, suffix in itertools.product(sorted(labels), suffixes):
                if not is_official(f"{label}.{suffix}", brand):
                    free.add(f"{label}.{suffix}")

        os.makedirs(a.out, exist_ok=True)
        for fn, names in (("names-domains.txt", domains), ("names-freehost.txt", free)):
            with open(os.path.join(a.out, fn), "w", encoding="utf-8") as f:
                f.write("\n".join(sorted(names)) + "\n")
        stats = {"generated_at": now_local(), "dnstwist_version": dnstwist.__version__,
                 "keywords": brand["keywords"], "words": len(words), "tlds": tlds,
                 "domains": len(domains), "free_hosting": len(free), "by_fuzzer": by_fuzzer}
        with open(os.path.join(a.out, "names-stats.json"), "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=1)
        print(f"{len(domains)} domain names, {len(free)} free-hosting names -> {a.out}")

        log.stats(domains=len(domains), free_hosting=len(free), keywords=len(brand["keywords"]), words=len(words), tlds=len(tlds))
        log.wrote(os.path.join(a.out, "names-domains.txt"), os.path.join(a.out, "names-freehost.txt"))

if __name__ == "__main__":
    main()
