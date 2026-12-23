#!/usr/bin/env python3
"""Names a game needs that nothing here knows are found and told, never routed.

Seen on a live system (December 2026): a game's sign-in page stayed white for
days. Its files came from a CDN host the catalogue did not have; the name went
direct, Iran's line choked it, and only a customer's ticket and an evening of
smartdns-watch showed which name it was.

What has to hold:
- off as shipped, and off means no process and nothing kept;
- only a name no rule is about, right after a routed one, by two accounts or
  more - one person's browsing is never told - and never beside who asked;
- a name Iran's DNS filters, or that is direct, pinned, forwarded or closed on
  purpose, is not looked at;
- a customer cannot have the relay try names of their own;
- the relay compares with the exit itself: its own 443 carries routed names
  alone, and could never have told;
- the operator's word is the only thing that routes one.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(name):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(
        name, os.path.join(ROOT, "templates", "smartdns-" + name)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


panel, sync, admin = load("panel"), load("sync"), load("admin")
with open(os.path.join(ROOT, "domains", "services.json"), encoding="utf-8") as fh:
    SERVICES = json.load(fh)["services"]
CATALOGUE = SERVICES + [panel.CUSTOM_SERVICE]
tmp = tempfile.mkdtemp()
ME = "198.51.100.1"
IP = {n: "203.0.113.%d" % n for n in range(1, 9)}
GAME = "accounts.ea.com"                    # routed
HOST = "newgame-assets.akamaized.net"       # a rented CDN host nothing knows
KIN = "assets.newshard.ea.example"
STRANGER = "api.some-new-game.com"

clock = [1_800_000_000.0]


def finder(accounts=8, rules=("ruled.example", "ea.com"), routed=("ea.com",)):
    f = sync.Finder(clock=lambda: clock[0])
    f.setup({IP[n]: n for n in range(1, accounts + 1)},
            {IP[n]: set(rules) for n in range(1, accounts + 1)}, set(routed))
    return f


def play(f, who, *names, verdict="direct 9.9.9.9"):
    """A game's name through the relay, then these right after it."""
    f.feed(IP[who], GAME, "via relay")
    for n in names:
        clock[0] += 1
        f.feed(IP[who], n, verdict)


print("what counts")
f = finder()
play(f, 1, HOST)
check("one account's is not told", f.report() == [] and f.to_try() == [])
play(f, 1, HOST, HOST, HOST)
check("  however often it asks", f.report() == [] and f.to_try() == [])
f.setup({IP[1]: 1, IP[2]: 1, IP[3]: 3}, {IP[n]: set() for n in (1, 2, 3)}, {"ea.com"})
play(f, 2, HOST)
check("  nor from a second address of its own", f.to_try() == [])
play(f, 3, HOST)
check("a second account's is tried", f.to_try() == [HOST], f.to_try())
check("  and told only once it was", f.report() == [])
f.result(HOST, "choked", "timeout, exit: HTTP 404")
check("  with the routed name before it and a count, no more",
      f.report() == [[HOST, GAME, 2, "choked", "timeout, exit: HTTP 404"]], f.report())
f.delivered(f.report())
check("  once", f.report() == [] and f.to_try() == [])
play(finder(), 3, HOST)
f.setup({IP[n]: n for n in (1, 3, 4)}, {IP[n]: set() for n in (1, 3, 4)}, {"ea.com"})
play(f, 4, HOST)
check("  and again when more ask", [r[2] for r in f.report()] == [3], f.report())

f = finder()
for n in (1, 2):
    f.feed(IP[n], HOST, "direct 9.9.9.9")
    clock[0] += 5
    f.feed(IP[n], GAME, "via relay")
    clock[0] += sync.FIND_NEAR + 1
    f.feed(IP[n], HOST, "direct 9.9.9.9")
check("not beside a routed one, before it or long after: not even kept",
      not f.names and f.to_try() == [] and f.report() == [])

