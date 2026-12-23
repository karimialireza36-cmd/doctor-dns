#!/usr/bin/env python3
"""A template without «downloads» sends no console download through the relay -
today's hosts, and the ones Sony and Microsoft add tomorrow.

Seen on a live system (December 2026): the catalogue named Sony's download
hosts one at a time, gs2.ww.prod.dl.playstation.net was not among them, and
the longest rule that covered it was playstation.net - routed. 22.8 GB of a
customer's 40 GB plan went on "console downloads" in a week, on a plan sold as
"downloads do not use your volume".

What has to hold:
- everything under dl.playstation.net is a download, whatever Sony calls it;
- Microsoft's hosts share no suffix, so the exit counts what it carries on
  port 80 by name, and a name that carries a download's worth becomes one of
  that console's download hosts by itself;
- a template that does route downloads routes the same names it always did.

Answers are taken from a real dnsmasq, and lines from a real nginx, when they
are installed.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import socket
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


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def load(name):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(
        name, os.path.join(ROOT, "templates", "smartdns-" + name)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


panel, sync = load("panel"), load("sync")
SERVICES = json.loads(read("domains/services.json"))["services"]
CATALOGUE = SERVICES + [panel.CUSTOM_SERVICE]
ME = "198.51.100.1"
tmp = tempfile.mkdtemp()
store = panel.Store(os.path.join(tmp, "panel.db"))
default = store.ensure_default_template(CATALOGUE)["id"]


def template(name, sections):
    tid = store.run("INSERT INTO templates (name, is_default, created_at) VALUES (?, 0, ?)",
                    (name, panel.now())).lastrowid
    for svc in SERVICES:
        for g in svc["groups"]:
            if g.get("section", svc.get("section")) in sections and not g.get("opt_in"):
                store.run("INSERT INTO template_services VALUES (?, ?, ?)",
                          (tid, svc["key"], g["key"]))
    return tid


game = template("بازی", ("games",))
full = template("کامل بازی و دانلود", ("games", "downloads"))


def rules(tid):
    """The rules the relay writes for a template, in apply_profiles' form."""
    return (["address=/%s/%s" % (d, ME) for d in store.routed_for(tid, CATALOGUE)]
            + ["server=/%s/#" % d for d in store.bypass_for(tid, CATALOGUE)])


def longest(lines, name):
    """dnsmasq's choice: the longest name that covers it, address= at a tie."""
    best = (-1, 0, "direct")
    for line in lines:
        m = sync.RULE_LINE.match(line)
        d = m.group(2)
        if name == d or name.endswith("." + d):
            kind = m.group(1) == "address"
            best = max(best, (len(d), int(kind), "relay" if kind else "direct"))
    return best[2]


SONY = ["gs2.ww.prod.dl.playstation.net", "gst.prod.dl.playstation.net",
        "sgst.prod.dl.playstation.net", "psnobj.prod.dl.playstation.net",
        "theia.dl.playstation.net", "zeus.dl.playstation.net", "psn.dl.playstation.net",
        "uef.np.dl.playstation.net", "tmdb.np.dl.playstation.net",
        "gs-sec.ww.np.dl.playstation.net", "gs2-tomorrow.xx.new.dl.playstation.net"]
XBOX = ["assets1.xboxlive.com", "assets2.xboxlive.com", "d1.xboxlive.com", "d2.xboxlive.com",
        "dlassets.xboxlive.com", "dlassets-ssl.xboxlive.com", "xvcf1.xboxlive.com",
        "xvcf2.xboxlive.com", "xvcf3.xboxlive.com", "xvcb2.xboxlive.com",
        "tlu.dl.delivery.mp.microsoft.com", "2.tlu.dl.delivery.mp.microsoft.com",
        "download.xbox.com"]
ONLINE = ["store.playstation.com", "auth.api.sonyentertainmentnetwork.com",
          "asm.np.community.playstation.net", "vulcan.dl.playstation.net",
          "user.auth.xboxlive.com", "xsts.auth.xboxlive.com", "licensing.xboxlive.com",
          "displaycatalog.mp.microsoft.com", "www.xbox.com"]

print("the hosts known today")
g, f = rules(game), rules(full)
for n in SONY + XBOX:
    check("game plan: %s is direct" % n, longest(g, n) == "direct")
for n in ONLINE:
    check("game plan: %s stays on the relay" % n, longest(g, n) == "relay")
for n in ["gs2.ww.prod.dl.playstation.net", "gst.prod.dl.playstation.net",
          "vulcan.dl.playstation.net"] + XBOX:
    check("full plan: %s stays on the relay" % n, longest(f, n) == "relay")
