#!/usr/bin/env python3
"""Three fixes taken early from upstream 4bd6c75, each held to its behaviour.

1. A sync answer without a list of addresses leaves the allowlist alone.
2. `smartdns-acl enforce on` empties and refills the gate in one nft file, so
   rules nft refuses leave the relay exactly as closed as it was.
3. register_ip is one transaction: two customers cannot take one address at
   once, and a config's own address is never registered as a typed one.

The rest of that commit waits for the full upgrade. Section 2 runs the real
script against a stand-in nft that applies a file whole or not at all.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import threading

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:500]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def load(path, mod):
    spec = importlib.util.spec_from_loader(
        mod, importlib.machinery.SourceFileLoader(mod, os.path.join(ROOT, path)))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


panel = load("templates/smartdns-panel", "panel")
sync = load("templates/smartdns-sync", "sync")
panel.log = sync.log = lambda *a, **k: None
tmp = tempfile.mkdtemp()

print("1. a sync answer with no list of addresses")


class R:
    def __init__(self, out="", rc=0):
        self.stdout, self.returncode, self.stderr = out, rc, ""


calls = []
speeds = []
for name in ("save_template_names", "save_user_names", "close_relay_when_ready", "dns_seen",
             "apply_upstream", "apply_custom_domains", "maybe_check_forwards",
             "write_doh_state", "apply_gate_dns", "follow_public"):
    if hasattr(sync, name):
        setattr(sync, name, lambda *a, **k: False)
sync.apply_speeds = lambda rows: speeds.append(rows)
sync.apply_profiles = lambda *a, **k: {}
sync.current_state = lambda: [{"ip": "203.0.113.5", "up": 0, "down": 0, "total": 0},
                              {"ip": "203.0.113.6", "up": 0, "down": 0, "total": 0}]
sync.acl = lambda *a: calls.append(a) or R()
sync.HEALTH = type("H", (), {"sample": staticmethod(lambda: {})})()
sync.CFG = dict(getattr(sync, "CFG", None) or {}, SELF_IP="198.51.100.1")


def cycle(answer):
    calls.clear()
    speeds.clear()
    sync.post = lambda path, payload: dict(answer)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            sync.sync_once()
    except Exception as e:
        return "%s: %s" % (type(e).__name__, e)
    return ""


for bad in ({}, {"allowed": None}, {"allowed": {}}, {"allowed": "x"}):
    raised = cycle(bad)
    check("%r: nobody is taken off the relay" % (bad,),
          not [c for c in calls if c[0] == "del"], calls)
    check("%r: the cycle fails, for that reason" % (bad,),
          "no list of allowed addresses" in raised, raised)


def moves():
    return sorted(c for c in calls if c[0] in ("add", "del"))


cycle({"allowed": [{"ip": "203.0.113.5", "name": "u1"}]})
check("a real list still takes off whoever is not on it",
      moves() == [("del", "203.0.113.6")], calls)
cycle({"allowed": []})
check("an empty list still means nobody",
      moves() == [("del", "203.0.113.5"), ("del", "203.0.113.6")], calls)
raised = cycle({"allowed": [{"ip": "203.0.113.5", "name": None}, None, {"name": "u9"},
                            {"ip": "203.0.113.6", "name": "u2"}]})
check("a broken row is passed over, the good ones stay",
      moves() == [] and not raised, (calls, raised))
check("and speeds are set from the same good rows",
      [[a["ip"] for a in s] for s in speeds] == [["203.0.113.5", "203.0.113.6"]], speeds)

print("2. enforce on is all or nothing")
NFT = r'''#!/usr/bin/env python3
# nft, as far as smartdns-acl needs it: the gate chain is a file of lines, and
# `-f` applies a whole file or none of it.
import json, os, sys
a = sys.argv[1:]
gate = os.environ["GATE"]
def lines():
    return open(gate).read().splitlines()
def write(l):
    open(gate, "w").write("".join(x + "\n" for x in l))
if a[:1] == ["-j"]:
    print(json.dumps({"nftables": [{"set": {"name": "allowed", "elem": ["203.0.113.5"]}}]}))
elif a[:2] == ["flush", "chain"]:
    write([])
elif a[:1] == ["-f"]:
    if os.environ.get("REFUSE"):
        sys.stderr.write("Error: refused\n"); sys.exit(1)
    now = lines()
    for l in open(a[1]).read().splitlines():
        if l.startswith("flush chain inet smartdns gate"): now = []
        elif l.startswith("add rule inet smartdns gate"): now.append(l)
    write(now)
elif a[:2] == ["list", "chain"]:
    print("\n".join(lines()))
'''
bind = os.path.join(tmp, "bin")
os.makedirs(bind)
with open(os.path.join(bind, "nft"), "w") as fh:
    fh.write(NFT)
with open(os.path.join(bind, "id"), "w") as fh:
    fh.write("#!/bin/sh\necho 0\n")
for f in ("nft", "id"):
    os.chmod(os.path.join(bind, f), 0o755)
gate = os.path.join(tmp, "gate")
rules = os.path.join(tmp, "nftables.d", "30-enforce.conf")
with open(os.path.join(ROOT, "templates/smartdns-acl"), encoding="utf-8") as fh:
    text = fh.read()
text = text.replace("/etc/nftables.d", os.path.join(tmp, "nftables.d")) \
           .replace("ENFORCE=%s/30-smartdns-enforce.conf" % os.path.join(tmp, "nftables.d"),
                    "ENFORCE=" + rules) \
           .replace("/etc/smart-dns/", tmp + "/")
script = os.path.join(tmp, "smartdns-acl")
with open(script, "w", encoding="utf-8") as fh:
    fh.write(text)


def enforce(refuse=False):
    env = dict(os.environ, PATH=bind + ":" + os.environ["PATH"], GATE=gate)
    if refuse:
        env["REFUSE"] = "1"
    return subprocess.run(["bash", script, "enforce", "on", "--yes"], env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True)


def gate_now():
    with open(gate) as fh:
        return fh.read().splitlines()


open(gate, "w").close()
r = enforce()
closed = gate_now()
check("switched on, the gate is closed", r.returncode == 0 and any("drop" in l for l in closed),
      (r.stdout, r.stderr, closed))
check("the templates' resolvers are still behind it",
      any("5300-5999 drop" in l for l in closed), closed)
with open(rules) as fh:
    kept = fh.read()
check("the file kept for the next boot only adds rules", "flush" not in kept, kept)
r = enforce()
check("switched on twice, no rule is there twice", gate_now() == closed, gate_now())
r = enforce(refuse=True)
check("rules nft refuses: it says so", r.returncode != 0 and "nothing changed" in r.stderr, r.stderr)
check("and the relay is as closed as it was", gate_now() == closed, gate_now())
check("and the file for the next boot is the old one",
      os.path.exists(rules) and open(rules).read() == kept)
check("and nothing half-made is left beside it",
      os.listdir(os.path.dirname(rules)) == [os.path.basename(rules)],
      os.listdir(os.path.dirname(rules)))

print("2b. a long answer from nft is read to its end")
# Under pipefail, `nft ... | grep -q` fails when grep leaves at the first match
# and nft is still writing: a closed relay was reported open, and a registered
# address not registered - so `del` refused and left the customer let in.
with open(os.path.join(bind, "nft")) as fh:
    stub = fh.read()
stub = stub.replace('print("\\n".join(lines()))',
                    '[print(l, flush=True) for l in lines() + ["x"] * 20000]')
stub = stub.replace('"elem": ["203.0.113.5"]',
                    '"elem": ["10.%d.%d.%d" % (i >> 16, i >> 8 & 255, i & 255) for i in range(40000)]')
with open(os.path.join(bind, "nft"), "w") as fh:
    fh.write(stub)
check("the stand-in is long now", "20000]" in stub and "40000" in stub)


def run_acl(*args):
    return subprocess.run(["bash", script] + list(args), capture_output=True, text=True,
                          env=dict(os.environ, PATH=bind + ":" + os.environ["PATH"], GATE=gate),
                          stdin=subprocess.DEVNULL)


said = {run_acl("enforce", "status").stdout.split(" ")[0] for _ in range(5)}
check("a closed relay is reported closed, every time", said == {"enforcing"}, said)
said = {run_acl("usage", "10.0.0.0").returncode for _ in range(5)}
check("a registered address is found, every time", said == {0}, said)

print("3. register_ip")
db = os.path.join(tmp, "panel.db")
store, other = panel.Store(db), panel.Store(db)     # two connections, as two processes have
for name in ("alice", "bob"):
    store.create_web_user(name, name, "password-123")
alice, bob = (store.user_by_username(n)["id"] for n in ("alice", "bob"))
wrong = []
for n in range(1, 41):
    ip, barrier, results = "203.0.113.%d" % n, threading.Barrier(2), []

    def claim(st, uid):
        barrier.wait()
        try:
            results.append((uid, panel.register_ip(st, uid, ip)))
        except Exception as e:
            results.append((uid, {"ok": False, "error": repr(e)}))

    ts = [threading.Thread(target=claim, args=a) for a in ((store, alice), (other, bob))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    won = [u for u, res in results if res.get("ok")]
    has = [r["user_id"] for r in store.q("SELECT user_id FROM ips WHERE ip = ?", (ip,))]
    said = [res.get("error") for _, res in results if not res.get("ok")]
    if len(won) != 1 or has != won or said != ["ip_taken"]:
        wrong.append((ip, results, has))
check("two customers at once, forty times: one gets it, one is told", not wrong, wrong[:2])

store.run("DELETE FROM ips")
store.run("INSERT INTO ips (user_id, ip, added_at, wg) VALUES (?, '10.66.0.20', 'x', 1)", (alice,))
res = panel.register_ip(store, alice, "10.66.0.20")
row = store.one("SELECT wg FROM ips WHERE ip = '10.66.0.20'")
check("a config's own address is refused",
      not res.get("ok") and res.get("error") == "ip_config", res)
check("and stays a config's address", row is not None and row["wg"] == 1)


def typed(uid):
    return [r["ip"] for r in store.user_ips(uid)]


one = panel.register_ip(store, alice, "203.0.113.100")
again = panel.register_ip(store, alice, "203.0.113.100")
check("one's own address again is fine, and is one row",
      one.get("ok") and again.get("ok") and typed(alice) == ["203.0.113.100"], typed(alice))
panel.register_ip(store, alice, "203.0.113.101")
check("a new address still replaces the old one", typed(alice) == ["203.0.113.101"], typed(alice))
res = panel.register_ip(store, bob, "203.0.113.101")
check("somebody else's address is still refused", res.get("error") == "ip_taken", res)
check("an account that is not there is an answer, not a crash",
      panel.register_ip(store, 99999, "203.0.113.120").get("error") == "not_found")
store.set_setting("ip_changes_per_day", "2")
panel_limit = panel.ip_change_limit(store)
if panel_limit == 2:
    store.run("DELETE FROM ip_log")
    out = [panel.register_ip(store, bob, "203.0.113.%d" % n, limited=True).get("error")
           for n in (130, 131, 132)]
    check("the limit of changes a day still holds", out == [None, None, "ip_changes"], out)
    check("and a refused one changes nothing", typed(bob) == ["203.0.113.131"], typed(bob))
    check("the admin is not held to it", panel.register_ip(store, bob, "203.0.113.133").get("ok"))
else:
    check("the limit setting is read (its name in this test is right)", False, panel_limit)
check("no transaction is left open", not store.db.in_transaction and not other.db.in_transaction)

print()
if fails:
    print("%d FAILED: %s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("all passed")