f = finder()
for n in (1, 2):
    play(f, n, HOST, verdict="filtered in Iran")
    play(f, n, HOST, verdict="no such name")
    play(f, n, HOST, verdict="no answer")
    play(f, n, "x.ruled.example", "ruled.example", "bad name", "9.9.9.9", "localhost")
check("filtered, closed, or under a rule of any kind: never", not f.names, f.names)
f.feed("203.0.113.99", HOST, "direct 9.9.9.9")
check("an address that is nobody's counted: never", not f.names)

print("names people browse, and names a customer picks")
f = finder()
for n in (1, 2, 3):
    play(f, n, STRANGER, "www.news.example")
    clock[0] += 3600
    f.feed(IP[n], "www.news.example", "direct 9.9.9.9")
check("a stranger's name is told untried, never tried unasked",
      f.to_try() == [] and [r[0] for r in f.report()] == [STRANGER]
      and f.report()[0][3] == "untried", f.report())
f.setup(f.who, f.rules, f.routed, [STRANGER])
check("  but tried when the operator says so", f.to_try() == [STRANGER] and f.report() == [])
f.result(STRANGER, "refused", "HTTP 403, exit: HTTP 200")
check("  and then told", [r[3] for r in f.report()] == ["refused"], f.report())
f = finder(routed=("ea.com", "newshard.co.uk"))
check("kin is one's own domain, not a country's second level",
      f.kin("a.newshard.co.uk") and f.kin("x.y.ea.com") and not f.kin("evil.co.uk")
      and not f.kin("evil-ea.com") and not f.kin("akamaized.net.evil.com"))
f = finder()
many = ["h%d.akamaized.net" % i for i in range(sync.FIND_PER_ACCOUNT + 50)]
for n in (1, 2):
    for i in range(0, len(many), 20):
        play(f, n, *many[i:i + 20])
    if n == 1:
        check("one account brings no more than its share",
              len(f.names) == sync.FIND_PER_ACCOUNT, len(f.names))
tried = 0
while f.to_try():
    check("a few at a time", len(f.to_try()) <= sync.FIND_AT_ONCE) if not tried else None
    for name in f.to_try():
        f.result(name, "open", "HTTP 404")
        tried += 1
check("and no more than the day's are tried", tried == sync.FIND_TRIES, tried)
clock[0] += 86400
f.feed(IP[1], GAME, "via relay")
check("a day later all of it is gone", not f.names and not f.tried and not f.sent)

print("the relay's trial")
calls = []
line = {}
real = sync.tls_probe, sync.ask_a, sync.exit_ways
sync.ask_a = lambda name: ["9.9.9.1", "9.9.9.2", "9.9.9.3"]
sync.exit_ways = lambda: [("127.0.0.1", 18443), ("192.0.2.9", 443)]


def fake(host, address=None, timeout=6.0, port=443):
    calls.append((address, port))
    got = line[(address, port)]
    return list(got.pop(0) if isinstance(got, list) and isinstance(got[0], tuple) else got) + [5]


def trial(direct, tunnel=("ok", "HTTP 404"), exit_=("ok", "HTTP 404")):
    del calls[:]
    line.clear()
    line.update({("127.0.0.1", 18443): tunnel, ("192.0.2.9", 443): exit_})
    line.update({("9.9.9.%d" % (i + 1), 443): d for i, d in enumerate(direct)})
    return sync.find_verdict(HOST)


sync.tls_probe = fake
ok, dead = ("ok", "HTTP 404"), ("fail", "timeout")
check("the same both ways: open", trial([ok, ok, dead])[0] == "open")
got = trial([dead, dead, ok])
check("not reached: choked, with how", got == ("choked", "timeout, exit: HTTP 404"), got)
check("  after a second look", calls.count(("9.9.9.1", 443)) == 2)
check("  against the exit, never this relay's own 443", ("127.0.0.1", 443) not in calls
      and calls[0] == ("127.0.0.1", 18443))
check("Iran answered otherwise: refused",
      trial([("ok", "HTTP 403")] * 3) == ("refused", "HTTP 403, exit: HTTP 404"))