for n in ("gs-sec.ww.np.dl.playstation.net", "envelope2.np.dl.playstation.net",
          "fus01.ps5.update.playstation.net"):
    check("full plan: %s stays direct, as before" % n, longest(f, n) == "direct")

print("a host nobody has listed")
NEW = "xvcf9.xboxlive.com"
check("before it carries anything: on the relay", longest(g, NEW) == "relay")
panel.record_console(store, {NEW: panel.LEARN_BYTES - 1}, CATALOGUE)
check("under the threshold: still on the relay", longest(rules(game), NEW) == "relay")
panel.record_console(store, {NEW: 2}, CATALOGUE)
check("past it: direct in the game plan", longest(rules(game), NEW) == "direct")
check("  still on the relay in the full plan", longest(rules(full), NEW) == "relay")
check("  the default template is not touched",
      NEW not in store.bypass_for(default, CATALOGUE))
check("  nothing else of the console's moved",
      all(longest(rules(game), n) == "relay" for n in ONLINE))
check("  and it is kept, with its brand", [(r["name"], r["service"]) for r in store.q(
    "SELECT name, service FROM console_hosts WHERE state = 'on'")] == [(NEW, "xbox")])
check("  the catalogue itself is not written into",
      NEW not in json.dumps(CATALOGUE))
_ = store.run("UPDATE console_bytes SET day = '2020-01-01'")
check("  it stays after the day is over", longest(rules(game), NEW) == "direct")

print("Call of Duty's textures: direct without downloads, counted, never learned")
COD = "cod-assets.cdn.callofduty.com"
check("direct in the game plan", longest(rules(game), COD) == "direct")
check("  on the relay in the full plan", longest(rules(full), COD) == "relay")
check("  and callofduty.com itself stays on the relay",
      longest(rules(game), "callofduty.com") == "relay")
panel.record_console(store, {COD: panel.LEARN_BYTES * 3}, CATALOGUE)
check("what the exits carried of it is counted", store.one(
    "SELECT SUM(bytes) AS n FROM console_bytes WHERE name = ?", (COD,))["n"]
    == panel.LEARN_BYTES * 3)
check("  but it is no learned host", store.one(
    "SELECT 1 FROM console_hosts WHERE name = ?", (COD,)) is None)

print("what must never be learned")
BIG = panel.LEARN_BYTES * 3
bad = {"cod-assets.cdn.callofduty.com": BIG,      # named in the catalogue, never learned
       "vulcan.dl.playstation.net": BIG,          # routed by name in the catalogue
       "gs3.ww.prod.dl.playstation.net": BIG,     # a download already
       "playstation.net": BIG, "xboxlive.com": BIG, "xsts.auth.xboxlive.com.evil.com": BIG,
       "evilxboxlive.com": BIG, "a_b;c.xboxlive.com": BIG, "example.com": BIG}
panel.record_console(store, bad, CATALOGUE)
check("none of them is", [r["name"] for r in store.q("SELECT name FROM console_hosts")] == [NEW],
      [r["name"] for r in store.q("SELECT name FROM console_hosts")])
store.run("INSERT INTO custom_domains (domain, added_at) VALUES ('mine.xboxlive.com', ?)",
          (panel.now(),))
panel.record_console(store, {"a.mine.xboxlive.com": BIG}, CATALOGUE)
check("nor a name under one the operator added", store.one(
    "SELECT 1 FROM console_hosts WHERE name = 'a.mine.xboxlive.com'") is None)
for junk in (None, [], "x", {"d7.xboxlive.com": "x"}, {"d7.xboxlive.com": -5}, {5: 5},
             {"d7.xboxlive.com": True}):
    panel.record_console(store, junk, CATALOGUE)
check("a report that makes no sense changes nothing", store.one(
    "SELECT 1 FROM console_bytes WHERE name = 'd7.xboxlive.com'") is None)
panel.record_console(store, {"n%d.xboxlive.com" % i: BIG for i in range(30)}, CATALOGUE)
n = store.one("SELECT COUNT(*) AS n FROM console_hosts")["n"]
check("no more than %d in a day" % panel.LEARN_PER_DAY, n == panel.LEARN_PER_DAY, n)

