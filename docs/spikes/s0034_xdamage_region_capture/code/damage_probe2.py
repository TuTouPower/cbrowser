"""Probe v2: coordinate spaces of root damage events + child damage."""
import ctypes
import json
import select
import time

X = ctypes.CDLL("libX11.so.6")
D = ctypes.CDLL("libXdamage.so.1")


class XRectangle(ctypes.Structure):
    _fields_ = [("x", ctypes.c_short), ("y", ctypes.c_short),
                ("width", ctypes.c_ushort), ("height", ctypes.c_ushort)]


class XDamageNotifyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int), ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int), ("display", ctypes.c_void_p),
        ("drawable", ctypes.c_ulong), ("damage", ctypes.c_ulong),
        ("level", ctypes.c_int), ("more", ctypes.c_int),
        ("timestamp", ctypes.c_ulong),
        ("area", XRectangle), ("geometry", XRectangle),
    ]


class XEvent(ctypes.Union):
    _fields_ = [("damage", XDamageNotifyEvent), ("pad", ctypes.c_long * 24)]


class XImage(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
        ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
        ("bitmap_unit", ctypes.c_int), ("bitmap_bit_order", ctypes.c_int),
        ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
        ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int),
    ]


X.XOpenDisplay.restype = ctypes.c_void_p
X.XOpenDisplay.argtypes = [ctypes.c_char_p]
X.XDefaultRootWindow.restype = ctypes.c_ulong
X.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
X.XCreateSimpleWindow.restype = ctypes.c_ulong
X.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 4 + [ctypes.c_uint, ctypes.c_ulong, ctypes.c_ulong]
X.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
X.XCreateGC.restype = ctypes.c_void_p
X.XCreateGC.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint, ctypes.c_void_p]
X.XSetForeground.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
X.XFillRectangle.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
X.XFlush.argtypes = [ctypes.c_void_p]
X.XPending.restype = ctypes.c_int
X.XPending.argtypes = [ctypes.c_void_p]
X.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(XEvent)]
X.XConnectionNumber.restype = ctypes.c_int
X.XConnectionNumber.argtypes = [ctypes.c_void_p]
X.XGetImage.restype = ctypes.c_void_p
X.XGetImage.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_int]
X.XTranslateCoordinates.restype = ctypes.c_int
X.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong)]
D.XDamageQueryExtension.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
D.XDamageQueryExtension.restype = ctypes.c_int
D.XDamageCreate.restype = ctypes.c_ulong
D.XDamageCreate.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
D.XDamageSubtract.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
D.XDamageDestroy.argtypes = [ctypes.c_void_p, ctypes.c_ulong]

dpy = X.XOpenDisplay(b":99")
root = X.XDefaultRootWindow(dpy)
fd = X.XConnectionNumber(dpy)
ev_base, err_base = ctypes.c_int(), ctypes.c_int()
D.XDamageQueryExtension(dpy, ctypes.byref(ev_base), ctypes.byref(err_base))


def collect(timeout_s, limit=6):
    out = []
    deadline = time.monotonic() + timeout_s
    ev = XEvent()
    while True:
        while X.XPending(dpy) > 0:
            X.XNextEvent(dpy, ctypes.byref(ev))
            if ev.damage.type == ev_base.value and len(out) < limit:
                a, g = ev.damage.area, ev.damage.geometry
                out.append({
                    "drawable": ev.damage.drawable,
                    "area": [a.x, a.y, a.width, a.height],
                    "geometry": [g.x, g.y, g.width, g.height],
                })
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return out
        select.select([fd], [], [], min(remaining, 0.1))


def fill(win, gc, x, y, w, h, color):
    X.XSetForeground(dpy, gc, color)
    X.XFillRectangle(dpy, win, gc, x, y, w, h)
    X.XFlush(dpy)


win = X.XCreateSimpleWindow(dpy, root, 300, 300, 200, 200, 0, 0, 0)
X.XMapWindow(dpy, win)
gc = X.XCreateGC(dpy, win, 0, None)
fill(win, gc, 0, 0, 200, 200, 0x202020)
X.XSync(dpy, 0)
time.sleep(0.5)
rx, ry, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
X.XTranslateCoordinates(dpy, win, root, 0, 0, ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(child))
print(json.dumps({"check": "win_root_pos", "win": win, "root_xy": [rx.value, ry.value]}))

dmg_root = D.XDamageCreate(dpy, root, 0)
dmg_child = D.XDamageCreate(dpy, win, 0)
X.XSync(dpy, 0)
collect(0.3)
D.XDamageSubtract(dpy, dmg_root, None, None)
D.XDamageSubtract(dpy, dmg_child, None, None)
X.XSync(dpy, 0)
print(json.dumps({"check": "static_calm", "events": collect(0.5)}))

fill(win, gc, 10, 10, 50, 40, 0xFF0000)
print(json.dumps({"check": "client_draw_events", "events": collect(0.8)}))

D.XDamageSubtract(dpy, dmg_root, None, None)
D.XDamageSubtract(dpy, dmg_child, None, None)
X.XSync(dpy, 0)
collect(0.2)
fill(win, gc, 20, 20, 30, 30, 0x00FF00)
before = collect(0.5)
D.XDamageSubtract(dpy, dmg_root, None, None)
D.XDamageSubtract(dpy, dmg_child, None, None)
X.XSync(dpy, 0)
fill(win, gc, 30, 30, 20, 20, 0x0000FF)
during = collect(0.8)
print(json.dumps({"check": "redirty", "before": before, "during": during}))

img_ptr = X.XGetImage(dpy, root, rx.value, ry.value, 200, 200, 0xFFFFFFFF, 2)
img = ctypes.cast(img_ptr, ctypes.POINTER(XImage)).contents
raw = ctypes.string_at(img.data, img.bytes_per_line * img.height)
# last fill: client (30,30,20,20) blue -> inside region offset (30,30) if client sits at region origin
off = 30 * img.bytes_per_line + 30 * 4
print(json.dumps({"check": "region_readback", "bytes_per_line": img.bytes_per_line,
                    "bgra_at_30_30": list(raw[off:off + 4]), "width": img.width, "height": img.height}))
print(json.dumps({"check": "done"}))
