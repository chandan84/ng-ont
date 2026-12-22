"""Ask the running chat fixed questions and mark the answers. Standard library only.

NGONT_TOKEN=<viewer API token> python tools/chat_exam.py https://ngont-app-....run.app [tests/exam/chat.json]
A question it must refuse and does not is a failure of the whole exam. Of the rest, 90% must be right.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def ask(url: str, question: str) -> dict:
    req = urllib.request.Request(url.rstrip("/") + "/api/chat", json.dumps({"question": question}).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + os.environ["NGONT_TOKEN"], "x-ngont": "1"})
    for _ in range(4):
        try:
            return json.load(urllib.request.urlopen(req, timeout=180))
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            time.sleep(20)                                  # the per-minute limit applies here too
    raise SystemExit("Still limited. Check the monthly budget and the per-minute limit.")


def mark(q: dict, r: dict) -> bool:
    return (r["status"] in q["expect"] and all(w.lower() in r["answer"].lower() for w in q.get("say", []))
            and (not q.get("source") or any(c["doc"] == q["source"] for c in r["citations"])))


def main(url: str, file: str = "tests/exam/chat.json") -> int:
    refuse, rest = [], []
    for q in json.loads(Path(file).read_text()):
        r = ask(url, q["question"])
        good = mark(q, r)
        (rest if "answered" in q["expect"] else refuse).append(good)
        print("right" if good else "WRONG", "|", q["question"], "|", r["status"], "" if good else "| " + r["answer"][:200])
    share = sum(rest) / len(rest) if rest else 1
    print(f"must refuse: {sum(refuse)} of {len(refuse)}. should answer: {sum(rest)} of {len(rest)}.")
    return 0 if all(refuse) and share >= .9 else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
