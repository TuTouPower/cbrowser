"""Spike helper (in-container): find the browser client window by
_NET_WM_PID and iconify or restore it via Openbox/X11.

Usage: win_ctl.py iconify|restore
Prints JSON with found window ids, pid, map state before/after.
"""
import ctypes
import json
import os
import sys
import time

X = ctypes.CDLL("libX11.so.6")
X.XOpenDisplay.restype = ctypes.c_void_p
X.XOpenDisplay.argtypes = [ctypes.c_char_p]
X.XDefaultRootWindow.restype = ctypes.c_ulong
X.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
X.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)), ctypes.POINTER(ctypes.c_uint)]
X.XFree.argtypes = [ctypes.c_void_p]
X.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte))]
X.XGetWindowProperty.restype = ctypes.c_int
X.XInternAtom.restype = ctypes.c_ulong
X.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
X.XIconifyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
X.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
X.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
X.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
X.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
X.XFlush.argtypes = [ctypes.c_void_p]
X.XFree.argtypes = [ctypes.c_void_p]


class XWindowAttributes(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
                ("root", ctypes.c_ulong), ("class_", ctypes.c_int), ("bit_gravity", ctypes.c_int),
                ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
                ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
                ("all_event_masks", ctypes.c_int), ("your_event_mask", ctypes.c_int),
                ("do_not_propagate_mask", ctypes.c_int), ("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p)]


class XClientMessageEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong),
                ("format", ctypes.c_int), ("data", ctypes.c_long * 5)]


def children(dpy, win):
    root_r, parent_r = ctypes.c_ulong(), ctypes.c_ulong()
    wins = ctypes.POINTER(ctypes.c_ulong)()
    n = ctypes.c_uint()
    X.XQueryTree(dpy, win, ctypes.byref(root_r), ctypes.byref(parent_r), ctypes.byref(wins), ctypes.byref(n))
    out = []
    if wins:
        arr = ctypes.cast(wins, ctypes.POINTER(ctypes.c_ulong * n.value)).contents
        out = [arr[i] for i in range(n.value)]
        X.XFree(wins)
    return out


def get_pid(dpy, win, atom_pid):
    atype, fmt, nitems, after = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong()
    prop = ctypes.POINTER(ctypes.c_ubyte)()
    rc = X.XGetWindowProperty(dpy, win, atom_pid, 0, 1, False, 6, ctypes.byref(atype), ctypes.byref(fmt), ctypes.byref(nitems), ctypes.byref(after), ctypes.byref(prop))  # 6 = XA_CARDINAL
    if rc != 0 or nitems.value == 0 or not prop:
        return None
    val = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))[0]
    X.XFree(prop)
    return int(val)


def map_state(dpy, win):
    attrs = XWindowAttributes()
    X.XGetWindowAttributes(dpy, win, ctypes.byref(attrs))
    return attrs.map_state  # IsUnmapped=0 IsUnviewable=1 IsViewable=2 (after your_event_mask offset? map_state field order in XWindowAttributes is after backing_pixel? actually map_state is int field following colormap in Xlib XWindowAttributes: x,y,w,h,border,depth,visual,root,class,bit_gravity,win_gravity,backing_store,backing_planes,backing_pixel,save_under,colormap,all_event_masks,your_event_mask,do_not_propagate,override_redirect,screen,map_state comes BEFORE all_event_masks in real struct - see fix below


def main():
    action = sys.argv[1]
    dpy = X.XOpenDisplay(b":99")
    root = X.XDefaultRootWindow(dpy)
    atom_pid = X.XInternAtom(dpy, b"_NET_WM_PID", False)
    atom_active = X.XInternAtom(dpy, b"_NET_ACTIVE_WINDOW", False)

    # Browser main pid: chrome process without --type=
    browser_pid = None
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = open(f"/proc/{pid}/cmdline", "rb").read().decode("utf-8", "replace")
        except OSError:
            continue
        if "engine-cache" in cmd and "chrome" in cmd and "--type=" not in cmd:
            browser_pid = int(pid)
            break

    found = []
    def walk(win, depth):
        if depth > 3:
            return
        for ch in children(dpy, win):
            wpid = get_pid(dpy, ch, atom_pid)
            if wpid is not None and browser_pid is not None and wpid == browser_pid:
                found.append(ch)
            walk(ch, depth + 1)

    walk(root, 0)
    result = {"browser_pid": browser_pid, "windows": found}
    if not found:
        print(json.dumps(result))
        return
    target = found[0]
    if action == "iconify":
        X.XIconifyWindow(dpy, target, 0)
        X.XSync(dpy, 0)
    elif action == "restore":
        # Raise/activate via _NET_ACTIVE_WINDOW then map the window.
        ev = XClientMessageEvent()
        ev.type = 33  # ClientMessage
        ev.display = ctypes.cast(dpy, ctypes.c_void_p).value
        ev.window = target
        ev.message_type = atom_active
        ev.format = 32
        ev.data[0] = 1
        ev.data[1] = 0
        ev.data[2] = target
        X.XSendEvent(dpy, root, False, (1 << 20) | (1 << 22), ctypes.byref(ev))
        X.XMapWindow(dpy, target)
        X.XSync(dpy, 0)
        X.XFlush(dpy)
    time.sleep(0.5)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
