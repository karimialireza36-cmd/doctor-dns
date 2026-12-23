#!/usr/bin/env python3
"""A DoH address opened in a browser never writes headers of its own.

The redirect to the setup page used to carry nginx's $uri, which is decoded: a
%0d%0a in the address became a real line break in the Location header. Taken
from upstream 4bd6c75. The rules are run in a real nginx when there is one.
"""
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[:400]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def ask(port, target):
    s = socket.create_connection(("127.0.0.1", port), 5)
    s.sendall(("GET %s HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n" % target).encode())
    out = b""
    while True:
        b = s.recv(65536)
        if not b:
            return out.split(b"\r\n\r\n")[0].decode("latin-1")
        out += b


def location(head):
    return [l.split(": ", 1)[1] for l in head.split("\r\n") if l.startswith("Location: ")]


nginx = shutil.which("nginx")
for conf in ("templates/relay-nginx.conf", "templates/exit-nginx.conf"):
    print(conf)
    with open(os.path.join(ROOT, conf), encoding="utf-8") as fh:
        text = fh.read()
    check("no redirect carries the decoded $uri", not re.search(r"return\s+30\d[^;]*\$uri\b", text))
    if not nginx:
        print("  skip the live half (no nginx here)")
        continue
    # The maps and the redirect as they are in the template, nothing retyped.
    maps = re.findall(r'^    map "\$request_method:\$arg_dns".*?^    \}|^    map \$uri .*?^    \}',
                      text, re.S | re.M)
    ret = re.search(r"if \(\$doh_browser\) \{.*?\}", text, re.S).group(0)
    tmp = tempfile.mkdtemp()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    path = os.path.join(tmp, "nginx.conf")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("daemon off; pid %s/pid; error_log stderr;\nevents {}\nhttp { access_log off;\n%s\n"
                 "server { listen 127.0.0.1:%d; location /dns-query { %s\n return 204; } } }\n"
                 % (tmp, "\n".join(maps), port, ret.replace("__DOH_HOST__", "panel.example")))
    p = subprocess.Popen([nginx, "-p", tmp, "-c", path], stderr=subprocess.PIPE)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.1)
        head = ask(port, "/dns-query/abc%0d%0aSet-Cookie:%20a=b")
        check("a line break in the address writes no header",
              " 302 " in head and "\r\nSet-Cookie" not in head, head)
        head = ask(port, "/dns-query/AbC_9-x")
        check("a customer's own address still brings its token",
              len(location(head)) == 1 and location(head)[0].startswith(
                  "https://panel.example:8443/doh-setup") and
              location(head)[0].endswith("/AbC_9-x"), head)
        for odd in ("/dns-query", "/dns-query/", "/dns-query/a/b", "/dns-query/a%20b",
                    "/dns-query/" + "a" * 65):
            check("%s: the setup page with no token" % odd[:24],
                  location(ask(port, odd)) == ["https://panel.example:8443/doh-setup/"],
                  ask(port, odd))
        check("a DoH client's own question is not redirected",
              " 204 " in ask(port, "/dns-query/abc?dns=AAAA"))
    finally:
        p.terminate()
        p.wait()

print()
if fails:
    print("%d FAILED" % len(fails))
    sys.exit(1)
print("all passed")