check("another's certificate: choked", trial([("fail", "certificate")] * 3)[0] == "choked")
check("a dropped handshake alone is no verdict", trial([[dead, ok], [dead, ok], ok])[0] == "open")
check("the tunnel down: the exit itself", trial([ok] * 3, tunnel=dead)[0] == "open"
      and ("192.0.2.9", 443) in calls)
check("no HTTPS there either: not to be said", trial([ok] * 3, dead, dead)[0] == "unknown")
sync.ask_a = lambda name: []
check("no address: not to be said", trial([ok] * 3)[0] == "unknown")
sync.tls_probe, sync.ask_a, sync.exit_ways = real

sync.CFG = {"SELF_IP": ME, "TUNNEL": "backpack"}
real_exit = sync.current_exit_ip
sync.current_exit_ip = lambda: "192.0.2.9"
sync.EXIT_PLAN["order"] = ["192.0.2.9", "192.0.2.10"]
sync.NODE_TUNNELS["192.0.2.10"] = 20000
check("the ways to an exit, tunnels first", sync.exit_ways() == [
    ("127.0.0.1", 18443), ("192.0.2.9", 443), ("127.0.0.1", 20000), ("192.0.2.10", 443)],
    sync.exit_ways())
sync.current_exit_ip = real_exit

print("the switch")
started, stopped = [], []


class Proc:
    stdout = ()

    def __init__(self, cmd, **kw):
        started.append(cmd)

    def poll(self):
        return None

    def terminate(self):
        stopped.append(1)

    def wait(self, t=None):
        return 0


for d in ("d", "base", "prof"):
    os.makedirs(os.path.join(tmp, d))
for path, text in (
        ("d/hijack.conf", "address=/ea.com/%s\naddress=/everything.example/%s\n" % (ME, ME)),
        ("base/shared.conf", "server=/shared.example/#\n"),
        ("prof/2.conf", "port=5300\naddress=/ea.com/%s\nserver=/dl.example/#\n"
                        "address=/pinned.example/9.9.9.9\naddress=/closed.example/\n"
                        "server=/separate.example/1.1.1.1\n" % ME)):
    with open(os.path.join(tmp, path), "w") as fh:
        fh.write(text)
sync.DNSMASQ_D, sync.BASE_DIR, sync.PROFILE_DIR = (os.path.join(tmp, d) for d in ("d", "base", "prof"))
sync.GATE_CONF = os.path.join(tmp, "prof", "gate.conf")
sync.WATCH = os.path.join(ROOT, "templates", "smartdns-watch")
sync.is_single = lambda: False
sync.try_found = lambda: None
real_popen, sync.subprocess.Popen = sync.subprocess.Popen, Proc
allowed = [{"ip": IP[1], "uid": 1}, {"ip": IP[2], "uid": 2}, {"ip": IP[3], "uid": 3}]
place = {IP[1]: "2"}
for said in (None, {}, {"on": False}, {"on": 1}, "on", []):
    sync.follow_finder(said, allowed, {"2": 5300}, place)
check("a panel that says nothing, or off: nothing runs", not started and not sync.FINDER.who)
on = {"on": True, "skip": [3], "try": [STRANGER, "bad name", 5]}
sync.follow_finder(on, allowed, {"2": 5300}, place)
check("on: one watch, for the accounts that count",
      [c[1:] for c in started] == [["--json", IP[1], IP[2]]], started)
check("  apart from the DNS report's", sync.QLOG["proc"] is None)
check("  by each one's own resolver", all(
    sync.covered_by(n, sync.FINDER.rules[IP[1]]) for n in (
        "x.ea.com", "dl.example", "pinned.example", "closed.example", "a.separate.example",
        "shared.example")) and not sync.covered_by("everything.example", sync.FINDER.rules[IP[1]])
    and sync.covered_by("everything.example", sync.FINDER.rules[IP[2]]))