print("taking one back")
check("the command says what it learned", NEW in panel.console_hosts_cmd(store, []))
panel.console_hosts_cmd(store, ["never", NEW])
check("«never» puts it back on the relay", longest(rules(game), NEW) == "relay")
panel.record_console(store, {NEW: BIG}, CATALOGUE)
check("  and it is not learned again", longest(rules(game), NEW) == "relay")
panel.console_hosts_cmd(store, ["on", NEW])
check("«on» makes it direct again", longest(rules(game), NEW) == "direct")
store.set_setting("learn_downloads", "0")
check("the switch turns all of it off", longest(rules(game), NEW) == "relay")
panel.record_console(store, {"d9.xboxlive.com": BIG}, CATALOGUE)
store.set_setting("learn_downloads", "1")
check("  and nothing is learned meanwhile", store.one(
    "SELECT 1 FROM console_hosts WHERE name = 'd9.xboxlive.com'") is None)

print("what the exit reports")
for who, mod in (("panel", panel), ("node", sync)):
    box = mod.ConsoleLog(port=0)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    for line in ("<190>Dec 22 11:00:00 console: d3.xboxlive.com 5000000",
                 "<190>Dec 22 11:00:01 console: d3.xboxlive.com 7000000",
                 "junk", "<190>Dec 22 11:00:01 console: d3.xboxlive.com -", "\xff\xfe"):
        s.sendto(line.encode("latin-1"), ("127.0.0.1", box.port))
    for _ in range(50):
        if box.peek().get("d3.xboxlive.com") == 12000000:
            break
        time.sleep(0.05)
    check("%s: adds up by name" % who, box.peek() == {"d3.xboxlive.com": 12000000}, box.peek())
    got = box.peek()
    s.sendto(b"<190>Dec 22 11:00:02 console: d3.xboxlive.com 1000000", ("127.0.0.1", box.port))
    for _ in range(50):
        if box.peek()["d3.xboxlive.com"] == 13000000:
            break
        time.sleep(0.05)
    box.delivered(got)
    check("%s: what came while it was being delivered is kept" % who,
          box.peek() == {"d3.xboxlive.com": 1000000}, box.peek())
    box.close()
src = read("templates/smartdns-sync")
node = src[src.index("def node_once"):src.index("def node_loop")]
check("a node sends it, and forgets it only once the panel answered",
      '"console"' in node and node.index('post("/node"') < node.index(".delivered("))

print("downloads over https (443)")
store.run("DELETE FROM console_hosts")
panel.TLS_SEEN.clear()
uid = store.run("INSERT INTO users (phone, first_name, created_at, status, quota_bytes,"
                " quota_mode, template_id) VALUES ('0912', 't', ?, 'active', 0, 'oneoff', ?)",
                (panel.now(), game)).lastrowid
uid2 = store.run("INSERT INTO users (phone, first_name, created_at, status, quota_bytes,"
                 " quota_mode, template_id) VALUES ('0913', 't', ?, 'active', 0, 'oneoff', ?)",
                 (panel.now(), game)).lastrowid
for u, ip in ((uid, "203.0.113.5"), (uid2, "203.0.113.6")):
    store.run("INSERT INTO ips (user_id, ip, added_at) VALUES (?, ?, ?)", (u, ip, panel.now()))
S = "dlnew-ssl.xboxlive.com"


def state(name):
    r = store.one("SELECT state FROM console_hosts WHERE name = ?", (name,))
    return r["state"] if r else None


half = panel.LEARN_BYTES // 2 + 1
panel.record_services(store, {"203.0.113.5": {S: half}, "203.0.113.6": {S: half}}, CATALOGUE)
check("many customers a little each is no download", state(S) is None, state(S))
panel.record_services(store, {"203.0.113.5": {S: half}}, CATALOGUE)
check("one customer a download's worth: to be checked first", state(S) == "check", state(S))
check("  still on the relay until then", longest(rules(game), S) == "relay")
check("  the relays are asked about it", panel.direct_checks(store) == [S], panel.direct_checks(store))
panel.record_services(store, {"203.0.113.5": {
    n: BIG for n in ("xsts.auth.xboxlive.com", "login-eu.xboxlive.com", "licensing.xboxlive.com",
                     "store-images.api.xbox.com", "accounts.playstation.com", "ea.com", ":80",
                     "gateway.ea.com", "gs9.dl.playstation.net")}}, CATALOGUE)
check("a sign-in, licence or store name is never a candidate, however much it carried",
      [r["name"] for r in store.q("SELECT name FROM console_hosts")] == [S],
      [r["name"] for r in store.q("SELECT name FROM console_hosts")])
panel.note_direct(store, {S: False, "xsts.auth.xboxlive.com": True, "nobody.xboxlive.com": True, 7: 1})
check("closed from Iran: stays on the relay, so the download still works",
      state(S) == "blocked" and longest(rules(game), S) == "relay")
check("  an answer nobody asked for is not taken", state("xsts.auth.xboxlive.com") is None
      and state("nobody.xboxlive.com") is None)
