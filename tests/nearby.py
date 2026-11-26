import json, os, socket, subprocess, sys, tempfile, time
from gi.repository import Gio, GLib

if len(sys.argv) > 1 and sys.argv[1] == "notifications":
    XML = """<node><interface name="org.freedesktop.Notifications">
<method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="a{sv}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/></method>
<method name="CloseNotification"><arg type="u" direction="in"/></method>
<method name="GetCapabilities"><arg type="as" direction="out"/></method>
<method name="GetServerInformation"><arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/><arg type="s" direction="out"/></method>
<signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
<signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal>
</interface></node>"""
    out = sys.argv[2]
    count = [0]

    def method(conn, sender, path, iface, name, params, inv):
        if name == "Notify":
            count[0] += 1
            app, _, icon, summary, body, actions, hints, _ = params.unpack()
            open(out, "a").write(json.dumps({"id": count[0], "summary": summary, "body": body, "actions": list(actions)}) + "\n")
            inv.return_value(GLib.Variant("(u)", (count[0],)))
        elif name == "GetCapabilities":
            inv.return_value(GLib.Variant("(as)", (["actions", "body"],)))
        elif name == "GetServerInformation":
            inv.return_value(GLib.Variant("(ssss)", ("fake", "test", "1", "1.2")))
        else:
            inv.return_value(None)

    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    bus.register_object("/org/freedesktop/Notifications", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], method, None, None)
    Gio.bus_own_name_on_connection(bus, "org.freedesktop.Notifications", 0, None, None)
    GLib.MainLoop().run()

NEARBY, BIN = sys.argv[1], sys.argv[2]
fails = []


def check(label, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + label + (" " + str(extra)[:600] if not ok else ""), flush=True)
    if not ok:
        fails.append(label)


def wait(pred, secs=15):
    end = time.time() + secs
    v = None
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.2)
    return v


procs = []
bus_b = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1"], stdout=subprocess.PIPE, text=True)
procs.append(bus_b)
addr_b = bus_b.stdout.readline().strip()


