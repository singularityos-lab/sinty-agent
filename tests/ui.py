import base64, json, os, socket, struct, subprocess, sys, tempfile, time, zlib

BIN = sys.argv[1]
home = tempfile.mkdtemp()
rt = os.path.join(home, "run")
os.makedirs(rt, mode=0o700)
fails = []


def check(label, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + label + (" " + str(extra)[:600] if not ok else ""), flush=True)
    if not ok:
        fails.append(label)


cfg = os.path.join(home, "sinty-agent")
os.makedirs(cfg)
json.dump({"mode": "auto", "background": False}, open(os.path.join(cfg, "config.json"), "w"))
base = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_DATA_HOME=home, XDG_CACHE_HOME=home, XDG_STATE_HOME=home, XDG_RUNTIME_DIR=rt)
for k in ("DISPLAY", "WAYLAND_DISPLAY"):
    base.pop(k, None)
lablog = open(os.path.join(home, "labwc.log"), "w")
lab = subprocess.Popen([os.environ.get("LABWC", "labwc")], env=dict(base, WLR_BACKENDS="headless", WLR_RENDERER=os.environ.get("LABWC_RENDERER", "pixman"), WLR_LIBINPUT_NO_DEVICES="1", LIBSEAT_BACKEND="noop", WLR_HEADLESS_OUTPUTS="1"), stdout=lablog, stderr=lablog)
socks = []
for _ in range(50):
    socks = [x for x in os.listdir(rt) if x.startswith("wayland-") and not x.endswith(".lock")]
    if socks:
        break
    time.sleep(0.1)
check("a private headless compositor started", bool(socks))
base["WAYLAND_DISPLAY"] = socks[0] if socks else "none"

d = subprocess.Popen([BIN + "/sinty-agentd"], env=base)
sock = os.path.join(rt, "sinty-agent", "mcp.sock")
for _ in range(50):
    if os.path.exists(sock):
        break
    time.sleep(0.1)
subprocess.run([BIN + "/sinty-agent", "mode", "autopilot"], env=base, capture_output=True)
s = socket.socket(socket.AF_UNIX)
s.connect(sock)
fh = s.makefile("rw")


def call(name, /, **k):
    fh.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": k}}) + "\n")
    fh.flush()
    return json.loads(fh.readline())["result"]


def tool(name, /, **k):
    r = call(name, **k)
    return r["isError"], r["content"][0]["text"]


def pixel(x, y):
    r = call("screen_capture")
    png = next((base64.b64decode(c["data"]) for c in r["content"] if c["type"] == "image"), b"")
    if png[:4] != b"\x89PNG":
        return (0, 0, 0)
    w, h, depth, kind = struct.unpack(">IIBB", png[16:26])
    bpp = {2: 3, 6: 4}.get(kind, 4)
    i, idat = 8, b""
    while i < len(png):
        n, t = struct.unpack(">I4s", png[i:i + 8])
        if t == b"IDAT":
            idat += png[i + 8:i + 8 + n]
        i += 12 + n
    raw = zlib.decompress(idat)
    stride = w * bpp
    prev = bytearray(stride)
    for row in range(y + 1):
        f = raw[row * (stride + 1)]
        line = bytearray(raw[row * (stride + 1) + 1:(row + 1) * (stride + 1)])
        for k in range(stride):
            a = line[k - bpp] if k >= bpp else 0
            b = prev[k]
            cc = prev[k - bpp] if k >= bpp else 0
            if f == 1:
                line[k] = (line[k] + a) & 255
            elif f == 2:
                line[k] = (line[k] + b) & 255
            elif f == 3:
                line[k] = (line[k] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - cc), abs(a - cc), abs(a + b - 2 * cc)
                line[k] = (line[k] + (a if pa <= pb and pa <= pc else b if pb <= pc else cc)) & 255
        prev = line
    return tuple(prev[x * bpp:x * bpp + 3])


