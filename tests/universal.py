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
</interface><interface name="dev.sinty.FakeNotifications">
<method name="Invoke"><arg type="u" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>"""
    out = sys.argv[2]
    count = [0]
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)

    def method(conn, sender, path, iface, name, params, inv):
        if name == "Notify":
            count[0] += 1
            app, _, icon, summary, body, actions, hints, _ = params.unpack()
            open(out, "a").write(json.dumps({"id": count[0], "summary": summary, "body": body, "actions": list(actions)}) + "\n")
            inv.return_value(GLib.Variant("(u)", (count[0],)))
        elif name == "Invoke":
            nid, action = params.unpack()
            bus.emit_signal(None, "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "ActionInvoked", GLib.Variant("(us)", (nid, action)))
            bus.emit_signal(None, "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "NotificationClosed", GLib.Variant("(uu)", (nid, 2)))
            inv.return_value(None)
        elif name == "GetCapabilities":
            inv.return_value(GLib.Variant("(as)", (["actions", "body"],)))
        elif name == "GetServerInformation":
            inv.return_value(GLib.Variant("(ssss)", ("fake", "test", "1", "1.2")))
        else:
            inv.return_value(None)

    info = Gio.DBusNodeInfo.new_for_xml(XML)
    for i in info.interfaces:
        bus.register_object("/org/freedesktop/Notifications", i, method, None, None)
    Gio.bus_own_name_on_connection(bus, "org.freedesktop.Notifications", 0, None, None)
    GLib.MainLoop().run()

if len(sys.argv) > 1 and sys.argv[1] == "system":
    XML = """<node><interface name="dev.sinty.Key1">