check("  and the names to try, checked", sync.FINDER.asked == [STRANGER], sync.FINDER.asked)
sync.follow_finder(on, allowed, {"2": 5300}, place)
check("the same again starts nothing", len(started) == 1)
play_f, sync.FINDER.clock = sync.FINDER, time.time
play_f.feed(IP[1], GAME, "via relay")
play_f.feed(IP[1], HOST, "direct 9.9.9.9")
sync.follow_finder(None, allowed, {"2": 5300}, place)
check("off again: stopped and forgotten", stopped and not play_f.names and not play_f.who
      and not play_f.asked and sync.FIND["proc"] is None)
sync.is_single = lambda: True
sync.follow_finder(on, allowed, {"2": 5300}, place)
check("a single machine is not in Iran: nothing", len(started) == 1)
sync.subprocess.Popen = real_popen

print("the panel")
store = panel.Store(os.path.join(tmp, "panel.db"))
default = store.ensure_default_template(CATALOGUE)["id"]
tid = store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('game', 0, ?)",
                (panel.now(),)).lastrowid
other = store.run("INSERT INTO templates (name, is_default, created_at) VALUES ('other', 0, ?)",
                  (panel.now(),)).lastrowid
store.run("INSERT INTO template_services VALUES (?, 'custom', 'main')", (tid,))
row = lambda n: store.one("SELECT * FROM found_names WHERE name = ?", (n,))
told = []
panel.emit_admin = lambda s, event, data: told.append((event, data))
tell = lambda *r: panel.record_found(store, [list(r)], CATALOGUE)
cmd = lambda *a: panel.found_cmd(store, list(a), CATALOGUE)

check("off as shipped: the relays are told nothing", panel.find_wanted(store) is None)
tell(HOST, GAME, 2, "choked", "timeout")
check("  and what comes is not kept", row(HOST) is None)
cmd("on")
store.run("INSERT INTO users (phone, first_name, created_at, status) VALUES ('1', 't', ?, 'active')",
          (panel.now(),))
store.run("INSERT INTO users (phone, first_name, created_at, status) VALUES"
          " ('2', 't', '2026-01-01T00:00:00+00:00', 'active')")
want = panel.find_wanted(store)
check("on: with the accounts too new to count", want == {"on": True, "skip": [1], "try": []}, want)

tell(HOST, GAME, 2, "choked", "timeout, exit: HTTP 404")
r = row(HOST)
check("kept with the game it was asked after", r and (r["service"], r["accounts"], r["verdict"],
      r["state"]) == ("ea", 2, "choked", "new"), dict(r) if r else None)
check("  and the operator's bots told, without who",
      len(told) == 1 and told[0][0] == "name.found" and set(told[0][1]) == {
          "text", "name", "service", "near", "accounts", "verdict"}, told)
check("no column says who", not {"user_id", "ip", "relay"} & set(r.keys()))
tell(HOST, GAME, 5, "open", "HTTP 404")
check("another relay's better line does not hide it; told once",
      row(HOST)["accounts"] == 5 and row(HOST)["verdict"] == "choked"
      and row(HOST)["detail"].startswith("timeout") and len(told) == 1)
tell(STRANGER, GAME, 3, "untried", "")
check("one that was not tried is kept and not told", row(STRANGER) and len(told) == 1)

store.run("INSERT INTO blocked_domains (domain, all_templates, added_at) VALUES ('shut.example', 1, ?)"
          if "added_at" in {c[1] for c in store.db.execute("PRAGMA table_info(blocked_domains)")}
          else "INSERT INTO blocked_domains (domain, all_templates, created_at) VALUES"
               " ('shut.example', 1, ?)", (panel.now(),))
store.run("INSERT INTO custom_domains (domain, added_at) VALUES ('mine.example', ?)", (panel.now(),))
notgame = next(d for s in SERVICES for g in s["groups"] for d in g["domains"]
               if g.get("section", s.get("section")) not in ("games", "downloads"))
