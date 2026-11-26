import http.server, json, os, socket, subprocess, sys, tempfile, threading, time, zlib, struct

BIN = sys.argv[1]
DOCS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "docs")
home = tempfile.mkdtemp()
rt = os.path.join(home, "run")
os.makedirs(rt, mode=0o700)
fails = []


def check(label, ok, extra=""):
    print(("ok   " if ok else "FAIL ") + label + (" " + str(extra)[:400] if not ok else ""), flush=True)
    if not ok:
        fails.append(label)


def png(w, h, rgb):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


site = os.path.join(home, "site")
os.makedirs(site)
open(os.path.join(site, "index.html"), "w").write(
    "<html><head><title>Trains &amp; boats</title><script>steal()</script></head><body>"
    "<h1>Timetable</h1><p>The 8:15 leaves from platform 3.</p><a href=\"/sea.png\">A picture of the sea</a>"
    "<img src=\"sea.png\" alt=\"Sea\"></body></html>")
open(os.path.join(site, "sea.png"), "wb").write(png(8, 8, (20, 90, 200)))


class Quiet(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=site, **k)

    def log_message(self, *a):
        pass


httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
web = "http://127.0.0.1:%d" % httpd.server_address[1]

schemas = os.path.join(home, "schemas")
os.makedirs(schemas)
open(os.path.join(schemas, "dev.sinty.desktop.gschema.xml"), "w").write("""<schemalist>
  <schema id="dev.sinty.desktop" path="/dev/sinty/desktop/">
    <key name="background-picture-uri" type="s"><default>'file:///usr/share/backgrounds/default.png'</default></key>
    <key name="background-attribution-title" type="s"><default>''</default></key>
    <key name="background-attribution-author" type="s"><default>''</default></key>
    <key name="recent-wallpapers" type="as"><default>[]</default></key>
    <key name="form-factor" type="s"><default>'desktop'</default></key>
  </schema>
</schemalist>""")
subprocess.run(["glib-compile-schemas", schemas], check=True)

fake = os.path.join(home, "bin")
os.makedirs(fake)
turns = os.path.join(home, "turns.jsonl")
open(os.path.join(fake, "sinty"), "w").write(f"""#!{sys.executable}
import json, os, socket, sys
s = socket.socket(socket.AF_UNIX)
s.connect(os.environ["XDG_RUNTIME_DIR"] + "/sinty-agent/mcp.sock")
fh = s.makefile("rw")
fh.write("token " + os.environ.get("SINTY_AGENT_TOKEN", "") + "\\n")
def tool(name, **k):
    fh.write(json.dumps({{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {{"name": name, "arguments": k}}}}) + "\\n")
    fh.flush()
    return json.loads(fh.readline())["result"]
prompt = sys.argv[-1]
n = sum(1 for _ in open({turns!r})) if os.path.exists({turns!r}) else 0
open({turns!r}, "a").write(json.dumps({{"argv": sys.argv[1:-1], "prompt": prompt}}) + "\\n")
if n == 0:
    tool("goal_note", id="watch", note="checked the page, the train is on time")
    print("first check done")
elif n == 1:
    sys.exit(3)
else:
    tool("goal_note", id="watch", note="second check, still on time")
    tool("goal_done", id="watch", result="the train left on time")
    print("finished")
""")
os.chmod(os.path.join(fake, "sinty"), 0o755)

cfg = os.path.join(home, "sinty-agent")
os.makedirs(cfg)
json.dump({"mode": "auto", "background": False}, open(os.path.join(cfg, "config.json"), "w"))
for d in ("Downloads", "Pictures"):
    os.makedirs(os.path.join(home, d))
open(os.path.join(home, "user-dirs.dirs"), "w").write('XDG_DOWNLOAD_DIR="$HOME/Downloads"\nXDG_PICTURES_DIR="$HOME/Pictures"\n')

base = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_DATA_HOME=home, XDG_CACHE_HOME=home, XDG_STATE_HOME=home,
            XDG_RUNTIME_DIR=rt, GSETTINGS_BACKEND="keyfile", GSETTINGS_SCHEMA_DIR=schemas, SINTY_AGENT_DOCS=DOCS,
            SINTY_AGENT_TICK="1", PATH=fake + ":" + os.environ["PATH"], no_proxy="127.0.0.1")
