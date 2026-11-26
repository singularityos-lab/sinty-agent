import json, os, signal, socket, subprocess, sys, tempfile, time

BIN = sys.argv[1]
MINUTES = float(sys.argv[2]) if len(sys.argv) > 2 else 20
TURNS = int(sys.argv[3]) if len(sys.argv) > 3 else 300
home = tempfile.mkdtemp()
rt = os.path.join(home, "run")
os.makedirs(rt, mode=0o700)
fails = []


def check(label, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + label + (" " + str(extra)[:600] if not ok else ""), flush=True)
    if not ok:
        fails.append(label)


fake = os.path.join(home, "bin")
os.makedirs(fake)
log = os.path.join(home, "turns.jsonl")
open(os.path.join(fake, "sinty"), "w").write(f"""#!{sys.executable}
import fcntl, json, os, random, socket, sys, time
prompt = sys.argv[-1]
gid = "pulse" if "(id pulse)" in prompt else "long"
lf = open({log!r} + ".lock", "w")
fcntl.flock(lf, fcntl.LOCK_EX)
n = sum(1 for l in open({log!r}) if json.loads(l)["goal"] == gid and json.loads(l)["ev"] == "start") if os.path.exists({log!r}) else 0
open({log!r}, "a").write(json.dumps({{"goal": gid, "ev": "start", "n": n, "pid": os.getpid(), "t": time.time(), "prompt": prompt[-1500:]}}) + "\\n")
fcntl.flock(lf, fcntl.LOCK_UN)
def end(kind):
    open({log!r}, "a").write(json.dumps({{"goal": gid, "ev": kind, "n": n, "pid": os.getpid(), "t": time.time()}}) + "\\n")
s = socket.socket(socket.AF_UNIX)
s.connect(os.environ["XDG_RUNTIME_DIR"] + "/sinty-agent/mcp.sock")
fh = s.makefile("rw")
fh.write("token " + os.environ.get("SINTY_AGENT_TOKEN", "") + "\\n")
def tool(name, **k):
    fh.write(json.dumps({{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {{"name": name, "arguments": k}}}}) + "\\n")
    fh.flush()
    return json.loads(fh.readline())["result"]
if gid == "pulse":
    tool("goal_note", id="pulse", note="pulse %d" % n)
    end("ok")
    print("pulse")
    sys.exit(0)
if n >= {TURNS}:
    tool("goal_note", id="long", note="turn %d: finished" % n)
    tool("goal_done", id="long", result="all %d turns done" % n)
    end("ok")
    print("done")
    sys.exit(0)
if n % 11 == 5:
    end("hang")
    time.sleep(100000)
time.sleep(random.random() * 1.5)
if n % 7 == 3:
    end("fail")
    sys.exit(3)
tool("goal_note", id="long", note="turn %d: checked the thing, all fine" % n)
end("ok")
print("turn %d ok" % n)
""")
os.chmod(os.path.join(fake, "sinty"), 0o755)

cfg = os.path.join(home, "sinty-agent")
os.makedirs(cfg)
json.dump({"mode": "auto", "background": False}, open(os.path.join(cfg, "config.json"), "w"))
base = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_DATA_HOME=home, XDG_CACHE_HOME=home, XDG_STATE_HOME=home,
            XDG_RUNTIME_DIR=rt, SINTY_AGENT_TICK="1", SINTY_AGENT_JOB_LIMIT="6", PATH=fake + ":" + os.environ["PATH"])
for k in ("DISPLAY", "WAYLAND_DISPLAY"):
    base.pop(k, None)
sock = os.path.join(rt, "sinty-agent", "mcp.sock")


def start():
    if os.path.exists(sock):
        os.unlink(sock)
    d = subprocess.Popen([BIN + "/sinty-agentd"], env=base, stderr=subprocess.DEVNULL)
    for _ in range(100):
        if os.path.exists(sock):
            break
        time.sleep(0.1)
    subprocess.run([BIN + "/sinty-agent", "mode", "autopilot"], env=base, capture_output=True)
    return d


def tool(name, /, **k):
    s = socket.socket(socket.AF_UNIX)
    s.connect(sock)
    fh = s.makefile("rw")
    fh.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": k}}) + "\n")
    fh.flush()
    r = json.loads(fh.readline())["result"]
    s.close()
    return r["isError"], r["content"][0]["text"]


def events():
    return [json.loads(l) for l in open(log)] if os.path.exists(log) else []


def goal(gid):
    gs = json.loads(tool("goals_list")[1])["goals"]
    g = [x for x in gs if x["id"] == gid]
    return g[0] if g else {}


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        st = open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[0]
        return st != "Z"
    except OSError:
        return False


