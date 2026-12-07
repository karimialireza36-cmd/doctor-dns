#!/usr/bin/env python3
"""Mortal Kombat 1 online through the service.

What has to hold: the two wbagora.com names Mortal Kombat 1 signs in and goes
online through - k1-api.wbagora.com and prod-network-api.wbagora.com, plain
HTTPS on 443 - are routed, in the Warner group and in domains.txt. Without
them, on a PS5 in Iran (December 2026), the online menu stops at "There was an
error contacting the Mortal Kombat 1 Server"; with them routed it opened.

wbagora.com itself is never routed. A routed name takes every name under it,
and the match servers are us-east-1-k1-realtime-N.wbagora.com: they have to
stay direct (seen going direct while the online menu worked; forcing them
through a proxy has been reported to break online matches).
"""
import json
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = []

MK1_HTTPS = {"k1-api.wbagora.com", "prod-network-api.wbagora.com"}
REALTIME = "us-east-1-k1-realtime-3.wbagora.com"


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def covered(name, routed):
    """True if a routed entry takes this name (itself or a parent)."""
    parts = name.split(".")
    return any(".".join(parts[i:]) in routed for i in range(len(parts) - 1))


with open(os.path.join(ROOT, "domains", "domains.txt"), encoding="utf-8") as fh:
    listed = {l.strip() for l in fh if l.strip() and not l.startswith("#")}

with open(os.path.join(ROOT, "domains", "services.json"), encoding="utf-8") as fh:
    services = json.load(fh)


def groups(node):
    if isinstance(node, dict):
        if "key" in node and "domains" in node:
            yield node
        for v in node.values():
            yield from groups(v)
    elif isinstance(node, list):
        for v in node:
            yield from groups(v)


all_groups = list(groups(services))
wb = [g for g in all_groups if g["key"] == "wbgames"]
check("one wbgames group", len(wb) == 1, len(wb))
wb_domains = set(wb[0]["domains"]) if wb else set()
grouped = set()
for g in all_groups:
    grouped |= set(g["domains"])

for n in sorted(MK1_HTTPS):
    check("%s in the Warner group" % n, n in wb_domains)
    check("%s in domains.txt" % n, n in listed)

check("wbagora.com itself in no group", "wbagora.com" not in grouped)
check("wbagora.com itself not in domains.txt", "wbagora.com" not in listed)
check("the match host stays direct (domains.txt)", not covered(REALTIME, listed))
check("the match host stays direct (groups)", not covered(REALTIME, grouped))

with open(os.path.join(ROOT, "doctor-dns.sh"), encoding="utf-8") as fh:
    installer = fh.read()
for n in sorted(MK1_HTTPS):
    check("%s in the built installer" % n, ("#" + n + "\n") in installer)

if fails:
    print("FAIL: %d" % len(fails))
    sys.exit(1)
print("all ok")