APP = """
import gi, sys
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
out = sys.argv[1]
def act(app):
    w = Gtk.ApplicationWindow(application=app, title="Booking form", default_width=420, default_height=260)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    name = Gtk.Entry(placeholder_text="Name")
    name.update_property([Gtk.AccessibleProperty.LABEL], ["Name"])
    seats = Gtk.SpinButton.new_with_range(1, 9, 1)
    seats.update_property([Gtk.AccessibleProperty.LABEL], ["Seats"])
    window = Gtk.CheckButton(label="Window seat")
    save = Gtk.Button(label="Book")
    def book(_):
        open(out, "a").write("booked name=%s window=%s\\n" % (name.get_text(), window.get_active()))
    save.connect("clicked", book)
    for x in (name, seats, window, save):
        box.append(x)
    w.set_child(box)
    w.present()
a = Gtk.Application(application_id="org.example.Booking")
a.connect("activate", act)
a.run([])
"""
open(os.path.join(home, "booking.py"), "w").write(APP)
out = os.path.join(home, "booking.out")
open(out, "w").close()
app = subprocess.Popen([sys.executable, os.path.join(home, "booking.py"), out], env=dict(base, GDK_BACKEND="wayland", GSK_RENDERER="cairo"), stderr=subprocess.DEVNULL)

win = None
for _ in range(60):
    e, t = tool("windows_list")
    ws = json.loads(t) if not e else []
    ws = ws.get("windows", ws) if isinstance(ws, dict) else ws
    hit = [w for w in ws if "Booking" in w.get("title", "")]
    if hit:
        win = hit[0]
        break
    time.sleep(0.25)
check("windows_list finds the application window", win is not None, t)
lit = False
for _ in range(120):
    if win and sum(pixel(win["x"] + win["width"] // 2, win["y"] + win["height"] - 10)) > 600:
        lit = True
        break
    time.sleep(0.25)
check("the window is fully on screen", lit)

nodes = []
for _ in range(40):
    e, t = tool("ui_tree", window=win["id"] if win else 0)
    if not e:
        nodes = json.loads(t)
        if any(n.get("name") == "Book" for n in nodes):
            break
    time.sleep(0.25)
check("ui_tree reads the accessibility tree of the window", bool(nodes), t)


def find(pred):
    for n in nodes:
        if pred(n):
            return n
    return None


entry = find(lambda n: "text" in n.get("role", "") and n.get("name") == "Name")
button = find(lambda n: n.get("role") == "button" and n.get("name") == "Book")
box = find(lambda n: "check" in n.get("role", "") and n.get("name") == "Window seat")
check("ui_tree names the entry, the check box and the button with their roles", entry and button and box, [(n.get("role"), n.get("name")) for n in nodes])
check("every element carries a screen position", all(n.get(k) is not None for n in (entry, button, box) if n for k in ("x", "y")), [entry, button, box])

if entry:
    e, t = tool("ui_act", ref=entry["ref"], action="set_text", text="Mirko")
    check("ui_act writes into the entry", not e, t)
if box:
    acts = box.get("actions", [])
    e, t = tool("ui_act", ref=box["ref"], action="click")
    check("ui_act ticks a check box that has no action of its own", not e, (acts, t))
if button:
    e, t = tool("ui_act", ref=button["ref"], action=(button.get("actions") or ["click"])[0])
    check("ui_act presses the button", not e, t)
end = time.time() + 5
got = ""
while time.time() < end and not got:
    got = open(out).read().strip()
    time.sleep(0.1)
check("the application received the text, the tick and the press", got == "booked name=Mirko window=True", got)

e, t = tool("ui_tree", window=win["id"] if win else 0)
after = json.loads(t) if not e else []
field = [n for n in after if n.get("name") == "Name"]
check("ui_tree reads the new text back", field and field[0].get("text") == "Mirko", field)
e, t = tool("ui_act", ref=":1.9999|/nope", action="click")
check("ui_act refuses an element that does not exist", e, t)
e, t = tool("ui_act", ref="garbage", action="click")
check("ui_act refuses a malformed ref", e, t)

app.terminate()
d.terminate()
d.wait()
lab.terminate()
lab.wait()
print("FAILS", len(fails))
sys.exit(1 if fails else 0)