check("  not asked again at once", panel.direct_checks(store) == [])
store.run("UPDATE console_hosts SET at = '2020-01-01T00:00:00+00:00' WHERE name = ?", (S,))
check("  but asked again a day later", panel.direct_checks(store) == [S])
panel.note_direct(store, {S: True})
check("open from Iran: direct in the game plan, routed in the full one",
      longest(rules(game), S) == "direct" and longest(rules(full), S) == "relay")
panel.console_hosts_cmd(store, ["never", S])
panel.note_direct(store, {S: True})
check("«never» is not undone by a check", state(S) == "never")
src_p = read("templates/smartdns-panel")
check("the sync carries the question and the answer",
      '"direct_check": direct_checks(self.store)' in src_p and 'body.get("direct_checked")' in src_p)
check("  on the relay as well", 'answer.get("direct_check")' in src
      and 'payload["direct_checked"]' in src)

print("the relay's check")
direct, via, asked = {}, {}, []


def fake(host, address=None, timeout=6.0):
    asked.append(address)
    return (via if address == "127.0.0.1" else direct)[address]


real_tls, real_ask = sync.tls_probe, sync.ask_a
sync.tls_probe, sync.ask_a = fake, lambda name: ["9.9.9.1", "9.9.9.2", "9.9.9.3"]
ok, no = ["ok", "HTTP 403", 5], ["fail", "timeout", 5]
via["127.0.0.1"] = ok
for want, answers, label in (
        (True, (ok, ok, ok), "same answer both ways: open"),
        (True, (ok, no, ok), "one dead edge of three does not matter"),
        (False, (no, no, ok), "most edges dead: closed"),
        (False, (["ok", "HTTP 451", 5],) * 3, "another answer than through the exit: closed to Iran"),
        (False, (["fail", "name", 5],) * 3, "a certificate for other names: no https there")):
    direct.update(zip(("9.9.9.1", "9.9.9.2", "9.9.9.3"), answers))
    check(label, sync.open_direct(S) is want)
via["127.0.0.1"] = no
direct.update({a: ok for a in direct})
check("nothing to compare with: no answer either way", sync.open_direct(S) is None)
sync.ask_a = lambda name: []
check("no address: no answer either way", sync.open_direct(S) is None)
sync.tls_probe, sync.ask_a = real_tls, real_ask
sync.open_direct = lambda n: {"a.xboxlive.com": True, "b.xboxlive.com": None}.get(n)
sync.start_direct(["a.xboxlive.com", "b.xboxlive.com", "bad name", 5])
for _ in range(50):
    if not sync.DIRECT["busy"]:
        break
    time.sleep(0.05)
check("only what it is sure of is reported", sync.DIRECT["done"] == {"a.xboxlive.com": True},
      sync.DIRECT["done"])

print("asking the real resolvers, not this relay's own")
u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
u.bind(("127.0.0.1", 0))


def answer_two():
    q, who = u.recvfrom(4096)
    end = q.index(b"\0", 12) + 5
    rr = b"\xc0\x0c\x00\x05\x00\x01\x00\x00\x00\x3c\x00\x04\x01x\xc0\x0c"
    a = b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04"
    u.sendto(q[:2] + b"\x81\x80\x00\x01\x00\x03\x00\x00\x00\x00" + q[12:end] + rr
             + a + bytes([9, 9, 9, 9]) + a + bytes([10, 10, 34, 35]), who)


threading.Thread(target=answer_two, daemon=True).start()
sync.current_upstream = lambda: ["127.0.0.1#%d" % u.getsockname()[1]]
got = sync.ask_a("x.xboxlive.com")
check("the addresses, less a filtering page's", got == ["9.9.9.9"], got)
u.close()

print("dnsmasq")
if not shutil.which("dnsmasq"):
    print("  skip  dnsmasq is not installed")