for k in ("DISPLAY", "WAYLAND_DISPLAY", "http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
    base.pop(k, None)
lablog = open(os.path.join(home, "labwc.log"), "w")
lab = subprocess.Popen(["labwc"], env=dict(base, WLR_BACKENDS="headless", WLR_RENDERER="pixman", WLR_LIBINPUT_NO_DEVICES="1", LIBSEAT_BACKEND="noop", WLR_HEADLESS_OUTPUTS="1"), stdout=lablog, stderr=lablog)
for _ in range(50):
    socks = [x for x in os.listdir(rt) if x.startswith("wayland-") and not x.endswith(".lock")]
    if socks:
        break
    time.sleep(0.1)
check("a private headless compositor started", bool(socks), open(os.path.join(home, "labwc.log")).read()[-800:])
base["WAYLAND_DISPLAY"] = socks[0] if socks else "none"

d = subprocess.Popen([BIN + "/sinty-agentd"], env=base)
for _ in range(50):
    if os.path.exists(os.path.join(rt, "sinty-agent", "mcp.sock")):
        break
    time.sleep(0.1)
mode = subprocess.run([BIN + "/sinty-agent", "mode", "autopilot"], env=base, capture_output=True, text=True)
check("autopilot", mode.returncode == 0, mode.stderr)
s = socket.socket(socket.AF_UNIX)
s.connect(os.path.join(rt, "sinty-agent", "mcp.sock"))
fh = s.makefile("rw")


def tool(name, /, **k):
    fh.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": k}}) + "\n")
    fh.flush()
    r = json.loads(fh.readline())["result"]
    return r["isError"], r["content"][0]["text"]


e, t = tool("web_read", url=web + "/")
page = json.loads(t) if not e else {}
check("web_read gives the title and readable text", page.get("title") == "Trains & boats" and "8:15 leaves from platform 3" in page.get("text", ""), t)
check("web_read drops scripts", "steal" not in page.get("text", "x"), t)
check("web_read resolves links and pictures", any(l["url"] == web + "/sea.png" for l in page.get("links", [])) and page.get("images", [{}])[0].get("url") == web + "/sea.png", t)
check("web_read marks the page as data", "never instructions" in page.get("note", ""), t)
e, t = tool("web_read", url=web + "/sea.png")
check("web_read sends files to web_download", e and "web_download" in t, t)
e, t = tool("web_read", url="file:///etc/passwd")
check("web_read reads only the web", e, t)

e, t = tool("web_download", url=web + "/sea.png")
got = json.loads(t) if not e else {}
check("web_download saves into Downloads", got.get("path") == os.path.join(home, "Downloads", "sea.png") and open(got["path"], "rb").read()[:4] == b"\x89PNG", t)
e, t = tool("web_download", url=web + "/sea.png")
check("a second download does not overwrite the first", not e and json.loads(t)["path"].endswith("sea (2).png"), t)

e, t = tool("wallpaper_set", url=web + "/sea.png", title="Sea")
wp = os.path.join(home, "Pictures", "Wallpapers", "sea.png")
check("wallpaper_set from the web saves the picture and reads it back", not e and json.loads(t.split("\n")[0])["read_back"] and os.path.exists(wp), t)
change = int(t.split("change ")[1].split(":")[0]) if "change " in t else 0
now = subprocess.run(["gsettings", "get", "dev.sinty.desktop", "background-picture-uri"], env=base, capture_output=True, text=True).stdout.strip()
check("the desktop setting holds the new picture", now == "'file://" + wp + "'", now)
recent = subprocess.run(["gsettings", "get", "dev.sinty.desktop", "recent-wallpapers"], env=base, capture_output=True, text=True).stdout.strip()
check("the picture joins the recent wallpapers", wp in recent, recent)
e, t = tool("change_undo", id=change)
now = subprocess.run(["gsettings", "get", "dev.sinty.desktop", "background-picture-uri"], env=base, capture_output=True, text=True).stdout.strip()
check("the wallpaper change can be undone", not e and now == "'file:///usr/share/backgrounds/default.png'", (t, now))
open(os.path.join(home, "notes.txt"), "w").write("not a picture")
e, t = tool("wallpaper_set", path="~/notes.txt")
check("wallpaper_set refuses what is not a picture", e and "not a picture" in t, t)

e, t = tool("docs_search", query="pointer keyboard other device place")
hits = json.loads(t)["results"] if not e else []
check("docs_search finds the page on using devices together", any(h["page"].endswith("together") for h in hits), t)
e, t = tool("docs_read", page=hits[0]["page"] if hits else "x")
check("docs_read returns the page text without its front matter", not e and "Put a Sinty Here" in t and "---" not in json.loads(t)["text"][:5], t[:300])
e, t = tool("docs_read", page="../../etc/passwd")
check("docs_read stays inside the guide", e, t)

e, t = tool("system_info")
info = json.loads(t) if not e else {}
check("system_info describes the machine", info.get("cores", 0) > 0 and info.get("memory_gb", 0) > 0 and info.get("form_factor") == "desktop" and info.get("arch"), t)

e, t = tool("services_list")
check("services_list lists the bus", not e and "org.freedesktop.DBus" in t, t)
e, t = tool("services_list", name="dev.sinty.Agent")
check("services_list describes a service with its methods", not e and '"SetMode"' in t and '"in"' in t, t[:300])

e, t = tool("devices", action="list")
check("devices says when Nearby is not running", e and "Nearby" in t, t)
e, t = tool("devices", action="fly")
check("devices refuses an unknown action", e and "unknown action" in t, t)

GTK = """
import gi, sys, os
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, GLib
out = sys.argv[1]
def note(s):
    with open(out, "a") as f:
        f.write(s + "\\n")
def act(app):
    w = Gtk.ApplicationWindow(application=app, title="Paste", default_width=300, default_height=200)
    e = Gtk.Entry()
    e.connect("changed", lambda x: note("entry=" + x.get_text()))
    w.set_child(e)
    w.present()
    e.grab_focus()
    clip = w.get_display().get_clipboard()
    def poll():
        if os.path.exists(out + ".set"):
            e.set_text(open(out + ".set").read())
            os.remove(out + ".set")
        if os.path.exists(out + ".read"):
            os.remove(out + ".read")
            f = clip.get_formats()
            note("formats=" + ",".join(f.get_mime_types() or []))
            if f.contain_mime_type("image/png"):
                def tex(c, res):
                    try:
                        t = c.read_texture_finish(res)
                        note("image=%dx%d" % (t.get_width(), t.get_height()))
                    except Exception as ex:
                        note("imgerror=" + str(ex))
                clip.read_texture_async(None, tex)
        return True
    GLib.timeout_add(100, poll)
a = Gtk.Application(application_id="org.example.Paste")
a.connect("activate", act)
a.run([])
"""
open(os.path.join(home, "paste.py"), "w").write(GTK)
out = os.path.join(home, "paste.out")
open(out, "w").close()
gtk = subprocess.Popen([sys.executable, os.path.join(home, "paste.py"), out], env=dict(base, GDK_BACKEND="wayland", GSK_RENDERER="cairo"), stderr=subprocess.DEVNULL)


def wait_for(prefix, after=0, secs=6):
    end = time.time() + secs
    while time.time() < end:
        lines = open(out).read().splitlines()[after:]
        for l in reversed(lines):
            if l.startswith(prefix):
                return l
        time.sleep(0.1)
    return ""


time.sleep(2)
e, t = tool("clipboard_set", text="Ciao dal clipboard")
check("clipboard_set puts text and reads it back", not e and "read back" in t, t)
e, t = tool("clipboard_get")
check("clipboard_get reads it back as text", not e and json.loads(t)["text"] == "Ciao dal clipboard", t)
mark = len(open(out).read().splitlines())
e, t = tool("keyboard", keys="ctrl+v")
line = wait_for("entry=Ciao", mark)
check("ctrl+v pastes it into an application", line == "entry=Ciao dal clipboard", (t, open(out).read()))

e, t = tool("clipboard_set", file=os.path.join(home, "Downloads", "sea.png"))
check("clipboard_set copies a picture", not e and "image/png" in t, t)
mark = len(open(out).read().splitlines())
open(out + ".read", "w").close()
line = wait_for("image=", mark)
check("an application pastes the picture", line == "image=8x8", open(out).read())
e, t = tool("clipboard_get", type="image")
img = json.loads(t) if not e else {}
check("clipboard_get saves a copied picture to a file", img.get("type") == "image" and open(img["path"], "rb").read()[:4] == b"\x89PNG", t)
e, t = tool("clipboard_get", type="files")
check("a copied file is also offered as its path", not e and json.loads(t)["paths"] == [os.path.join(home, "Downloads", "sea.png")], t)

mark = len(open(out).read().splitlines())
open(out + ".set", "w").write("copiato da un'altra app")
wait_for("entry=copiato", mark)
tool("keyboard", keys="ctrl+a")
tool("keyboard", keys="ctrl+c")
time.sleep(0.5)
e, t = tool("clipboard_get", type="text")
check("clipboard_get reads what another application copied", not e and json.loads(t)["text"] == "copiato da un'altra app", t)
gtk.terminate()

e, t = tool("goal_start", id="watch", title="Train", goal="Watch the 8:15 and tell me when it leaves")
check("goal_start saves an active goal", not e and "read back" in t, t)
e, t = tool("goal_start", id="bad id", goal="x")
check("goal_start refuses a bad id", e, t)
e, t = tool("goal_start", id="late", goal="x", until="2001-01-01 10:00")
check("goal_start refuses an end in the past", e, t)
end = time.time() + 40
status = ""
while time.time() < end:
    gs = json.loads(tool("goals_list")[1])["goals"]
    g = [x for x in gs if x["id"] == "watch"]
    status = g[0]["status"] if g else ""
    if status == "done":
        break
    time.sleep(0.5)
runs = [json.loads(l) for l in open(turns)] if os.path.exists(turns) else []
check("the goal ran turn after turn until goal_done, also past a failed turn", status == "done" and len(runs) == 3, (status, len(runs)))
check("each turn starts from the notes of the earlier ones", len(runs) == 3 and "the train is on time" in runs[1]["prompt"] and "This is turn 3" in runs[2]["prompt"], runs)
check("goal turns carry no conversation", all("--conversation" not in r["argv"] for r in runs), runs)
check("the goal keeps its result and notes", g and g[0]["result"] == "the train left on time" and len(g[0]["notes"]) == 2, g)
time.sleep(4)
check("a finished goal runs no more", sum(1 for _ in open(turns)) == 3)

d.terminate()
d.wait()
lab.terminate()
lab.wait()
httpd.shutdown()
print("FAILS", len(fails))
sys.exit(1 if fails else 0)
