import json, os, socket, subprocess, sys, tempfile, time
from gi.repository import Gio, GLib

BIN, EXE, APP = sys.argv[1:4]
home = tempfile.mkdtemp()
env = dict(os.environ, XDG_DATA_HOME=home, XDG_CONFIG_HOME=home, XDG_CACHE_HOME=home, XDG_STATE_HOME=home,
           HOME=home, GDK_BACKEND="wayland", WAYLAND_DISPLAY="wayland-7", GSK_RENDERER="cairo", GIO_USE_VFS="local")
b = subprocess.Popen(["labwc"], env=dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, WLR_BACKENDS="headless", WLR_RENDERER="pixman", WLR_LIBINPUT_NO_DEVICES="1", WAYLAND_DISPLAY="", LIBSEAT_BACKEND="noop"), stdout=subprocess.DEVNULL, stderr=open(home + "/wm.log", "w"))
time.sleep(2)
for x in os.listdir(os.environ["XDG_RUNTIME_DIR"]):
    if x.startswith("wayland-") and not x.endswith(".lock"):
        env["WAYLAND_DISPLAY"] = x
if APP in ("dev.sinty.ledstudio", "dev.sinty.backups"):
    sch = home + "/schemas"
    os.makedirs(sch)
    for real in os.environ.get("SINTY_DESKTOP_SCHEMAS", "").split(":"):
        for f in os.listdir(real):
            if f.endswith(".gschema.xml"):
                open(os.path.join(sch, f), "w").write(open(os.path.join(real, f)).read())
    subprocess.run(["glib-compile-schemas", sch], check=True)
    env["GSETTINGS_SCHEMA_DIR"] = sch
    env["GSETTINGS_BACKEND"] = "keyfile"
bkdest = tempfile.mkdtemp()
if APP == "dev.sinty.backups":
    os.makedirs(home + "/glib-2.0/settings")
    open(home + "/glib-2.0/settings/keyfile", "w").write("[dev/sinty/backups]\nproviders=['userdata']\nfrequency='manual'\nstart-delay=100000\nnotify-completed=false\npause-on-battery=false\nexclusions=['.cache', 'schemas', 'run', '*.log', '*.jsonl', 'glib-2.0', 'sinty-agent']\n")
    open(home + "/backups.conf", "w").write("[Backups]\nBackend=local\nProviders=userdata;\nDestinations=*;\n")
    env["SINGULARITY_BACKUPS_CONFIG"] = home + "/backups.conf"
    os.makedirs(home + "/Documents")
    open(home + "/Documents/note.txt", "w").write("first draft\n")
    bk = subprocess.Popen([os.path.join(os.path.dirname(EXE), "singularity-backups-daemon"), "--gapplication-service"], env=env, stdout=subprocess.DEVNULL, stderr=open(home + "/daemon.log", "w"))
    time.sleep(1)
mmlog = home + "/modem.jsonl"
if APP == "dev.sinty.phone":
    env["DBUS_SYSTEM_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    mm = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_mm.py"), mmlog], env=env)
    time.sleep(1)
d = subprocess.Popen([BIN + "/sinty-agentd"], env=env)
time.sleep(1)
a = subprocess.Popen([EXE] + ([] if APP == "dev.sinty.files" else ["--gapplication-service"]), env=env, stdout=subprocess.DEVNULL, stderr=open(home + "/app.log", "w"))
time.sleep(6)
s = socket.socket(socket.AF_UNIX)
s.connect(os.environ["XDG_RUNTIME_DIR"] + "/sinty-agent/mcp.sock")
fh = s.makefile("rw")
n = 0
def req(method, params=None):
    global n
    n += 1
    fh.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params or {}}) + "\n")
    fh.flush()
    return json.loads(fh.readline())
def tool(name, /, **k):
    r = req("tools/call", {"name": name, "arguments": k})["result"]
    return r["isError"], r["content"][0]["text"]
