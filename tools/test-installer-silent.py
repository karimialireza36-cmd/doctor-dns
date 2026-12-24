#!/usr/bin/env python3
"""The installer never ends without a word.

Upstream issue #23 (December 2026): the relay's firewall step saves the
allowlist before it rebuilds the table. With no table to save - a second run,
or one after nftables was reinstalled - `smartdns-acl save` fails, its message
is thrown away, and as the last command of an && list its failure is one that
`set -e` does end the script for. The install stopped in the middle of the
step, before a single rule was loaded.

The same end waited in the last step: dig leaves with 9 when nobody answers,
so the check that says "an unrouted domain still resolves" stopped the
installer instead of being printed as failed.

Both pieces are cut out of the installer as shipped and run under its own
`set` line; smartdns-acl is the real one. The rules go into a real nftables,
in a network namespace of its own, where that is possible.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
BASH = shutil.which("bash")
fails = []


def check(label, cond, detail=""):
    print(("  ok   " if cond else "  FAIL ") + label +
          ((" - " + str(detail)[-500:]) if detail and not cond else ""))
    if not cond:
        fails.append(label)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


if BASH is None:
    print("bash not available - skipping")
    sys.exit(0)
logic = read("tools/installer-logic.sh")
kept = read("doctor-dns.sh")
SET = re.search(r"^set -\w+ .*$", logic, re.M).group(0)
FIREWALL = logic[logic.index('    step "Firewall: rate limit'):]
FIREWALL = FIREWALL[:FIREWALL.index('    step "smartdns-acl command')]
UNROUTED = re.search(r'^    unrouted="\$\(.*?^          "\$\(\[ -n "\$unrouted" \].*?$', logic, re.S | re.M).group(0)

print("The installer")
check("ends on an unhandled failure, which is what makes this matter", "e" in SET.split()[1], SET)
check("doctor-dns.sh has both pieces as they are here", FIREWALL in kept and UNROUTED in kept)
# B in `A && B` with its message hidden and nothing after it: the whole class.
code = kept[:kept.index("\nexit 0\n")]
hidden = [l.strip() for l in code.splitlines() if re.search(r"&&.*2>/dev/null\s*$", l)
          and "||" not in l and not l.lstrip().startswith("#")
          and not re.match(r"\s*(if|elif|while|until)\b", l)]
check("no last command of an && list fails with its message thrown away", not hidden, hidden)

HEAD = """#!/bin/bash
%s
step() { echo "STEP $*"; }; info() { echo "INFO $*"; }; warn() { echo "WARN $*"; }
die() { echo "DIED $*"; exit 1; }
backup_file() { :; }; enable_service() { echo "ENABLED $1"; }
install_payload() { cmp -s "$HERE/new.conf" "$2" && return 1; cp "$HERE/new.conf" "$2"; }
""" % SET
CUSTOMER = ('add element inet smartdns allowed { 203.0.113.7 comment "a" }\n'
            "add element inet smartdns up { 203.0.113.7 counter packets 0 bytes 5000 }\n"
            "add element inet smartdns down { 203.0.113.7 counter packets 0 bytes 7000 }\n")
FAKE = """#!/bin/bash
echo "nft $*" >> "$HERE/calls"
case "$*" in
  "list table inet smartdns") [ -e "$HERE/table" ] ;;
  "-j list table inet smartdns") echo '{"nftables": []}' ;;
  "delete table inet smartdns") rm "$HERE/table" 2>/dev/null ;;
  "-c -f "*) exit 0 ;;
  *10-smartdns.conf) [ ! -e "$HERE/refuse" ] && touch "$HERE/table" ;;
