"""A stand-in for `orberad` that writes down what it was asked. ORBERAD_FAKE_FAIL names words that
fail."""

import json
import os
import sys

log, words = sys.argv[1], sys.argv[2:]
text = sys.stdin.read() if words and words[-1] == "-" else None
with open(log, "a", encoding="utf-8") as handle:
    handle.write(json.dumps({"words": words, "stdin": text}) + "\n")
if words and words[0] in os.environ.get("ORBERAD_FAKE_FAIL", "").split():
    print("error: refused by the stand-in", file=sys.stderr)
    sys.exit(3)