for n, near, why in (("x.ea.com", GAME, "the catalogue has it"),
                     ("a.mine.example", GAME, "it is the operator's own"),
                     ("a.shut.example", GAME, "it is closed"),
                     ("fresh.example", notgame, "beside no game"),
                     ("fresh.example", "", "beside nothing"),
                     ("<b>.example", GAME, "no name at all")):
    tell(n, near, 4, "choked", "x")
    check("not kept: " + why, row(n) is None)
for bad in (None, {}, [1], [[1, 2]], [[HOST, GAME, "5", "choked", ""]],
            [["n.example", GAME, True, "choked", ""]], [["n.example", GAME, 2, "routed", ""]]):
    panel.record_found(store, bad, CATALOGUE)
check("a report that is none", row("n.example") is None)

for i in range(panel.FOUND_TOLD_PER_DAY + 5):
    tell("h%d.akamaized.net" % i, GAME, 2, "refused", "HTTP 403")
check("no more told in a day than a person reads", len(told) == panel.FOUND_TOLD_PER_DAY, len(told))
real_max, panel.FOUND_MAX = panel.FOUND_MAX, store.one("SELECT COUNT(*) n FROM found_names")["n"]
tell("one-more.akamaized.net", GAME, 2, "choked", "timeout")
check("full: the least telling makes room", row("one-more.akamaized.net")
      and row(STRANGER) is None and row(HOST))
panel.FOUND_MAX = real_max

print("the operator's word")
text = cmd()
check("listed, failing first", HOST in text and "looking is on" in text and "may be filtered" in text, text)
check("nothing is routed until then", HOST not in store.custom_domains()
      and not any(HOST in store.routed_for(t, CATALOGUE) for t in (tid, default)))
text = cmd("add", HOST)
check("add: that one name, in the templates that have the operator's domains",
      store.custom_domains() == ["mine.example", HOST] and HOST in store.custom_for(tid)
      and HOST not in store.custom_for(other) and "game" in text and "other" not in text.split(
          "routed in:")[1].splitlines()[0], text)
tell(HOST, GAME, 9, "choked", "x")
check("  and it is not found again", row(HOST)["state"] == "added" and row(HOST)["accounts"] == 5)
check("  nor added twice", "nothing done" in cmd("add", HOST))
check("a whole CDN is not added", "nothing done" in cmd("add", "akamaized.net")
      and "akamaized.net" not in store.custom_domains())
cmd("never", "h1.akamaized.net")
tell("h1.akamaized.net", GAME, 9, "choked", "x")
check("never: not shown again", row("h1.akamaized.net")["state"] == "never")
cmd("try", STRANGER)
check("try: the relays are asked", panel.find_wanted(store)["try"] == [STRANGER])
tell(STRANGER, "", 0, "refused", "HTTP 403, exit: HTTP 200")
check("  and the answer is kept", row(STRANGER)["state"] == "new"
      and row(STRANGER)["verdict"] == "refused" and panel.find_wanted(store)["try"] == [])
check("nonsense", cmd("add", "no name").startswith("not a host") and cmd("what").startswith("usage"))

print("keeping")
path = store.backup()
copy = sqlite3.connect(path)
states = {s for s, in copy.execute("SELECT state FROM found_names")}
copy.close()
os.remove(path)
check("the backup has the decisions, not the wondering", states == {"added", "never"}, states)
check("  the admin panel's too", "DELETE FROM found_names WHERE state = 'new'"
      in read("templates/smartdns-admin"))
store.run("UPDATE found_names SET last_at = '2026-01-01T00:00:00+00:00'")
panel.prune_found(store)
check("two weeks unasked: gone, the decisions stay",
      {r["state"] for r in store.q("SELECT state FROM found_names")} == {"added", "never"})
src = read("templates/smartdns-panel")
check("both ends of the sync carry it", '"find": find_wanted(self.store)' in src
      and 'body.get("found")' in src and 'payload["found"] = found'
      in read("templates/smartdns-sync"))

shutil.rmtree(tmp, ignore_errors=True)
print()
print("FAILED: %d" % len(fails) if fails else "all ok")
sys.exit(1 if fails else 0)
