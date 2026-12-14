"""XDamage extension probe for t0390 (runs inside the zygote container
against Xvfb :99). Verifies: extension presence/version, root-damage
coverage of child-window draws, subtract clearing, re-dirty during a
simulated read (subtract-before-read ordering), unmap/remap damage,
and sub-rectangle XGetImage read-back."""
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
    _fields_ = [
        ("damage", XDamageNotifyEvent),
        ("pad", ctypes.c_long * 24),
    ]


X.XOpenDisplay.restype = ctypes.c_void_p
X.XOpenDisplay.argtypes = [ctypes.c_char_p]
X.XDefaultRootWindow.restype = ctypes.c_ulong
X.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
X.XCreateSimpleWindow.restype = ctypes.c_ulong
X.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 4 + [ctypes.c_uint, ctypes.c_ulong, ctypes.c_ulong]
X.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
X.XUnmapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
X.XCreateGC.restype = ctypes.c_void_p
X.XCreateGC.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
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
D.XDamageQueryExtension.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
D.XDamageQueryExtension.restype = ctypes.c_int
D.XDamageQueryVersion.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
D.XDamageQueryVersion.restype = ctypes.c_int
D.XDamageCreate.restype = ctypes.c_ulong
D.XDamageCreate.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
D.XDamageSubtract.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
D.XDamageDestroy.argtypes = [ctypes.c_void_p, ctypes.c_ulong]

dpy = X.XOpenDisplay(b":99")
root = X.XDefaultRootWindow(dpy)
fd = X.XConnectionNumber(dpy)

ev_base, err_base = ctypes.c_int(), ctypes.c_int()
has_ext = bool(D.XDamageQueryExtension(dpy, ctypes.byref(ev_base), ctypes.byref(err_base)))
maj, mnr = ctypes.c_int(), ctypes.c_int()
ver_ok = bool(D.XDamageQueryVersion(dpy, ctypes.byref(maj), ctypes.byref(mnr))) if has_ext else False
print(json.dumps({"check": "query_extension", "has": has_ext, "event_base": ev_base.value, "version": [maj.value, mnr.value]}))

RAW, DELTA = 0, 1


def collect(timeout_s: float):
    """Collect damage areas until timeout of inactivity window elapses."""
    areas = []
    deadline = time.monotonic() + timeout_s
    ev = XEvent()
    while True:
        while X.XPending(dpy) > 0:
            X.XNextEvent(dpy, ctypes.byref(ev))
            if ev.damage.type == ev_base.value:
                a = ev.damage.area
                areas.append([a.x, a.y, a.width, a.height])
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return areas
        r, _, _ = select.select([fd], [], [], min(remaining, 0.1))
        if not r and not X.XPending(dpy):
            # one grace pass already done via loop timing; keep waiting full window
            continue


def fill(win, gc, x, y, w, h, color):
    X.XSetForeground(dpy, gc, color)
    X.XFillRectangle(dpy, win, gc, x, y, w, h)
    X.XFlush(dpy)


win = X.XCreateSimpleWindow(dpy, root, 300, 300, 200, 200, 0, 0, 0)
X.XMapWindow(dpy, win)
gc = X.XCreateGC(dpy, win, 0, None)
fill(win, gc, 0, 0, 200, 200, 0x202020)
X.XSync(dpy, 0)

damage = D.XDamageCreate(dpy, root, RAW)
X.XSync(dpy, 0)
collect(0.2)  # discard initial map damage

D.XDamageSubtract(dpy, damage, None, None)
X.XSync(dpy, 0)
initial = collect(0.4)
print(json.dumps({"check": "static_after_subtract", "events": initial}))

fill(win, gc, 10, 10, 50, 40, 0xFF0000)
child_draw = collect(1.0)
print(json.dumps({"check": "child_draw_on_root_damage", "events": child_draw}))

D.XDamageSubtract(dpy, damage, None, None)
X.XSync(dpy, 0)
collect(0.2)
fill(win, gc, 20, 20, 30, 30, 0x00FF00)
before_read = collect(0.5)
D.XDamageSubtract(dpy, damage, None, None)  # subtract BEFORE simulated read
X.XSync(dpy, 0)
fill(win, gc, 30, 30, 20, 20, 0x0000FF)  # re-dirty during read
during_read = collect(0.8)
print(json.dumps({"check": "redirty_during_read", "before": before_read, "during": during_read}))

X.XUnmapWindow(dpy, win)
X.XSync(dpy, 0)
unmap_events = collect(0.6)
X.XMapWindow(dpy, win)
X.XSync(dpy, 0)
remap_events = collect(0.6)
print(json.dumps({"check": "unmap_remap", "unmap": unmap_events, "remap": remap_events}))

# Region read-back of root sub-rect at the last blue fill (330,330 root coords).
class XImage(ctypes.Structure):
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int),
                ("format", ctypes.c_int), ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int),
                ("bitmap_unit", ctypes.c_int), ("bitmap_bit_per_pixel", ctypes.c_int),
                ("bits_per_pixel", ctypes.c_int), ("bytes_per_line", ctypes.c_int)]

img_ptr = X.XGetImage(dpy, root, 300, 300, 200, 200, 0xFFFFFFFF, 2)
img = ctypes.cast(img_ptr, ctypes.POINTER(XImage)).contents
raw = ctypes.string_at(img.data, img.bytes_per_line * img.height)
# pixel (30,30) inside region == last blue fill (B=255,G=0,R=0 in BGRA)
off = 30 * img.bytes_per_line + 30 * 4
px = list(raw[off:off + 4])
print(json.dumps({"check": "region_readback", "bgra_at_30_30": px, "bytes_per_line": img.bytes_per_line}))
D.XDamageDestroy(dpy, damage)
print(json.dumps({"check": "done"}))
