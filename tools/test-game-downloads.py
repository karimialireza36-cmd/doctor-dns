#!/usr/bin/env python3
"""A template without «downloads» sends no game's download through the relay,
whichever game it is, and the operator can see what a heavy day was made of.

Seen on a live system (December 2026): after the consoles' downloads were
learned by themselves (test-console-downloads.py), a customer on the same kind
of plan spent 4.7 GB of it on Epic in a week. The rule that carried it was a
name the catalogue itself routes with the store, and nothing learned it: only
the consoles' names were looked at. Nor did anything say which host it was.

What has to hold:
- any host of the games section that carries a download's worth on 443 for one
  customer of such a template is tried from Iran, then goes direct there;
- a template that does route downloads routes the same names it always did,
  also in the services that have no download group;
- a sign-in, store, licence or session host never goes, nor a whole domain;
- the names behind a customer's day are kept only past the day's limit, only
  for such a template, only that day.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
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


panel, sync = load("panel"), load("sync")
with open(os.path.join(ROOT, "domains", "services.json"), encoding="utf-8") as fh:
    SERVICES = json.load(fh)["services"]
CATALOGUE = SERVICES + [panel.CUSTOM_SERVICE]
ME = "198.51.100.1"
tmp = tempfile.mkdtemp()
store = panel.Store(os.path.join(tmp, "panel.db"))
default = store.ensure_default_template(CATALOGUE)["id"]


def template(name, sections, skip=()):
    tid = store.run("INSERT INTO templates (name, is_default, created_at) VALUES (?, 0, ?)",
                    (name, panel.now())).lastrowid
    for svc in SERVICES:
        for g in svc["groups"]:
            if g.get("section", svc.get("section")) in sections and not g.get("opt_in") \
                    and svc["key"] not in skip:
                store.run("INSERT INTO template_services VALUES (?, ?, ?)",
                          (tid, svc["key"], g["key"]))
    return tid


game = template("بازی", ("games",))
full = template("کامل بازی و دانلود", ("games", "downloads"))
part = template("دانلود بی شوتر", ("games", "downloads"), skip=("shooters",))
IPS = {}


def customer(n, tid):
    uid = store.run("INSERT INTO users (phone, first_name, created_at, status, quota_bytes,"
                    " quota_mode, template_id) VALUES (?, 't', ?, 'active', 0, 'oneoff', ?)",
                    ("09%d" % n, panel.now(), tid)).lastrowid
    IPS[uid] = "203.0.113.%d" % n
    store.run("INSERT INTO ips (user_id, ip, added_at) VALUES (?, ?, ?)",
              (uid, IPS[uid], panel.now()))
    return uid


def used(uid, names):
    panel.record_services(store, {IPS[uid]: names}, CATALOGUE)


def rules(tid):
    return (["address=/%s/%s" % (d, ME) for d in store.routed_for(tid, CATALOGUE)]
            + ["server=/%s/#" % d for d in store.bypass_for(tid, CATALOGUE)])


def longest(tid, name):
    """dnsmasq's choice: the longest name that covers it, address= at a tie."""
    best = (-1, 0, "direct")
    for line in rules(tid):
        m = sync.RULE_LINE.match(line)
        d = m.group(2)
        if name == d or name.endswith("." + d):
            kind = m.group(1) == "address"
            best = max(best, (len(d), int(kind), "relay" if kind else "direct"))
    return best[2]


def state(name):
    r = store.one("SELECT state FROM console_hosts WHERE name = ?", (name,))
    return r["state"] if r else None


def fresh():
    store.run("DELETE FROM console_hosts")
    store.run("DELETE FROM heavy_names")        # a cleared count goes on from these
    panel.TLS_SEEN.clear()


BIG = panel.LEARN_BYTES + 1
GB = 1024 ** 3
gamer, gamer2, whole, plain, nobody = (customer(5, game), customer(6, game), customer(7, full),
                                       customer(8, default), customer(9, None))
EPIC = "epicgames-download1.akamaized.net"      # named in epic/main, no parent there
RIOT = "l3cdn.riotgames.com"                    # under riot/main
WARFRAME = "content.warframe.com"               # a service with no download group
before = {n: {t: longest(t, n) for t in (game, full, part, default)}
          for n in (EPIC, RIOT, WARFRAME)}