else:
    panel.console_hosts_cmd(store, ["on", NEW])
    up = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    up.bind(("127.0.0.1", 0))

    def real():
        while True:
            try:
                q, who = up.recvfrom(4096)
            except OSError:
                return
            up.sendto(q[:2] + b"\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00" + question(q)
                      + b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04\x09\x09\x09\x09", who)

    def question(q):
        return q[12:q.index(b"\0", 12) + 5]
    threading.Thread(target=real, daemon=True).start()
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    conf = os.path.join(tmp, "game.conf")
    with open(conf, "w") as fh:
        fh.write("\n".join(["port=%d" % port, "listen-address=127.0.0.1", "bind-interfaces",
                            "no-resolv", "no-hosts", "server=127.0.0.1#%d" % up.getsockname()[1]]
                           + rules(game)) + "\n")
    p = subprocess.Popen(["dnsmasq", "-k", "-C", conf, "--user=root", "--pid-file="],
                         stderr=subprocess.PIPE)
    try:
        time.sleep(0.7)

        def ask(name):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(3)
            q = struct.pack("!HHHHHH", 7, 256, 1, 0, 0, 0) + b"".join(
                bytes([len(x)]) + x.encode() for x in name.split(".")) + b"\0\0\1\0\1"
            s.sendto(q, ("127.0.0.1", port))
            return socket.inet_ntoa(s.recvfrom(4096)[0][-4:])
        got = {n: ask(n) for n in SONY + XBOX + [NEW]}
        check("answers every download with its real address",
              set(got.values()) == {"9.9.9.9"}, [n for n in got if got[n] != "9.9.9.9"])
        got = {n: ask(n) for n in ONLINE}
        check("and every online name with the relay's", set(got.values()) == {ME}, got)
    except OSError as e:
        check("dnsmasq took the rules", False, e)
    finally:
        p.kill()
        up.close()

print("nginx")
conf = read("templates/exit-nginx.conf")
check("the exit forgets who asked: a name and a size, no address",
      re.search(r"log_format console '\$host \$body_bytes_sent';", conf))
check("the installer carries it", "#    log_format console '$host $body_bytes_sent';"
      in read("doctor-dns.sh").splitlines())
port = re.search(r"access_log syslog:server=127\.0\.0\.1:(\d+),", conf)
check("nginx, the panel and a node agree on the port",
      port and int(port.group(1)) == panel.CONSOLE_PORT == sync.CONSOLE_PORT)
if not shutil.which("nginx") or not port:
    print("  skip  nginx is not installed")
else:
    # The console server as shipped, in front of a server that plays the CDN.
    http = conf[conf.index("http {"):]
    maps = "\n".join(l for l in http.splitlines()
                     if "console_bulk" in l or "log_format console" in l)
    maps = re.search(r"    map \$body_bytes_sent \$console_bulk \{.*?\n    \}", http, re.S).group(0) \
        + "\n    log_format console '$host $body_bytes_sent';\n"
    block = next(b for b in re.findall(r"\n    server \{\n.*?\n    \}\n", http, re.S)
                 if "xboxlive" in b)
    box = sync.ConsoleLog(port=0)

    def free():
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        n = s.getsockname()[1]
        s.close()
        return n
    front, cdn = free(), free()
    block = (block.replace("listen 80;", "listen 127.0.0.1:%d;" % front)
             .replace("        listen [::]:80;\n", "")
             .replace("        include /etc/nginx/smartdns-relays.conf;\n", "")
             .replace("proxy_pass http://$http_host$request_uri;",
                      "proxy_pass http://127.0.0.1:%d$request_uri;" % cdn)
             .replace(":%d," % panel.CONSOLE_PORT, ":%d," % box.port))
    os.makedirs(os.path.join(tmp, "www"))
    for name, size in (("big", 3000000), ("small", 900)):
        with open(os.path.join(tmp, "www", name), "wb") as fh:
            fh.write(b"x" * size)
    os.chmod(tmp, 0o755)
    path = os.path.join(tmp, "nginx.conf")
    with open(path, "w") as fh:
        fh.write("user root; daemon off; pid %s/n.pid; error_log %s/err; events {}\nhttp {\n"
                 "access_log off;\n%s\n%s\nserver { listen 127.0.0.1:%d; root %s/www; }\n}\n"
                 % (tmp, tmp, maps, block, cdn, tmp))
    p = subprocess.Popen(["nginx", "-c", path], stderr=subprocess.PIPE)
    try:
        time.sleep(0.8)

        def get(what, host="XVCF7.xboxlive.com"):
            s = socket.create_connection(("127.0.0.1", front), timeout=5)
            s.sendall(("GET /%s HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n"
                       % (what, host)).encode())
            n = 0
            while True:
                d = s.recv(65536)
                if not d:
                    return n
                n += len(d)
        whole = get("big")
        get("small")
        for _ in range(40):
            if box.peek():
                break
            time.sleep(0.05)
        time.sleep(0.2)
        check("a download through it is counted under its name, a small answer is not",
              box.peek() == {"xvcf7.xboxlive.com": 3000000} and whole > 3000000, box.peek())
        box.close()
        check("and still arrives whole when nobody is listening", get("big") > 3000000)
    except OSError as e:
        check("nginx served the download", False, e)
    finally:
        p.terminate()
        p.wait()

shutil.rmtree(tmp, ignore_errors=True)
print()
print("FAILED: %d" % len(fails) if fails else "all ok")
sys.exit(1 if fails else 0)
