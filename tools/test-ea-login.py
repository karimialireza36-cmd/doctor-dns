#!/usr/bin/env python3
"""EA's sign-in page through the service.

EA FC 27 opens signin.ea.com inside the game. Its scripts and styles come from
eaaccounts.akamaized.net, which was not routed: on a PS5 in Iran the page
stayed white and nothing after it was asked for. Routed, the same console went
on to accounts.ea.com, gateway.grpc.ea.com and utas (December 2026).
"""
import json
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
NAME = "eaaccounts.akamaized.net"
fails = []


def check(label, cond):
    print(("  ok   " if cond else "  FAIL ") + label)
    if not cond:
        fails.append(label)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


services = json.loads(read("domains/services.json"))["services"]
main = next(g for s in services if s["key"] == "ea" for g in s["groups"] if g["key"] == "main")
listed = read("domains/domains.txt").splitlines()
check("the sign-in page's files are in EA's main group", NAME in main["domains"])
check("and in the shared list", NAME in listed)
check("the installer carries it", "#" + NAME in read("doctor-dns.sh").splitlines())
every = {d for s in services for g in s["groups"] for d in g["domains"]} | set(listed)
check("not all of akamaized.net", "akamaized.net" not in every)
print("FAILED: %d" % len(fails) if fails else "all ok")
sys.exit(1 if fails else 0)