def device(name, port, peer, bus):
    home = tempfile.mkdtemp()
    os.makedirs(home + "/Downloads")
    open(home + "/nearby.conf", "w").write("[Nearby]\nEnabled=true\nDiscovery=\nUdpPort=%d\nTcpPorts=17181;17189;\nTransferPorts=17190;17199;\nAddresses=127.0.0.1:%d;\n" % (port, peer))
    open(home + "/user-dirs.dirs", "w").write('XDG_DOWNLOAD_DIR="$HOME/Downloads"\n')
    env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_DATA_HOME=home + "/data", XDG_CACHE_HOME=home + "/cache", XDG_STATE_HOME=home + "/state",
               SINGULARITY_NEARBY_CONF=home + "/nearby.conf", DBUS_SESSION_BUS_ADDRESS=bus, GIO_USE_VFS="local")
    for k in ("WAYLAND_DISPLAY", "DISPLAY"):
        env.pop(k, None)
    rt = os.path.join(home, "run")
    os.makedirs(rt, mode=0o700)
    env["XDG_RUNTIME_DIR"] = rt
    log = home + "/notifications.jsonl"
    procs.append(subprocess.Popen([sys.executable, os.path.abspath(__file__), "notifications", log], env=env))
    time.sleep(0.5)
    procs.append(subprocess.Popen([NEARBY], env=env, stderr=open(home + "/nearby.log", "w")))
    c = Gio.DBusConnection.new_for_address_sync(bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    owned = wait(lambda: c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", GLib.Variant("(s)", ("dev.sinty.Nearby",)), GLib.VariantType("(b)"), 0, 5000, None).unpack()[0], 30)
    check("Nearby starts on computer " + name, owned, open(home + "/nearby.log").read()[-300:])
    return home, env, log


home_a, env_a, notes_a = device("A", 17180, 17280, os.environ["DBUS_SESSION_BUS_ADDRESS"])
home_b, env_b, notes_b = device("B", 17280, 17180, addr_b)
cfg = os.path.join(home_a, "sinty-agent")
os.makedirs(cfg)
json.dump({"mode": "auto", "background": False}, open(os.path.join(cfg, "config.json"), "w"))
procs.append(subprocess.Popen([BIN + "/sinty-agentd"], env=env_a))
sock = os.path.join(env_a["XDG_RUNTIME_DIR"], "sinty-agent", "mcp.sock")
wait(lambda: os.path.exists(sock), 10)
subprocess.run([BIN + "/sinty-agent", "mode", "autopilot"], env=env_a, capture_output=True)
s = socket.socket(socket.AF_UNIX)
s.connect(sock)
fh = s.makefile("rw")


def tool(name, /, **k):
    fh.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": k}}) + "\n")
    fh.flush()
    r = json.loads(fh.readline())["result"]
    return r["isError"], r["content"][0]["text"]


def dev(action, **k):
    return tool("devices", action=action, **k)


def parsed(text):
    try:
        return GLib.Variant.parse(None, text, None, None).unpack()
    except GLib.Error:
        return None


conn_b = Gio.DBusConnection.new_for_address_sync(addr_b, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)


def on_b(method, args=None, reply=None):
    return conn_b.call_sync("dev.sinty.Nearby", "/dev/sinty/Nearby", "dev.sinty.Nearby1", method, args, GLib.VariantType(reply) if reply else None, 0, 10000, None)


signals_b = []
conn_b.signal_subscribe("dev.sinty.Nearby", "dev.sinty.Nearby1", None, "/dev/sinty/Nearby", None, 0, lambda c, sender, path, iface, name, params: signals_b.append((name, params.unpack())))
ctx = GLib.MainContext.default()


def pump(secs=0.3):
    end = time.time() + secs
    while time.time() < end:
        ctx.iteration(False)
        time.sleep(0.02)


def notes(path):
    return [json.loads(l) for l in open(path)] if os.path.exists(path) else []


def peer():
    e, t = dev("list")
    ds = parsed(t) if not e else None
    return next((d for d in ds or [] if d.get("reachable")), None)


b = wait(peer, 20)
check("devices list finds the other Sinty computer on the network", b is not None, dev("list"))
bid = b["id"] if b else ""
id_a = wait(lambda: next((d["id"] for d in on_b("ListDevices", None, "(aa{sv})").unpack()[0] if d.get("reachable")), None), 10)
check("the other computer sees this one too", id_a is not None)
e, t = dev("get", id=bid)
check("devices get describes it", not e and parsed(t) and parsed(t)["id"] == bid, t)
check("sharing before pairing is refused", dev("share_text", id=bid, text="too early")[0])

e, t = dev("pair", id=bid)
check("devices pair asks the other computer", not e, t)
asked = wait(lambda: (pump(), [x for x in signals_b if x[0] == "PairRequested"])[1], 10)
check("the other computer is asked to pair, with a code", asked and asked[0][1][0] == id_a and asked[0][1][2] != "", signals_b)
on_b("AcceptPair", GLib.Variant("(s)", (id_a,)))
paired = wait(lambda: (parsed(dev("get", id=bid)[1]) or {}).get("paired"), 10)
check("once accepted there, both are paired", paired, dev("get", id=bid))

e, t = dev("share_text", id=bid, text="Ciao dall'altro computer")
check("devices share_text sends the text", not e, t)
got = wait(lambda: [n for n in notes(notes_b) if n["body"] == "Ciao dall'altro computer"], 10)
check("the text arrives on the other computer", got, notes(notes_b))

e, t = dev("share_url", id=bid, url="https://sinty.dev/news")
got = wait(lambda: [n for n in notes(notes_b) if n["body"] == "https://sinty.dev/news"], 10)
check("devices share_url sends the link", not e and got, (t, notes(notes_b)))

e, t = dev("ring", id=bid)
check("ringing a computer is off until turned on, and says so", e and "off" in t, t)
e, t = dev("set_feature", id=bid, feature="findmyphone", enabled=True)
check("devices set_feature turns ringing on for that computer", not e, t)
on_b("SetPluginEnabled", GLib.Variant("(ssb)", (id_a, "findmyphone", True)))
on_b("SetPluginEnabled", GLib.Variant("(ssb)", (id_a, "clipboard", True)))
check("devices set_feature refuses a feature that does not exist", dev("set_feature", id=bid, feature="teleport", enabled=True)[0])
e, t = dev("ring", id=bid)
got = wait(lambda: [n for n in notes(notes_b) if "Looking for" in n["summary"]], 10)
check("devices ring makes the other computer call for attention", not e and got, (t, notes(notes_b)))

signals_b.clear()
dev("set_feature", id=bid, feature="clipboard", enabled=True)
e, t = dev("send_clipboard", text="copiato su A")
got = wait(lambda: (pump(), [x for x in signals_b if x[0] == "ClipboardReceived" and x[1][0] == "copiato su A"])[1], 10)
check("devices send_clipboard puts the text in the other clipboard", not e and got, (t, signals_b))

doc = os.path.join(home_a, "relazione.txt")
open(doc, "w").write("contenuto della relazione\n" * 200)
signals_b.clear()
e, t = dev("share_files", id=bid, uris=[doc])
check("devices share_files starts sending the file", not e, t)
req = wait(lambda: (pump(), [x for x in signals_b if x[0] == "TransferRequested"])[1], 15)
check("the other computer is asked to accept the file", req, signals_b)
if req:
    on_b("AcceptTransfer", GLib.Variant("(sb)", (req[0][1][0], False)))
arrived = os.path.join(home_b, "Downloads", "relazione.txt")
wait(lambda: os.path.exists(arrived) and open(arrived).read() == open(doc).read(), 15)
check("the file lands whole in the other Downloads folder", os.path.exists(arrived) and open(arrived).read() == open(doc).read(), os.listdir(home_b + "/Downloads"))
e, t = dev("always_allow_files", id=bid, enabled=True)
check("devices always_allow_files answers", not e, t)
e, t = dev("transfers")
check("devices transfers shows the finished transfer", not e and "relazione.txt" in t, t)

e, t = dev("place", id=bid, output="HEADLESS-1", side="sideways", start=0, end=1080)
check("devices place refuses a side that does not exist", e, t)
e, t = dev("place", id=bid, output="HEADLESS-1", side="right", start=0, end=1080)
can = (parsed(dev("get", id=bid)[1]) or {}).get("can-share-input")
check("devices place either places the screen or says why it cannot", (not e) if can else (e and "keyboard and pointer" in t), (can, t))

e, t = dev("unpair", id=bid)
unpaired = wait(lambda: not (parsed(dev("get", id=bid)[1]) or {}).get("paired", True), 10)
check("devices unpair forgets the other computer", not e and unpaired, t)
check("after unpairing, sharing is refused again", dev("share_text", id=bid, text="after")[0])
check("an unknown device is refused", dev("ring", id="nope")[0])
e, t = dev("connect", address="127.0.0.1:17280")
check("devices connect reaches a device by its address", not e and wait(lambda: peer(), 10), t)

for p in reversed(procs):
    p.terminate()
print("FAILS", len(fails))
sys.exit(1 if fails else 0)