print("a game's download host, learned")
for n in (EPIC, RIOT, WARFRAME):
    fresh()
    check("%s: on the relay before" % n, before[n][game] == "relay", before[n])
    used(gamer, {n: BIG // 2})
    used(gamer2, {n: BIG // 2 + 5})
    check("  two customers half each is no download", state(n) is None)
    used(gamer, {n: BIG // 2 + 5})
    check("  one customer's download: to be tried first", state(n) == "check", state(n))
    check("  still on the relay until then", longest(game, n) == "relay")
    check("  the relays are asked", panel.direct_checks(store) == [n])
    panel.note_direct(store, {n: False})
    check("  closed from Iran: stays on the relay", state(n) == "blocked"
          and longest(game, n) == "relay")
    store.run("UPDATE console_hosts SET at = '2020-01-01T00:00:00+00:00'")
    panel.note_direct(store, {n: True})
    check("  open: direct without downloads", state(n) == "on" and longest(game, n) == "direct")
    check("  and a name under it with it", longest(game, "x." + n) == "direct")
    for t, label in ((full, "with downloads"), (part, "with downloads, another's games off"),
                     (default, "everything")):
        check("  as before for a template of %s" % label, longest(t, n) == before[n][t],
              (longest(t, n), before[n][t]))
    panel.console_hosts_cmd(store, ["never", n], CATALOGUE)
    check("  «never» puts it back", state(n) == "never" and longest(game, n) == "relay")
    used(gamer, {n: BIG})
    check("  for good", state(n) == "never" and longest(game, n) == "relay")
    panel.console_hosts_cmd(store, ["on", n], CATALOGUE)
    check("  «on» makes it direct again", longest(game, n) == "direct")

print("a template that does not route the game at all is not given a rule for its download")
fresh()
SHOOTER = "cdn.arcraiders.com"
panel.console_hosts_cmd(store, ["on", SHOOTER], CATALOGUE)
check("not routed where the game is off", longest(part, SHOOTER) == "direct")
check("  routed where it is on", longest(full, SHOOTER) == "relay")
check("  direct without downloads", longest(game, SHOOTER) == "direct")
check("the catalogue is not written into", json.dumps(SERVICES).count("learned:") == 0
      and any(EPIC in g["domains"] for s in SERVICES if s["key"] == "epic"
              for g in s["groups"] if g["key"] == "main"))

print("only customers whose template has no downloads are looked at")
fresh()
for uid, label in ((whole, "downloads ticked"), (plain, "the default"), (nobody, "no template")):
    used(uid, {EPIC: BIG, "dlnew.xboxlive.com": BIG})
    check(label, state(EPIC) is None and state("dlnew.xboxlive.com") is None)

print("what must never be learned")
fresh()
store.run("INSERT INTO custom_domains (domain, added_at) VALUES ('mine.epicgames.com', ?)",
          (panel.now(),))
NEVER = ["ea.com", "ea.com.cn", "epicgames.com", "playstation.net", "xboxlive.com", "riotcdn.net",
         "vulcan.dl.playstation.net", "akamaized.net", "edgesuite.net", "x.edgesuite.net",
         "eaaccounts.akamaized.net", "accounts.epicgames.com", "gateway.ea.com",
         "account-public-service-prod03.ol.epicgames.com", "datarouter.ol.epicgames.com",
         "launcher-public-service-prod06.ol.epicgames.com", "store.epicgames.com",
         "www.epicgames.com", "auth.riotgames.com", "eu.battle.net.evil.com", "api2.warframe.com",
         "client-lobby.escapefromtarkov.com", "us-east-1-k1-realtime-3.wbgames.com",
         "k1-api.wbagora.com", "objectstore-publishers-cod.prod.demonware.net",
         "rex-gvs.prod.demonware.net", "app.launchdarkly.com", "riotgames.zendesk.com",
         "a.mine.epicgames.com", "download9.easyanticheat.net", "rr1.googlevideo.com",
         "download.epicgames.com", "cod-assets.cdn.callofduty.com", "example.com", ":80", ":1119",
         "a_b;c.epicgames.com", "", "-"]
for n in NEVER:
    used(gamer, {n: BIG * 3})
    check(repr(n), state(n) is None and not store.q("SELECT 1 FROM console_hosts"), state(n))
for n in ("ea.com", "epicgames.com", "akamaized.net", "example.com", "a_b;c.epicgames.com"):
    panel.console_hosts_cmd(store, ["on", n], CATALOGUE)
    check("nor by hand: %s" % n, state(n) is None)
used(gamer, {"dl%d.epicgames.com" % i: BIG for i in range(20)})
check("no more than %d in a day" % panel.LEARN_PER_DAY, store.one(
    "SELECT COUNT(*) AS n FROM console_hosts")["n"] == panel.LEARN_PER_DAY)

fresh()
CLOSED = ["dl%d.epicgames.com" % i for i in range(panel.LEARN_PER_DAY)]
for n in CLOSED:
    store.run("INSERT INTO console_hosts VALUES (?, 'epic', '2020-01-01T00:00:00+00:00', 'blocked')",
              (n,))
panel.note_direct(store, {n: False for n in CLOSED})
used(gamer, {RIOT: BIG})
check("closed ones, asked again every day, take no new one's place", state(RIOT) == "check"
      and all(state(n) == "blocked" for n in CLOSED), state(RIOT))

print("download hosts the community's lists name are not taken for something else")
fresh()
for n in ("cdn1.epicgames.com", "cdn3.unrealengine.com", "lvlt.cdn.ea.com", "cdn-patch.swtor.com",
          "l3cdn.riotgames.com", "nydus.battle.net", "cdn1.unrealengine.com",
          "wgus-wotasia.wargaming.net", "patch.poecdn.com"):
    if panel.service_of(n, panel.service_index(CATALOGUE)) == "_other":
        continue                    # not routed at all: direct already
    fresh()
    used(gamer, {n: BIG})
    check(n, state(n) == "check", state(n))

print("the games' switch, apart from the consoles'")
fresh()
for n in (EPIC, WARFRAME, "xvcf8.xboxlive.com"):
    panel.console_hosts_cmd(store, ["on", n], CATALOGUE)
panel.console_hosts_cmd(store, ["games", "off"], CATALOGUE)
check("off: the games' are routed again", longest(game, EPIC) == longest(game, WARFRAME) == "relay")
check("  the consoles' stay direct", longest(game, "xvcf8.xboxlive.com") == "direct")
used(gamer, {RIOT: BIG, "dlnew.xboxlive.com": BIG})
check("  no game is learned, a console's is", state(RIOT) is None
      and state("dlnew.xboxlive.com") == "check")
panel.console_hosts_cmd(store, ["games", "on"], CATALOGUE)
check("on again", longest(game, EPIC) == "direct")


def heavy(uid):
    return [(r["name"], r["bytes"], r["state"]) for r in store.q(
        "SELECT name, bytes, state FROM heavy_names WHERE user_id = ? ORDER BY bytes DESC", (uid,))]


print("what a heavy day was made of")
fresh()
store.run("DELETE FROM usage_service")
check("the limit is the guardian's", panel.HEAVY_BYTES == 3 * GB)
used(gamer, {EPIC: 2 * GB, "small.epicgames.com": 5, "accounts.epicgames.com": GB // 2})
check("under the day's limit nothing is kept", heavy(gamer) == [], heavy(gamer))
used(gamer, {":80": GB, "rr1.googlevideo.com": 7})
got = heavy(gamer)
check("past it, the three biggest", got == [
    (EPIC, 2 * GB, "check"), (":80", GB, "port"), ("accounts.epicgames.com", GB // 2, "keep")], got)
panel.note_direct(store, {EPIC: True})
used(gamer, {EPIC: 1})
check("  with where each one stands now", heavy(gamer)[0] == (EPIC, 2 * GB + 1, "on"), heavy(gamer))
panel.TLS_SEEN.clear()                          # as after a restart of the panel
used(gamer, {"accounts.epicgames.com": 1})
check("a restart neither loses nor doubles them", heavy(gamer) == [
    (EPIC, 2 * GB + 1, "on"), (":80", GB, "port"),
    ("accounts.epicgames.com", GB // 2 + 1, "keep")], heavy(gamer))
for uid in (whole, plain, nobody):
    used(uid, {EPIC: 9 * GB})
check("nothing of anyone else", heavy(whole) == heavy(plain) == heavy(nobody) == [])
used(gamer2, {"we'ird<b>name": 4 * GB, "download.epicgames.com": 5 * GB, "tiny.ea.com": 9})
check("a name that is no name is not kept as one", heavy(gamer2) == [
    ("download.epicgames.com", 5 * GB, "download"), ("-", 4 * GB, "other"),
    ("tiny.ea.com", 9, "small")], heavy(gamer2))
day = panel.usage_buckets()["1d"]
for n, want in (("rex-gvs.prod.demonware.net", "keep"), ("download9.easyanticheat.net", "keep"),
                ("ea.com", "keep"), ("rr1.googlevideo.com", "other"), ("example.com", "other"),
                ("dl77.epicgames.com", "wait"), (":80", "port")):
    got = panel.name_state(store, n, BIG, CATALOGUE)
    check("%s stands as %s" % (n, want), got == want, got)
order = store.q("SELECT 1 FROM heavy_names h JOIN usage_service s ON s.user_id = h.user_id"
                " AND s.day = h.day LIMIT 1")
check("kept by the same day as the usage", bool(order))
src = open(os.path.join(ROOT, "templates", "smartdns-panel"), encoding="utf-8").read()
body = src[src.index("def record_services("):]
body = body[:body.index("\ndef ")]
check("written before the usage that raises the alert",
      0 < body.index("keep_heavy(") < body.index("INSERT INTO usage_service"))
path = store.backup()
check("not in the panel's backup", sqlite3.connect(path).execute(
    "SELECT COUNT(*) FROM heavy_names").fetchone()[0] == 0 and heavy(gamer))
os.unlink(path)
admin_src = open(os.path.join(ROOT, "templates", "smartdns-admin"), encoding="utf-8").read()
cut = admin_src[admin_src.index('VACUUM INTO ?'):]
check("nor in the admin panel's", 'DELETE FROM heavy_names' in cut[:900])
store.run("UPDATE heavy_names SET day = '2020-01-01'")
panel.prune_usage(store)
check("gone once the day is over", heavy(gamer) == [] and heavy(gamer2) == [])

print("the names in memory stay bounded, and the big ones stay")
fresh()
used(gamer, {EPIC: BIG - 100})
cap = panel.TLS_SEEN_MAX
for i in range(0, cap + 4000, 2000):
    used(gamer2, {"n%d.example.com" % j: 1 for j in range(i, i + 2000)})
check("bounded", len(panel.TLS_SEEN) <= cap, len(panel.TLS_SEEN))
used(gamer, {EPIC: 200})
check("  and a download's count survived", state(EPIC) == "check", state(EPIC))

print("two relays reporting at once")
fresh()
errs = []


def many(uid, k):
    try:
        for i in range(30):
            used(uid, {"n%d-%d.example.com" % (k, j): 1 for j in range(i * 50, i * 50 + 50)})
            used(uid, {EPIC: BIG // 40})
    except Exception as e:
        errs.append(repr(e))


ts = [threading.Thread(target=many, args=(gamer, k)) for k in range(2)]
[t.start() for t in ts]
[t.join() for t in ts]
day = panel.usage_buckets()["1d"]
check("neither fails, nothing is lost", not errs
      and panel.TLS_SEEN[(day, gamer, EPIC)] == 60 * (BIG // 40),
      (errs, panel.TLS_SEEN.get((day, gamer, EPIC)), 60 * (BIG // 40)))

print("dnsmasq")
if not shutil.which("dnsmasq"):
    print("  skip  dnsmasq is not installed")
else:
    fresh()
    for n in (EPIC, RIOT, WARFRAME):
        panel.console_hosts_cmd(store, ["on", n], CATALOGUE)
    up = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    up.bind(("127.0.0.1", 0))

    def real():
        while True:
            try:
                q, who = up.recvfrom(4096)
            except OSError:
                return
            up.sendto(q[:2] + b"\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00"
                      + q[12:q.index(b"\0", 12) + 5]
                      + b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04\x09\x09\x09\x09", who)
    threading.Thread(target=real, daemon=True).start()

    def ask(tid, names):
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        conf = os.path.join(tmp, "t%d.conf" % tid)
        with open(conf, "w") as fh:
            fh.write("\n".join(["port=%d" % port, "listen-address=127.0.0.1", "bind-interfaces",
                                "no-resolv", "no-hosts",
                                "server=127.0.0.1#%d" % up.getsockname()[1]] + rules(tid)) + "\n")
        p = subprocess.Popen(["dnsmasq", "-k", "-C", conf, "--user=root", "--pid-file="],
                             stderr=subprocess.PIPE)
        out = {}
        try:
            time.sleep(0.7)
            for name in names:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(3)
                s.sendto(struct.pack("!HHHHHH", 7, 256, 1, 0, 0, 0) + b"".join(
                    bytes([len(x)]) + x.encode() for x in name.split(".")) + b"\0\0\1\0\1",
                    ("127.0.0.1", port))
                out[name] = socket.inet_ntoa(s.recvfrom(4096)[0][-4:])
        except OSError as e:
            out["error"] = repr(e)
        finally:
            p.kill()
            p.wait()
        return out
    L = [EPIC, RIOT, WARFRAME]
    stay = ["accounts.epicgames.com", "auth.riotgames.com", "api.warframe.com"]
    got = ask(game, L + stay)
    check("without downloads: the learned ones real, the rest the relay's",
          got == dict({n: "9.9.9.9" for n in L}, **{n: ME for n in stay}), got)
    got = ask(full, L + stay)
    check("with downloads: all the relay's", got == {n: ME for n in L + stay}, got)
    up.close()

shutil.rmtree(tmp, ignore_errors=True)
print()
print("FAILED: %d" % len(fails) if fails else "all ok")
sys.exit(1 if fails else 0)
