#!/usr/bin/env python3
"""A Nintendo Switch passes its own connection test through the exit.

Upstream issue #50 (December 2026): joining a network, the console asks for one
page over plain HTTP and wants 200, the body "ok" and the header
"X-Organization: Nintendo". nintendo.net is routed, the exit's port 80 did not
know the name and answered 301 to https, and the console said there was no
internet.

The names are Nintendo's, as two independent write-ups list them (kinnay's
NintendoClients wiki and the Pretendo Network's documentation):
  Switch    ctest.cdn.nintendo.net, and the speed test ctest-dl-lp1 (GET /30m)
            and ctest-ul-lp1 (POST /1m) beside it
  Switch 2  ctest.p01.ctest.srv.nintendo.net - not under cdn.nintendo.net
Everything else the consoles use, their downloads too, is HTTPS.

The answers come from the real port 80 servers of exit-nginx.conf, in a real
nginx when there is one, in front of a server that plays Nintendo's.
"""
import http.server
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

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


SWITCH, SWITCH2 = "ctest.cdn.nintendo.net", "ctest.p01.ctest.srv.nintendo.net"
DOWN, UP = "ctest-dl-lp1.cdn.nintendo.net", "ctest-ul-lp1.cdn.nintendo.net"
# Nintendo's own that need no port 80, and names that only look like these.
OTHERS = ["nintendo.net", "cdn.nintendo.net", "nintendo.com", "www.nintendo.com",
          "accounts.nintendo.com", "atum.hac.lp1.d4c.nintendo.net", "dauth-lp1.ndas.srv.nintendo.net",
          "evilnintendo.net", "ctest.cdn.evilnintendo.net", "ctest.evilcdn.nintendo.net",
          "ctest.cdn-nintendo.net", "ctest.cdnxnintendo.net", "ctest.cdn.nintendoxnet",
          "ctest.cdn.nintendo.net.evil.com", "ctest.p01.ctest.srv.nintendo.net.evil.com",
          "example.com"]
tmp = tempfile.mkdtemp()
panel, sync = load("panel"), load("sync")
CATALOGUE = json.loads(read("domains/services.json"))["services"] + [panel.CUSTOM_SERVICE]

print("One list of names")
conf = read("templates/exit-nginx.conf")
exit_80 = next(l.strip()[len("server_name ~"):-1] for l in conf.splitlines()
               if l.strip().startswith("server_name ~") and "playstation" in l)
admin_80 = re.search(r'^CONSOLE_HTTP = re\.compile\(r"(.*)"\)$', read("templates/smartdns-admin"), re.M)
check("the exit, smartdns-sync and the admin panel have the same one",
      admin_80 and exit_80 == sync.CONSOLE_HTTP.pattern == admin_80.group(1))
kept = read("doctor-dns.sh")
check("and the installer carries it, in all three",
      kept.count(exit_80 + ";\n") == 1 and kept.count('CONSOLE_HTTP = re.compile(r"%s")\n' % exit_80) == 2)
name = re.compile(exit_80)
check("the connection test of the Switch and the Switch 2, and the speed test, are on it",
      all(name.match(h) for h in (SWITCH, SWITCH2, DOWN, UP)),
      [h for h in (SWITCH, SWITCH2, DOWN, UP) if not name.match(h)])
check("no other name of Nintendo's, and none that only looks like one",
      not [h for h in OTHERS if name.match(h)], [h for h in OTHERS if name.match(h)])

print("Counting and learning downloads")
store = panel.Store(os.path.join(tmp, "panel.db"))
store.ensure_default_template(CATALOGUE)
panel.record_console(store, {h: 40 * panel.LEARN_BYTES for h in (DOWN, SWITCH, SWITCH2)}, CATALOGUE)
check("a speed test on port 80 is no console download: not counted, never learned",
      not store.q("SELECT * FROM console_bytes") and not store.q("SELECT * FROM console_hosts"))
check("the Switch's game downloads are on 443 and still learned there",
      panel.learnable(store, "atum.hac.lp1.d4c.nintendo.net", CATALOGUE))

print("nginx")
if not shutil.which("nginx"):
    print("  skip  nginx is not installed")
