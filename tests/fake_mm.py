import json, sys
from gi.repository import Gio, GLib

LOG = sys.argv[1]
NAME = "org.freedesktop.ModemManager1"
ROOT = "/org/freedesktop/ModemManager1"
MODEM = ROOT + "/Modem/0"
XML = """<node>
<interface name="org.freedesktop.DBus.ObjectManager">
  <method name="GetManagedObjects"><arg type="a{oa{sa{sv}}}" direction="out"/></method>
</interface>
<interface name="org.freedesktop.ModemManager1.Modem.Voice">
  <method name="CreateCall"><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
  <signal name="CallAdded"><arg type="o"/></signal>
</interface>
<interface name="org.freedesktop.ModemManager1.Call">
  <property name="Number" type="s" access="read"/>
  <property name="Direction" type="i" access="read"/>
  <property name="State" type="i" access="read"/>
  <method name="Start"/><method name="Accept"/><method name="Hangup"/>
  <method name="SendDtmf"><arg type="s" direction="in"/></method>
  <signal name="StateChanged"><arg type="i"/><arg type="i"/><arg type="u"/></signal>
</interface>
<interface name="dev.sinty.Modem1.Call">
  <property name="Muted" type="b" access="read"/>
  <method name="SetMute"><arg type="b" direction="in"/></method>
</interface>
<interface name="dev.sinty.FakeModem">
  <method name="Ring"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
  <method name="RemoteHangup"><arg type="o" direction="in"/></method>
</interface>
</node>"""
info = Gio.DBusNodeInfo.new_for_xml(XML)
calls = {}
regs = []
conn = None


def log(**k):
    open(LOG, "a").write(json.dumps(k) + "\n")


def set_state(path, new):
    old = calls[path]["state"]
    calls[path]["state"] = new
    conn.emit_signal(None, path, "org.freedesktop.ModemManager1.Call", "StateChanged", GLib.Variant("(iiu)", (old, new, 0)))


def add_call(number, direction, state):
    path = ROOT + "/Call/%d" % (len(calls) + 1)
    calls[path] = {"number": number, "direction": direction, "state": state, "muted": False}
    for iface in ("org.freedesktop.ModemManager1.Call", "dev.sinty.Modem1.Call"):
        regs.append(conn.register_object(path, info.lookup_interface(iface), on_call, on_prop, None))
    return path


def on_root(c, sender, path, iface, method, params, inv):
    if method == "GetManagedObjects":
        inv.return_value(GLib.Variant("(a{oa{sa{sv}}})", ({MODEM: {"org.freedesktop.ModemManager1.Modem.Voice": {}}},)))


def on_modem(c, sender, path, iface, method, params, inv):
    if method == "CreateCall":
        number = params.unpack()[0].get("number", "")
        p = add_call(number, 2, 0)
        log(ev="create", number=number, call=p)
        inv.return_value(GLib.Variant("(o)", (p,)))
    elif method == "Ring":
        p = add_call(params.unpack()[0], 1, 3)
        conn.emit_signal(None, MODEM, "org.freedesktop.ModemManager1.Modem.Voice", "CallAdded", GLib.Variant("(o)", (p,)))
        log(ev="ring", call=p)
        inv.return_value(GLib.Variant("(o)", (p,)))
    elif method == "RemoteHangup":
        p = params.unpack()[0]
        set_state(p, 7)
        log(ev="remote_hangup", call=p)
        inv.return_value(None)


def on_prop(c, sender, path, iface, prop):
    call = calls[path]
    return {"Number": GLib.Variant("s", call["number"]), "Direction": GLib.Variant("i", call["direction"]), "State": GLib.Variant("i", call["state"]), "Muted": GLib.Variant("b", call["muted"])}[prop]


def on_call(c, sender, path, iface, method, params, inv):
    call = calls[path]
    log(ev=method, call=path, args=list(params.unpack()) if params else [])
    if method == "Start":
        set_state(path, 1)
        GLib.timeout_add(200, lambda: set_state(path, 4) and False)
    elif method == "Accept":
        set_state(path, 4)
    elif method == "Hangup":
        set_state(path, 7)
    elif method == "SetMute":
        call["muted"] = params.unpack()[0]
    inv.return_value(None)


def acquired(c, name):
    global conn
    conn = c
    regs.append(c.register_object(ROOT, info.lookup_interface("org.freedesktop.DBus.ObjectManager"), on_root, None, None))
    for iface in ("org.freedesktop.ModemManager1.Modem.Voice", "dev.sinty.FakeModem"):
        regs.append(c.register_object(MODEM, info.lookup_interface(iface), on_modem, None, None))
    log(ev="ready")


Gio.bus_own_name(Gio.BusType.SESSION, NAME, 0, acquired, None, None)
GLib.MainLoop().run()