fails = []
def check(label, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + label + (" " + str(extra)[:160] if not ok else ""), flush=True)
    if not ok:
        fails.append(label)
def invoke(intent, **k):
    return tool("app_invoke", app=APP, intent=intent, args=k)
req("initialize", {"protocolVersion": "2025-06-18"})
e, t = tool("app_intents", app=APP)
check("intents listed", not e and json.loads(t)["intents"], t + open(home + "/app.log").read()[-400:] + open(home + "/wm.log").read()[-300:])
if fails:
    sys.exit(1)

def notes():
    e, t = invoke("note_create", title="Prova", markdown="uno")
    check("create", not e and '"Prova"' in t, t)
    nid = json.loads(t)["id"]
    check("append", not invoke("note_append", id=nid, markdown="due")[0])
    e, t = invoke("note_read", id=nid)
    check("read back", not e and "uno" in t and "due" in t, t)
    e, t = invoke("note_search", query="Prova")
    check("search", not e and nid in t, t)
    check("file on disk", any("due" in open(os.path.join(r, f), errors="ignore").read() for r, _, fs in os.walk(home) for f in fs if f.endswith(".md")))

def tasks():
    e, t = invoke("task_add", text="Comprare il pane")
    check("add", not e and "pane" in t, t)
    uid = json.loads(t)["uid"]
    e, t = invoke("task_search", query="pane")
    check("search", not e and uid in t, t)
    check("complete", not invoke("task_complete", uid=uid)[0])
    time.sleep(1)
    e, t = invoke("task_list", completed=True)
    check("listed done", not e and uid in t, t)

def camera():
    e, t = invoke("camera_last")
    check("last without shots", not e and json.loads(t)["path"] == "", t)
    tool_mode("autopilot")
    e, t = invoke("camera_photo")
    check("no camera reported", e and "camera" in t, t)

def files():
    root = home + "/t"
    os.makedirs(root)
    open(root + "/a.txt", "w").write("x")
    e, t = invoke("files_list", path=root)
    check("list", not e and "a.txt" in t, t)
    check("relative refused", invoke("files_list", path="t")[0])
    check("copy", not invoke("files_copy", to=root + "/b.txt", **{"from": root + "/a.txt"})[0] and os.path.exists(root + "/b.txt"))
    check("copy never overwrites", invoke("files_copy", to=root + "/b.txt", **{"from": root + "/a.txt"})[0])
    check("move", not invoke("files_move", to=root + "/c.txt", **{"from": root + "/b.txt"})[0] and os.path.exists(root + "/c.txt"))
    check("mkdir", not invoke("files_mkdir", path=root + "/d/e")[0] and os.path.isdir(root + "/d/e"))
    check("show", not invoke("files_show", path=root)[0])

def edit():
    p = home + "/doc.txt"
    open(p, "w").write("ciao\n")
    e, t = invoke("edit_open", path=p)
    check("open", not e and "doc.txt" in t, t)
    time.sleep(2)
    e, t = invoke("edit_read")
    check("read", not e and "ciao" in t, t)
    check("insert", not invoke("edit_insert", text="scritto dal vivo ")[0])
    e, t = invoke("edit_read")
    check("insert visible", not e and "scritto dal vivo" in t, t)
    tool_mode("autopilot")
    check("save", not invoke("edit_save")[0])
    time.sleep(1)
    check("saved on disk", "scritto dal vivo" in open(p).read(), open(p).read())

def browser():
    e, t = invoke("browser_open", url="data:text/html,<title>Prova</title><p>ciao agente</p>")
    check("open", not e, t)
    tid = json.loads(t)["id"]
    time.sleep(6)
    e, t = invoke("browser_tabs")
    check("tabs", not e and tid in t, t)
    e, t = invoke("browser_read", id=tid)
    check("read", not e and "ciao agente" in t, t)
    check("focus", not invoke("browser_focus", id=tid)[0])
    check("close", not invoke("browser_close", id=tid)[0])