else:
    MB30, MB1 = 31457280, 1048576
    asked = []

    class Nintendo(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def answer(self, code, size, body=None):
            asked.append((self.command, self.headers["Host"], self.path, self.headers["User-Agent"]))
            self.send_response(code)
            self.send_header("Content-Length", str(size))
            self.send_header("X-Organization", "Nintendo")
            self.end_headers()
            self.wfile.write(body if body is not None else b"x" * size)

        def do_GET(self):
            agent = self.headers["User-Agent"] or ""
            if not agent.startswith(("NX NIFM/", "Nintendo", "libcurl (nnNifm")):
                self.answer(403, 0)     # as Nintendo's own servers do
            elif self.path == "/30m":
                self.answer(200, MB30)
            else:
                self.answer(200, 2, b"ok")

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if self.headers.get("Transfer-Encoding"):
                n = -1
            left = n
            while left > 0:
                left -= len(self.rfile.read(min(left, 65536)))
            self.answer(200 if n == MB1 else 400, 0)

        def log_message(self, *a):
            pass

    cdn = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Nintendo)
    threading.Thread(target=cdn.serve_forever, daemon=True).start()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        front = s.getsockname()[1]
    # Both servers on 80 as shipped; only where they listen and where the
    # forwarded ones end up is this machine's.
    text = conf[conf.index("http {"):conf.index("\nstream {")]
    servers = [b for b in re.findall(r"\n    server \{\n.*?\n    \}\n", text, re.S)
               if re.search(r"listen 80\b", b)]
    check("the exit has two servers on port 80", len(servers) == 2, len(servers))
    both = ("".join(servers).replace("listen 80", "listen 127.0.0.1:%d" % front)
            .replace("        listen [::]:80;\n", "").replace("        listen [::]:80 default_server;\n", "")
            .replace("        include /etc/nginx/smartdns-relays.conf;\n", "")
            .replace("proxy_pass http://$host:80$request_uri;",
                     "proxy_pass http://127.0.0.1:%d$request_uri;" % cdn.server_port))
    maps = re.search(r"    map \$body_bytes_sent \$console_bulk \{.*?\n    \}", text, re.S).group(0) \
        + "\n    log_format console '$host $body_bytes_sent';\n"
    os.chmod(tmp, 0o755)
    path = os.path.join(tmp, "nginx.conf")
    with open(path, "w") as fh:
        fh.write("%sdaemon off; pid %s/n.pid; error_log %s/err; events {}\nhttp {\naccess_log off;\n%s\n%s}\n"
                 % ("user root; " if os.getuid() == 0 else "", tmp, tmp, maps, both))
    p = subprocess.Popen(["nginx", "-c", path], stderr=subprocess.PIPE)

    def ask(host, line="GET / HTTP/1.1", agent="NX NIFM/00", more="", body=b""):
        s = socket.create_connection(("127.0.0.1", front), timeout=20)
        s.sendall(("%s\r\nHost: %s\r\nUser-Agent: %s\r\nAccept: */*\r\n%sConnection: close\r\n\r\n"
                   % (line, host, agent, more)).encode() + body)
        out = b""
        while True:
            d = s.recv(262144)
            if not d:
                break
            out += d
        s.close()
        head, _, rest = out.partition(b"\r\n\r\n")
        return head.decode("latin-1"), rest

    def passes(host, agent):
        head, rest = ask(host, agent=agent)
        return head.split()[1] == "200" and "\r\nX-Organization: Nintendo" in head and rest == b"ok" \
            or head.split("\r\n")[0]

    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", front), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        got = passes(SWITCH, "NX NIFM/00")
        check("the Switch's connection test passes", got is True, got)
        got = passes(SWITCH2, "libcurl (nnNifm; 0; SDK 20.5.4.0; Add-on 20.5.4.0)")
        check("the Switch 2's connection test passes", got is True, got)
        check("  each under the name the console asked for",
              [a[1] for a in asked] == [SWITCH, SWITCH2], asked)
        head, rest = ask(DOWN, "GET /30m HTTP/1.0", "Nintendo NX")
        check("the speed test's 30 MB arrive whole", head.split()[1] == "200" and len(rest) == MB30,
              (head.split("\r\n")[0], len(rest)))
        head, rest = ask(UP, "POST /1m HTTP/1.0", "Nintendo NX",
                         "Content-Length: %d\r\n" % MB1, b"u" * MB1)
        check("and its 1 MB goes up", head.split()[1] == "200", head.split("\r\n")[0])
        del asked[:]
        wrong = {h: v for h, v in ((h, ask(h)[0]) for h in OTHERS)
                 if v.split()[1] != "301" or "\r\nLocation: https://%s/" % h not in v}
        check("every other name is sent to https as before", not wrong and not asked, wrong or asked)
        bad = ["127.0.0.1?.cdn.nintendo.net", "10.0.0.1:81/.cdn.nintendo.net", "a@b.cdn.nintendo.net",
               "127.0.0.1#.ctest.srv.nintendo.net", "127.0.0.1;.cdn.nintendo.net"]
        got = {h: ask(h)[0].split()[1] for h in bad}
        check("and a made-up one with another address in it goes nowhere",
              set(got.values()) <= {"400", "301"} and not asked, (got, asked))
        head, _ = ask("example.com", "GET http://%s/ HTTP/1.1" % SWITCH)
        check("the name in the request line is the one that is asked for",
              head.split()[1] == "200" and asked and asked[-1][1] == SWITCH, (head[:60], asked))
    except (OSError, IndexError) as e:
        check("nginx answered", False, repr(e))
    finally:
        p.terminate()
        p.wait()
        cdn.shutdown()

shutil.rmtree(tmp, ignore_errors=True)
print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