def rss(pid):
    for l in open("/proc/%d/status" % pid):
        if l.startswith("VmRSS:"):
            return int(l.split()[1])
    return 0


d = start()
e, t = tool("goal_start", id="long", title="Long run", goal="Keep checking the thing until it is finished")
check("the long goal starts", not e, t)
e, t = tool("goal_start", id="pulse", title="Pulse", goal="Check once a minute", every_minutes=1)
check("the periodic goal starts", not e, t)

t0 = time.time()
deadline = t0 + MINUTES * 60
kills = 0
orphans = []
stop_done = False
mem = []
next_kill = time.time() + 40
while time.time() < deadline:
    time.sleep(2)
    g = goal("long")
    if g.get("status") != "active":
        break
    if not stop_done and len([x for x in events() if x["goal"] == "long" and x["ev"] == "start"]) >= 60:
        before = len(events())
        subprocess.run([BIN + "/sinty-agent", "stop"], env=base, capture_output=True)
        time.sleep(1)
        live = [x["pid"] for x in events() if x["ev"] == "start" and alive(x["pid"])]
        time.sleep(8)
        quiet = len([x for x in events()[before:] if x["ev"] == "start"]) == 0
        check("stop ends the turn in progress and starts no new one", quiet and not any(alive(p) for p in live), (quiet, live))
        subprocess.run([BIN + "/sinty-agent", "resume"], env=base, capture_output=True)
        stop_done = True
    if time.time() >= next_kill and time.time() < deadline - 180:
        busy = [x["pid"] for x in events() if x["ev"] == "start" and alive(x["pid"])]
        mem.append(("before kill", rss(d.pid)))
        d.send_signal(signal.SIGKILL)
        d.wait()
        time.sleep(1.5)
        orphans += [p for p in busy if alive(p)]
        kills += 1
        d = start()
        next_kill = time.time() + 35 + (kills % 3) * 10
mem_start = rss(d.pid)
end_wait = time.time() + 120
while time.time() < end_wait and goal("long").get("status") == "active":
    time.sleep(2)
mem_end = rss(d.pid)

ev = events()
g = goal("long")
p = goal("pulse")
starts = [x for x in ev if x["goal"] == "long" and x["ev"] == "start"]
print("turns", len(starts), "kills", kills, "status", g.get("status"), "rss", mem_start, mem_end, mem, flush=True)
check("the long goal reached the end through every failure, hang and restart", g.get("status") == "done" and g.get("result", "").startswith("all"), {k: g.get(k) for k in ("status", "result", "turns", "failures", "last_said")})
check("the daemon was killed in the middle of the run several times", kills >= 3, kills)
check("no turn outlived the daemon that started it", not orphans, orphans)
hangs = [x for x in ev if x["ev"] == "hang"]
check("hung turns were stopped by the time limit", hangs and all(not alive(x["pid"]) for x in hangs), len(hangs))
spans = {}
for x in ev:
    spans.setdefault((x["goal"], x["pid"]), []).append(x)
over = []
for gid in ("long", "pulse"):
    runs = sorted([(v[0]["t"], v[-1]["t"] if len(v) > 1 else None, k[1]) for k, v in spans.items() if k[0] == gid])
    for (a0, a1, pa), (b0, b1, pb) in zip(runs, runs[1:]):
        if a1 is None and alive(pa):
            over.append((gid, pa, pb))
        elif a1 is not None and b0 < a1 - 0.05:
            over.append((gid, pa, pb))
check("two turns of the same goal never ran at once", not over, over[:5])
pulses = sorted(x["t"] for x in ev if x["goal"] == "pulse" and x["ev"] == "start")
gaps = [b - a for a, b in zip(pulses, pulses[1:])]
check("the periodic goal ran once a minute in parallel", len(pulses) >= max(2, int((time.time() - t0) / 60) - 3) and all(x >= 58 for x in gaps), (len(pulses), [round(x, 1) for x in gaps]))
check("the periodic goal is still active", p.get("status") == "active", p.get("status"))
notes = g.get("notes", [])
check("the notes are kept and capped", 0 < len(notes) <= 200, len(notes))
last_prompts = [x["prompt"] for x in starts[-3:]]
check("every turn starts from the latest notes", all("turn %d" % (x["n"] - 1) in x["prompt"] or "turn %d" % (x["n"] - 2) in x["prompt"] or "turn %d" % (x["n"] - 3) in x["prompt"] for x in starts[-3:]), last_prompts[-1][-400:] if last_prompts else "")
check("the daemon memory stays flat", mem_end < 60000 and mem_end - mem_start < 8000, (mem_start, mem_end))

d.terminate()
d.wait()
print("FAILS", len(fails))
sys.exit(1 if fails else 0)