<method name="Devices"><arg type="a(sssxx)" direction="out"/></method>
<method name="Trust"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
<method name="Revoke"><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
</interface><interface name="dev.sinty.Power1">
<method name="SetStreaming"><arg type="b" direction="in"/></method>
<method name="SetEncoder"><arg type="s" direction="in"/></method>
<method name="SetTerminal"><arg type="s" direction="in"/></method>
<property name="Form" type="s" access="read"/>
</interface></node>"""
    out = sys.argv[2]
    trusted = {}
    bus = Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SYSTEM_BUS_ADDRESS"], Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)

    def method(conn, sender, path, iface, name, params, inv):
        args = list(params.unpack()) if params else []
        open(out, "a").write(json.dumps({"call": name, "args": args}) + "\n")
        if name == "Devices":
            inv.return_value(GLib.Variant("(a(sssxx))", ([(k, i, n, 0, 0) for (k, i), n in trusted.items()],)))
            return
        if name == "Trust":
            trusted[(args[0], args[1])] = args[2]
        elif name == "Revoke":
            trusted.pop((args[0], args[1]), None)
        inv.return_value(None)

    info = Gio.DBusNodeInfo.new_for_xml(XML)
    bus.register_object("/dev/sinty/Key1", info.interfaces[0], method, None, None)
    bus.register_object("/dev/sinty/Power1", info.interfaces[1], method, lambda *a: GLib.Variant("s", "desktop"), None)
    for n in ("dev.sinty.Key1", "dev.sinty.Power1"):
        bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName", GLib.Variant("(su)", (n, 4)), None, 0, 5000, None)
    GLib.MainLoop().run()

if len(sys.argv) > 1 and sys.argv[1] == "landing":
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    out = open(sys.argv[2], "a", buffering=1)

    def started(app):
        w = Gtk.ApplicationWindow(application=app, title="Landing")
        area = Gtk.DrawingArea(hexpand=True, vexpand=True)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda c, x, y: out.write(json.dumps({"x": x, "y": y, "width": area.get_width()}) + "\n"))
        area.add_controller(motion)
        w.set_child(area)
        w.fullscreen()
        w.present()

    app = Gtk.Application(application_id="org.example.Landing")
    app.connect("activate", started)
    app.run([])
    sys.exit(0)

NEARBY, BIN, UC = sys.argv[1], sys.argv[2], sys.argv[3]
LABWC = os.environ.get("LABWC", "labwc")
fails = []
procs = []


def check(label, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + label + (" " + str(extra)[:800] if not ok else ""), flush=True)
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


def bus_daemon():
    p = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--print-address=1"], stdout=subprocess.PIPE, text=True)
    procs.append(p)
    return p.stdout.readline().strip()


def connect(addr):
    return Gio.DBusConnection.new_for_address_sync(addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)


def owned(conn, name):
    return conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", GLib.Variant("(s)", (name,)), GLib.VariantType("(b)"), 0, 5000, None).unpack()[0]


def compositor(rt, log):
    os.makedirs(rt, mode=0o700, exist_ok=True)
    env = dict(os.environ, XDG_RUNTIME_DIR=rt, HOME=os.path.dirname(rt), XDG_CONFIG_HOME=os.path.dirname(rt), WLR_BACKENDS="headless",
               WLR_RENDERER=os.environ.get("LABWC_RENDERER", "pixman"), WLR_LIBINPUT_NO_DEVICES="1", LIBSEAT_BACKEND="noop", WLR_HEADLESS_OUTPUTS="1")
    env.pop("WAYLAND_DISPLAY", None)
    procs.append(subprocess.Popen([LABWC], env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT))
    sock = wait(lambda: next((x for x in os.listdir(rt) if x.startswith("wayland-") and not x.endswith(".lock")), None), 15)
    return sock


system = bus_daemon()
bus_b = bus_daemon()
home_a = tempfile.mkdtemp()
home_b = tempfile.mkdtemp()
run_b = os.path.join(home_b, "run")
rt_a = os.path.join(home_a, "run")
rt_b = os.path.join(run_b, "me")
sock_a = compositor(rt_a, home_a + "/labwc.log")
sock_b = compositor(rt_b, home_b + "/labwc.log")
check("both computers have a desktop", sock_a and sock_b, (sock_a, sock_b))
time.sleep(3)

sys_env = dict(os.environ, DBUS_SYSTEM_BUS_ADDRESS=system)
procs.append(subprocess.Popen([sys.executable, os.path.abspath(__file__), "system", home_b + "/system.jsonl"], env=sys_env))
sysconn = connect(system)
wait(lambda: owned(sysconn, "dev.sinty.Key1"), 10)
core_state = os.path.join(home_b, "core")
os.makedirs(core_state, mode=0o700)
procs.append(subprocess.Popen([UC + "/sinty-cored", "-state", core_state, "-runtime", run_b, "-no-ble", "-codecs", "", "-codec-helper", "", "-port", "17412", "-name", "Computer B"],
                              env=dict(sys_env, XDG_RUNTIME_DIR=rt_b), stdout=open(home_b + "/core.log", "w"), stderr=subprocess.STDOUT))
check("the Core starts on computer B", wait(lambda: owned(sysconn, "dev.sinty.Core1"), 20), open(home_b + "/core.log").read()[-600:])


def device(name, home, rt, wayland, port, peer, bus, extra):
    os.makedirs(home + "/Downloads", exist_ok=True)
    open(home + "/nearby.conf", "w").write("[Nearby]\nEnabled=true\nDiscovery=\nUdpPort=%d\nTcpPorts=17181;17189;\nTransferPorts=17190;17199;\nAddresses=127.0.0.1:%d;\n" % (port, peer))
    env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_DATA_HOME=home + "/data", XDG_CACHE_HOME=home + "/cache", XDG_STATE_HOME=home + "/state",
               SINGULARITY_NEARBY_CONF=home + "/nearby.conf", DBUS_SESSION_BUS_ADDRESS=bus, GIO_USE_VFS="local", XDG_RUNTIME_DIR=rt,
               WAYLAND_DISPLAY=wayland, SINTY_SCREEN_BINARY=UC + "/sinty-screen", **extra)
    env.pop("DISPLAY", None)
    log = home + "/notifications.jsonl"
    procs.append(subprocess.Popen([sys.executable, os.path.abspath(__file__), "notifications", log], env=env))
    time.sleep(0.5)
    procs.append(subprocess.Popen([NEARBY], env=env, stderr=open(home + "/nearby.log", "w")))
    c = connect(bus)
    check("Nearby starts on computer " + name, wait(lambda: owned(c, "dev.sinty.Nearby"), 30), open(home + "/nearby.log").read()[-300:])
    return env, log, c


env_a, notes_a, conn_a = device("A", home_a, rt_a, sock_a, 17180, 17280, os.environ["DBUS_SESSION_BUS_ADDRESS"], {"DBUS_SYSTEM_BUS_ADDRESS": bus_daemon()})
env_b, notes_b, conn_b = device("B", home_b, rt_b, sock_b, 17280, 17180, bus_b, {"DBUS_SYSTEM_BUS_ADDRESS": system})

cfg = os.path.join(home_a, "sinty-agent")
os.makedirs(cfg)
json.dump({"mode": "auto", "background": False}, open(os.path.join(cfg, "config.json"), "w"))
procs.append(subprocess.Popen([BIN + "/sinty-agentd"], env=env_a))
sock = os.path.join(rt_a, "sinty-agent", "mcp.sock")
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


def on_b(method, args=None, reply=None):
    return conn_b.call_sync("dev.sinty.Nearby", "/dev/sinty/Nearby", "dev.sinty.Nearby1", method, args, GLib.VariantType(reply) if reply else None, 0, 10000, None)


def notes(path):
    return [json.loads(l) for l in open(path)] if os.path.exists(path) else []


def peer():
    e, t = dev("list")
    return next((d for d in parsed(t) or [] if d.get("reachable")), None) if not e else None


b = wait(peer, 20)
check("computer A finds computer B", b is not None, dev("list"))
bid = b["id"] if b else ""
id_a = wait(lambda: next((d["id"] for d in on_b("ListDevices", None, "(aa{sv})").unpack()[0] if d.get("reachable")), None), 10)
dev("pair", id=bid)
wait(lambda: [n for n in notes(notes_b) if n["summary"].startswith("Pair with")], 10)
on_b("AcceptPair", GLib.Variant("(s)", (id_a,)))
check("the two computers are paired", wait(lambda: (parsed(dev("get", id=bid)[1]) or {}).get("paired"), 10))

e, t = tool("outputs_list")
outs = json.loads(t) if not e else []
outs = outs.get("outputs", outs) if isinstance(outs, dict) else outs
out = outs[0] if outs else {}
name = out.get("name", "HEADLESS-1")
height = out.get("height", 1080)
check("outputs_list names the screen of computer A", bool(outs), t)
can = wait(lambda: (parsed(dev("get", id=bid)[1]) or {}).get("can-share-input"), 20)
check("computer B can take the keyboard and pointer of A", can, (dev("get", id=bid), open(home_a + "/nearby.log").read()[-400:]))

landing = home_b + "/landing.jsonl"
procs.append(subprocess.Popen([sys.executable, os.path.abspath(__file__), "landing", landing], env=dict(env_b, GDK_BACKEND="wayland", GDK_DEBUG="no-portals")))
time.sleep(2)


def push():
    before = len(open(landing).readlines()) if os.path.exists(landing) else 0
    r = subprocess.run(["wlrctl", "pointer", "move", "100000", "0"], capture_output=True, text=True, env=env_a)
    for _ in range(60):
        subprocess.run(["wlrctl", "pointer", "move", "20", "0"], env=env_a)
    time.sleep(2)
    return r, [json.loads(l) for l in open(landing).readlines()[before:]] if os.path.exists(landing) else []


r, idle = push()
check("before placing, the mouse of A stops at its own edge and B stays still", r.returncode == 0 and not idle, (r.stderr, idle[:3]))

e, t = dev("place", id=bid, output=name, side="right", start=0, end=height)
check("devices place puts computer B to the right of the screen", not e, t)
ask = wait(lambda: [n for n in notes(notes_b) if "Keyboard and Pointer" in n["summary"]], 15)
check("computer B asks its person before letting the pointer in", ask, notes(notes_b))
if ask:
    conn_b.call_sync("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "dev.sinty.FakeNotifications", "Invoke", GLib.Variant("(us)", (ask[0]["id"], "accept")), None, 0, 5000, None)
trusted = wait(lambda: [l for l in open(home_b + "/system.jsonl") if '"Trust"' in l] if os.path.exists(home_b + "/system.jsonl") else None, 15)
check("the Core on B trusts the screen of A", trusted, open(home_b + "/core.log").read()[-400:])
state = wait(lambda: (parsed(dev("get", id=bid)[1]) or {}).get("input-state") in ("connected", "active") and (parsed(dev("get", id=bid)[1]) or {}).get("input-state"), 30)
check("the pointer link to computer B is up", state, (dev("get", id=bid), open(home_a + "/nearby.log").read()[-600:], open(home_b + "/core.log").read()[-600:]))

r, moved = push()
check("pushing the mouse of A past the right edge moves the pointer on B", moved, (r.stderr, open(home_b + "/core.log").read()[-600:]))
if moved:
    xs = [x["x"] for x in moved]
    check("the pointer enters B from its left side and travels right", min(xs) < moved[0]["width"] / 4 and max(xs) > min(xs), (min(xs), max(xs), len(moved)))

e, t = dev("unplace", id=bid)
check("devices unplace takes computer B away from the edge", not e and "input-output" not in (parsed(dev("get", id=bid)[1]) or {}), t)
time.sleep(2)
r, after = push()
check("once unplaced, the mouse of A stays home again", not after, after[:3])

for p in reversed(procs):
    p.terminate()
print("FAILS", len(fails))
sys.exit(1 if fails else 0)