def write():
    e, t = invoke("write_new")
    check("new", not e, t + open(home + "/app.log").read()[-700:])
    time.sleep(1)
    check("type", not invoke("write_type", text="Prima riga\nSeconda riga")[0])
    e, t = invoke("write_read")
    check("read", not e and "Prima riga" in t and "Seconda riga" in t, t)
    tool_mode("autopilot")
    p = home + "/doc.odt"
    e, t = invoke("write_save", path=p)
    check("save", not e and os.path.getsize(p) > 0, t)

def calendar():
    e, t = invoke("calendar_add", title="Dentista", start="2026-11-05T10:00:00", end="2026-11-05T11:00:00")
    check("add", not e and "Dentista" in t, t)
    time.sleep(1)
    e, t = invoke("calendar_list", **{"from": "2026-11-01T00:00:00", "to": "2026-11-30T00:00:00"})
    check("list", not e and "Dentista" in t, t)
    check("bad date refused", invoke("calendar_list", **{"from": "x", "to": "y"})[0])
    check("show day", not invoke("calendar_show_day", date="2026-11-05T00:00:00")[0])

def passwords():
    here = os.path.dirname(os.path.abspath(__file__))
    clip = home + "/clipboard.jsonl"
    subprocess.Popen([sys.executable, here + "/fake_secrets.py"], env=env)
    subprocess.Popen([sys.executable, here + "/fake_shell.py", clip], env=env)
    time.sleep(1.5)
    conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    def owned():
        return conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                              GLib.Variant("(s)", (APP,)), GLib.VariantType("(b)"), 0, 3000, None).unpack()[0]
    deadline = time.time() + 20
    while owned() and time.time() < deadline:
        time.sleep(0.5)
    subprocess.Popen([EXE, "--gapplication-service"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while not owned() and time.time() < deadline + 10:
        time.sleep(0.3)
    time.sleep(1)
    e, t = invoke("passwords_search")
    check("search lists logins", not e and "Bank" in t and "mail.example.org" in t, t)
    check("search hides passwords", "SECRET-" not in t, t)
    bank = [p["id"] for p in json.loads(t)["passwords"] if p["title"] == "Bank"][0]
    e, t = invoke("passwords_copy", id=bank)
    check("copy answers", not e and '"copied":"password"' in t, t)
    check("copy hides the password from the model", "SECRET-" not in t and "private" not in t, t)
    time.sleep(0.5)
    got = [json.loads(l) for l in open(clip)] if os.path.exists(clip) else []
    check("the shell got the password to copy", len(got) == 1 and got[0]["text"] == "SECRET-Zq8#vL2!mN9x$Rt4pW" and got[0]["sensitive"] and got[0]["clear_after"] == 30, got)
    e, t = invoke("passwords_audit")
    check("audit finds the reused password", not e and "Example Mail" in t and "Example Shop" in t and "SECRET-" not in t, t)
    e, t = invoke("passwords_add", title="Forum", url="https://forum.example.org")
    check("add answers without the password", not e and "Forum" in t and "private" not in t, t)
    got = [json.loads(l) for l in open(clip)]
    check("the new password went to the clipboard", len(got) == 2 and len(got[1]["text"]) == 20, got)
    leaked = [os.path.join(r, f) for r, _, fs in os.walk(home) for f in fs if f != "clipboard.jsonl" and "SECRET-" in open(os.path.join(r, f), errors="ignore").read()]
    check("no password in receipts or logs", not leaked, leaked)

def phone():
    def modem():
        return [json.loads(l) for l in open(mmlog)] if os.path.exists(mmlog) else []
    def status():
        return json.loads(invoke("phone_status")[1])
    def wait(pred, secs=5):
        end = time.time() + secs
        while time.time() < end:
            v = pred()
            if v:
                return v
            time.sleep(0.2)
        return pred()
    tool_mode("autopilot")
    check("the phone sees a modem that can call", wait(lambda: status()["can_call"]), status())
    check("a bad number is refused", invoke("phone_dial", number="call mom")[0])
    e, t = invoke("phone_dial", number="+39 333 1234567")
    check("phone_dial places the call", not e and json.loads(t)["number"] == "+39 333 1234567", t)
    check("the modem was asked to call that number", [m for m in modem() if m["ev"] == "create" and m["number"] == "+39 333 1234567"] and [m for m in modem() if m["ev"] == "Start"], modem())
    live = wait(lambda: [c for c in status()["calls"] if c["state"] == "active"])
    check("the call goes active", live, status())
    e, t = invoke("phone_keys", keys="12#")
    check("phone_keys presses keys in the call", not e and [m["args"] for m in modem() if m["ev"] == "SendDtmf"] == [["1"], ["2"], ["#"]], (t, modem()))
    check("phone_keys refuses letters", invoke("phone_keys", keys="ab")[0])
    e, t = invoke("phone_mute", on=True)
    check("phone_mute mutes the microphone", not e and json.loads(t)["muted"] and [m for m in modem() if m["ev"] == "SetMute" and m["args"] == [True]], (t, modem()))
    e, t = invoke("phone_hang_up")
    check("phone_hang_up ends it", not e and [m for m in modem() if m["ev"] == "Hangup"], (t, modem()))
    check("no call is left", wait(lambda: status()["calls"] == []), status())
    hist = wait(lambda: json.loads(invoke("phone_history")[1]))
    check("phone_history shows the outgoing call", hist and hist[0]["number"] == "+39 333 1234567" and hist[0]["direction"] == "outgoing" and hist[0]["answered"], hist)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    ring = lambda n: bus.call_sync("org.freedesktop.ModemManager1", "/org/freedesktop/ModemManager1/Modem/0", "dev.sinty.FakeModem", "Ring", GLib.Variant("(s)", (n,)), GLib.VariantType("(o)"), 0, 5000, None).unpack()[0]
    ring("+39 02 555 0101")
    check("an incoming call shows as ringing", wait(lambda: [c for c in status()["calls"] if c["state"] == "ringing_in" and c["incoming"]]), status())
    e, t = invoke("phone_answer")
    check("phone_answer picks it up", not e and json.loads(t)["state"] == "active" and [m for m in modem() if m["ev"] == "Accept"], (t, modem()))
    check("answering twice is refused", invoke("phone_answer")[0])
    invoke("phone_hang_up")
    p = ring("+39 06 777 8888")
    wait(lambda: status()["calls"])
    bus.call_sync("org.freedesktop.ModemManager1", "/org/freedesktop/ModemManager1/Modem/0", "dev.sinty.FakeModem", "RemoteHangup", GLib.Variant("(o)", (p,)), None, 0, 5000, None)
    missed = wait(lambda: json.loads(invoke("phone_history", missed=True)[1]))
    check("phone_history lists the missed call", missed and missed[0]["number"] == "+39 06 777 8888" and missed[0]["missed"], missed)
    check("phone_history filters by number", [x["number"] for x in json.loads(invoke("phone_history", number="0255")[1])] == ["+39 02 555 0101"])
    check("hanging up with no call fails", invoke("phone_hang_up")[0])
    e, t = invoke("phone_prepare", number="+39 333 0000000")
    check("phone_prepare opens the keypad with the number", not e, t)

def ledstudio():
    def scenes():
        return json.loads(invoke("led_scenes")[1])
    def stored(key):
        kf = os.path.join(home, "glib-2.0", "settings", "keyfile")
        for l in open(kf) if os.path.exists(kf) else []:
            if l.startswith(key + "="):
                return l.split("=", 1)[1].strip().strip("'")
        return None
    s0 = scenes()
    check("led_scenes shows the matrix and the built-in scenes", s0["matrix"]["scene"] == "clock" and "clock" in s0["builtin"] and s0["saved"] == [], s0)
    check("empty text is refused", invoke("led_show_text", text="  ")[0])
    e, t = invoke("led_show_text", text="Ciao {time}", scroll="always", brightness=5)
    r = json.loads(t) if not e else {}
    check("led_show_text saves a scene and shows it", not e and r["scene"] == "custom:ciao-time" and r["previous_scene"] == "clock" and r["enabled"], t)
    f = os.path.join(home, "sinty", "led-scenes", "ciao-time.json")
    scene = json.load(open(f)) if os.path.exists(f) else {}
    layer = (scene.get("layers") or [{}])[0]
    check("the scene file holds the text, the scroll and the level", layer.get("text") == "Ciao {time}" and layer.get("scroll") == "always" and layer.get("level") == 5, scene)
    check("the matrix setting is written for the desktop to read", stored("led-matrix-scene") == "custom:ciao-time", open(os.path.join(home, "glib-2.0", "settings", "keyfile")).read() if os.path.exists(os.path.join(home, "glib-2.0", "settings", "keyfile")) else "no keyfile")
    check("the saved scene is listed", "custom:ciao-time" in scenes()["saved"])
    e, t = invoke("led_use", scene="battery")
    check("led_use switches to a built-in scene and says what it replaced", not e and json.loads(t)["scene"] == "battery" and json.loads(t)["previous_scene"] == "custom:ciao-time", t)
    check("led_use takes a saved scene by name", not invoke("led_use", scene="ciao-time")[0] and scenes()["matrix"]["scene"] == "custom:ciao-time")
    check("led_use refuses an unknown scene", invoke("led_use", scene="fireworks")[0])
    e, t = invoke("led_matrix", enabled=False, brightness=9)
    check("led_matrix turns it off and caps the brightness", not e and json.loads(t)["enabled"] is False and json.loads(t)["brightness"] == 7, t)
    check("led_matrix needs something to change", invoke("led_matrix")[0])

def backups():
    def call(intent, **k):
        e, t = invoke(intent, **k)
        return e, (json.loads(t) if not e else t)
    def idle():
        end = time.time() + 60
        while time.time() < end:
            e, st = call("backups_status")
            if not e and st["state"] not in ("running", "restoring"):
                return st
            time.sleep(0.5)
        return st
    tool_mode("autopilot")
    e, st = call("backups_status")
    check("backups_status says there is no destination yet", not e and st["configured"] is False, st)
    check("backing up with no destination is refused with the reason", invoke("backups_back_up_now")[0])
    e, ds = call("backups_destinations")
    check("backups_destinations answers", not e and isinstance(ds, list), ds)
    check("a destination kind other than disk or folder is refused", invoke("backups_set_destination", kind="cloud", target=bkdest)[0])
    e, r = call("backups_set_destination", kind="folder", target=bkdest, name="Test drive")
    check("backups_set_destination picks the folder", not e and call("backups_status")[1]["destination"] == "Test drive", (r, open(home + "/daemon.log").read()[-400:]))
    check("it says the first backup started on its own", not e and "first one" in r.get("note", ""), (r.get("snapshots"), r.get("note")))
    def count(n):
        end = time.time() + 60
        while time.time() < end:
            e, sn = call("backups_list")
            if not e and len(sn) >= n and idle():
                return e, sn
            time.sleep(0.5)
        return call("backups_list")
    st = idle()
    e, snaps = count(1)
    check("the backup finishes and is listed", not e and len(snaps) == 1 and snaps[0]["files"] >= 1 and "when" in snaps[0], (snaps, st.get("state"), st.get("last_error"), open(home + "/daemon.log").read()[-400:]))
    first = snaps[0]["id"] if snaps else ""
    open(home + "/Documents/note.txt", "w").write("second draft\n")
    time.sleep(1.1)
    e, r = call("backups_back_up_now")
    check("backups_back_up_now starts a backup", not e and not r.get("already_running"), r)
    e, snaps = count(2)
    check("a second backup is kept", not e and len(snaps) == 2, snaps)
    e, v = call("backups_versions", path="~/Documents/note.txt")
    check("backups_versions finds both versions of the file", not e and len(v) == 2, v)
    e, ls = call("backups_browse", path=home + "/Documents")
    check("backups_browse lists the folder as it was", not e and [x["name"] for x in ls] == ["note.txt"], ls)
    check("backups_browse refuses an unknown backup", invoke("backups_browse", snapshot="nope")[0])
    e, r = call("backups_restore", snapshot=first, paths=["Documents/note.txt"], if_exists="replace")
    check("backups_restore with replace brings the old version back in place", not e and open(home + "/Documents/note.txt").read() == "first draft\n", (r, open(home + "/Documents/note.txt").read()))
    e, r = call("backups_restore", paths=["Documents/note.txt"])
    copies = sorted(os.listdir(home + "/Documents"))
    check("backups_restore keeps both by default", not e and len(copies) == 2 and open(home + "/Documents/note.txt").read() == "first draft\n", (r, copies))
    check("backups_restore needs paths", invoke("backups_restore", paths=[])[0])
    check("backups_restore refuses a bad conflict choice", invoke("backups_restore", paths=["Documents/note.txt"], if_exists="merge")[0])
    e, r = call("backups_verify")
    check("backups_verify checks the latest backup", not e and r.get("snapshot") == snaps[-1]["id"], r)
    check("backups_cancel with nothing running is refused", invoke("backups_cancel")[0])
    check("backups_delete refuses latest instead of an id", invoke("backups_delete", snapshot="latest")[0])
    e, left = call("backups_delete", snapshot=first)
    check("backups_delete removes that backup only", not e and [x["id"] for x in left] == [snaps[-1]["id"]], left)

def tool_mode(m):
    subprocess.run([BIN + "/sinty-agent", "mode", m], capture_output=True, timeout=10)

{"dev.sinty.notes": notes, "dev.sinty.tasks": tasks, "dev.sinty.camera": camera, "dev.sinty.files": files, "dev.sinty.edit": edit, "dev.sinty.browser": browser, "dev.sinty.write": write, "dev.sinty.calendar": calendar, "dev.sinty.passwords": passwords, "dev.sinty.phone": phone, "dev.sinty.ledstudio": ledstudio, "dev.sinty.backups": backups}[APP]()
check("context", not tool("app_context", app=APP)[0])
check("unknown intent fails", invoke("nope")[0])
tool_mode("plan")
w = {"dev.sinty.notes": "note_create", "dev.sinty.tasks": "task_add", "dev.sinty.files": "files_mkdir", "dev.sinty.edit": "edit_insert", "dev.sinty.browser": "browser_open", "dev.sinty.write": "write_type", "dev.sinty.calendar": "calendar_add", "dev.sinty.phone": "phone_dial", "dev.sinty.ledstudio": "led_show_text", "dev.sinty.backups": "backups_back_up_now"}.get(APP)
check("plan refuses writes", w is None or invoke(w, title="x", text="x", path="/nonexistent/x", number="+39 333 1234567")[0])
try:
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    path = "/" + APP.replace(".", "/").replace("-", "_")
    bus.call_sync(APP, path, "dev.sinty.AppAgent1", "ListIntents", None, GLib.VariantType("(s)"), 0, 5000, None)
    check("stranger refused", False)
except GLib.Error as x:
    check("stranger refused", "AccessDenied" in x.message or "only the system agent" in x.message, x.message)
for p in (a, d, b) + ((mm,) if APP == "dev.sinty.phone" else ()) + ((bk,) if APP == "dev.sinty.backups" else ()):
    p.terminate()
print("app=%d" % len(fails))
sys.exit(1 if fails else 0)