esac
"""


def firewall(table=False, acl=True, same=False, refuse=False, state=True, live=False):
    """Run the step. Returns (exit code, output, nft calls, state file, what is loaded)."""
    here = tempfile.mkdtemp()
    etc = os.path.join(here, "etc")
    os.makedirs(os.path.join(etc, "nftables.d"))
    os.makedirs(os.path.join(here, "bin"))
    here_paths = lambda s: s.replace("/etc/nftables", etc + "/nftables") \
        .replace("/usr/local/bin/smartdns-acl", here + "/bin/smartdns-acl")

    def put(rel, text, mode=0o644):
        path = os.path.join(here, rel)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(path, mode)
    put("new.conf", read("templates/nftables-smartdns.conf"))
    if same:
        put("etc/nftables.d/10-smartdns.conf", read("templates/nftables-smartdns.conf"))
    if state:
        put("etc/nftables.d/20-smartdns-state.conf", CUSTOMER)
    if acl:
        put("bin/smartdns-acl", here_paths(read("templates/smartdns-acl")), 0o755)
    if not live:
        put("bin/nft", FAKE, 0o755)
        put("bin/id", "#!/bin/sh\necho 0\n", 0o755)
        if table:
            put("table", "")
        if refuse:
            put("refuse", "")
    before = ""
    if live and table:
        before = 'nft -f "$HERE/new.conf"\nnft -f "$HERE/etc/nftables.d/20-smartdns-state.conf"\n' \
                 "nft 'add element inet smartdns allowed { 203.0.113.8 comment \"b\" }'\n"
    put("run.sh", HEAD + before + here_paths(FIREWALL) + '\necho "REACHED THE END"\n')
    env = dict(os.environ, HERE=here, PATH=here + "/bin:" + os.environ["PATH"] + ":/usr/sbin:/sbin")
    script = 'bash "$HERE/run.sh"'
    if live:
        script += '; code=$?; echo "=== loaded"; nft list table inet smartdns; exit $code'
    p = subprocess.run((["unshare", "-n"] if live else []) + [BASH, "-c", script],
                       env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    calls = os.path.join(here, "calls")
    calls = open(calls).read() if os.path.exists(calls) else ""
    kept_state = os.path.join(etc, "nftables.d", "20-smartdns-state.conf")
    kept_state = open(kept_state).read() if os.path.exists(kept_state) else ""
    shutil.rmtree(here, ignore_errors=True)
    out, _, loaded = p.stdout.partition("=== loaded")
    return p.returncode, out + p.stderr, calls, kept_state, loaded


print("The firewall step")
code, out, calls, state, _ = firewall()
check("with no table to save it goes on to the end", code == 0 and "REACHED THE END" in out,
      "exit %d: %s" % (code, out))
check("  loads the rules, then the customers it had",
      re.search(r"nft -f \S*10-smartdns\.conf\n.*nft -f \S*20-smartdns-state\.conf", calls, re.S), calls)
check("  and the file they are kept in is not touched by the save that failed", state == CUSTOMER, state)
code, out, _, _, _ = firewall(same=True)
check("the same when only the table is gone and the rules did not change",
      code == 0 and "INFO ruleset loaded" in out, "exit %d: %s" % (code, out))
code, out, calls, _, _ = firewall(table=True)
check("with a table it saves first, then takes it down",
      code == 0 and "-c -f" in calls and calls.index("-c -f") < calls.index("delete table"), (code, out, calls))
code, out, _, _, _ = firewall(acl=False, state=False)
check("a first install, with no smartdns-acl yet, goes through", code == 0 and "REACHED THE END" in out, out)
code, out, calls, _, _ = firewall(table=True, same=True)
check("with nothing to change nothing is loaded again",
      code == 0 and "INFO ruleset already current" in out and "delete" not in calls, (code, out, calls))
code, out, _, _, _ = firewall(refuse=True)
check("rules nft refuses still end it, and it says so",
      code == 1 and "DIED nft rejected the ruleset" in out, (code, out))

able = shutil.which("unshare") and shutil.which("nft", path=os.environ["PATH"] + ":/usr/sbin") and \
    subprocess.run(["unshare", "-n", "sh", "-c", "PATH=$PATH:/usr/sbin nft add table inet t"],
                   capture_output=True).returncode == 0
print("The firewall step, in a real nftables")
if not able:
    print("  skip  needs root, unshare and nft")
else:
    code, out, _, _, loaded = firewall(live=True)
    check("with no table: the rules and the customer are in", code == 0 and "203.0.113.7" in loaded
          and "REACHED THE END" in out, (code, out, loaded[:300]))
    code, out, _, state, loaded = firewall(live=True, table=True)
    check("with one: a customer let in since the last save is still in",
          code == 0 and "203.0.113.7" in loaded and "203.0.113.8" in loaded and "203.0.113.8" in state,
          (code, out, loaded[:300]))

print("The last step")


def last(answer, code):
    here = tempfile.mkdtemp()
    with open(os.path.join(here, "dig"), "w") as fh:
        fh.write("#!/bin/sh\n%s\nexit %d\n" % ("echo " + answer if answer else ":", code))
    os.chmod(os.path.join(here, "dig"), 0o755)
    p = subprocess.run([BASH, "-c", SET + '\ncheck() { echo "$1: $2"; }\n' + UNROUTED + "\necho GOES ON"],
                       env=dict(os.environ, PATH=here + ":" + os.environ["PATH"]),
                       capture_output=True, text=True)
    shutil.rmtree(here)
    return p.returncode, p.stdout


got = last("", 9)
check("a resolver that does not answer is reported, not the end of the installer",
      got == (0, "an unrouted domain still resolves: no\nGOES ON\n"), got)
got = last("192.0.2.1", 0)
check("and one that does passes", got == (0, "an unrouted domain still resolves: yes\nGOES ON\n"), got)

print()
print("%d FAILED: %s" % (len(fails), "; ".join(fails)) if fails else "all checks passed")
sys.exit(1 if fails else 0)
