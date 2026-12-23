#!/usr/bin/env python3
"""A sync never leaves a customer's DNS without its template, not for a moment.

Seen on a live system (December 2026): a customer on a template without
downloads had one name answered with the relay, once, while the names asked
beside it in the same second went direct. Every sync emptied the chain that
points each address at its template's resolver and filled it again a rule at a
time, one nft at a time: a question arriving in between fell through to the
main resolver, which routes everything.

What has to hold, on a real nftables (a network namespace of its own):
- after every single change nft makes, each address still has its resolver;
- an address moved from one template to another goes from the one to the other;
- a chain something else emptied is whole again after the next sync;
- a change nft refuses leaves the one in place, and one bad address costs
  nobody else their template.
"""
import importlib.machinery
import importlib.util
import os
import re
import shutil
import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

NFT = "/usr/sbin/nft"
if os.environ.get("REDIRECT_SWAP") != "1":
    can = shutil.which("unshare") and os.path.exists(NFT) and subprocess.run(
        ["unshare", "-n", NFT, "add", "table", "ip", "t"], capture_output=True).returncode == 0
    if not can:
        print("  skip  needs root, unshare and nft")
        sys.exit(0)
    sys.exit(subprocess.run(["unshare", "-n", sys.executable, os.path.abspath(__file__)],
                            env=dict(os.environ, REDIRECT_SWAP="1")).returncode)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


spec = importlib.util.spec_from_loader("sync", importlib.machinery.SourceFileLoader(
    "sync", os.path.join(ROOT, "templates", "smartdns-sync")))
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)
real_run = subprocess.run


def kernel():
    """{address: {proto: port}} as the kernel has it this moment."""
    text = real_run([NFT, "list", "table", "ip", sync.NAT_TABLE],
                    capture_output=True, text=True).stdout
    sets = {name: re.findall(r"\d+\.\d+\.\d+\.\d+", body) for name, body in
            re.findall(r"set (prof_\S+) \{(.*?)\n\t\}", text, re.S)}
    out = {}
    for name, proto, port in re.findall(
            r"ip saddr @(prof_\S+) (udp|tcp) dport 53 redirect to :(\d+)", text):
        for ip in sets.get(name, []):
            out.setdefault(ip, {}).setdefault(proto, int(port))
    return out


seen = []


def watched(args, **kw):
    r = real_run(args, **kw)
    if args and args[0] == NFT and not {"list", "-j"} & set(args):
        seen.append(kernel())
    return r


sync.subprocess.run = watched
A, B, C = "203.0.113.5", "203.0.113.6", "203.0.113.7"


def both(port):
    return {"udp": port, "tcp": port}


def apply(ports, who):
    del seen[:]
    sync.apply_redirects(ports, who)
    return list(seen)


ports = {"2": 5300, "3": 5301}
print("the first sync")
apply(ports, {A: "2", B: "3", C: "3"})
want = {A: both(5300), B: both(5301), C: both(5301)}
check("each address has its template's resolver", kernel() == want, kernel())

print("the same again, every half minute")
steps = apply(ports, {A: "2", B: "3", C: "3"})
check("nobody is without it at any step", all(s == want for s in steps),
      "%d of %d steps differ" % (sum(s != want for s in steps), len(steps)))

print("an address moved")
steps = apply(ports, {A: "3", B: "3", C: "3"})
check("goes from the one to the other", kernel()[A] == both(5301), kernel())
check("  and is never on neither", all(s.get(A) in (both(5300), both(5301)) for s in steps),
      [s.get(A) for s in steps])
check("  nor does it cost the others theirs",
      all(s.get(B) == both(5301) and s.get(C) == both(5301) for s in steps))

print("a template nobody is on any more")
apply({"3": 5301}, {A: "3", B: "3", C: "3"})
listed = real_run([NFT, "list", "table", "ip", sync.NAT_TABLE], capture_output=True, text=True).stdout
check("its set is gone", "prof_2" not in listed and "prof_3" in listed)

print("emptied from outside")
real_run([NFT, "flush", "chain", "ip", sync.NAT_TABLE, "pre"])
check("(it is empty)", kernel() == {})
apply({"3": 5301}, {A: "3", B: "3", C: "3"})
check("whole again after the next sync", kernel() == {x: both(5301) for x in (A, B, C)}, kernel())
real_run([NFT, "delete", "table", "ip", sync.NAT_TABLE])
apply({"3": 5301}, {A: "3"})
check("and with the table itself gone", kernel() == {A: both(5301)}, kernel())

print("something nft will not take")
apply(ports, {A: "2", B: "3"})
apply(ports, {A: "2", B: "3", "not an address": "3"})
check("one bad address costs nobody their template",
      kernel() == {A: both(5300), B: both(5301)}, kernel())
apply({"2": 5300, "3": 99999999}, {A: "2", B: "3"})
check("a change refused leaves the one in place",
      kernel() == {A: both(5300), B: both(5301)}, kernel())

print("nobody on a template")
apply({}, {})
check("nobody is redirected", kernel() == {})

print()
print("FAILED: %d" % len(fails) if fails else "all ok")
sys.exit(1 if fails else 0)
