r"""Pepper - the desktop app.

    Demo\Pepper.lnk        double-click
    Demo\Pepper.cmd        the same, with a console, for debugging

Serves the NEWEST run under Demo\Testing Result and shows it in a native window.

NO BROWSER. The window is a Win32 window hosting the WebView2 runtime - the
system web component that native Windows apps embed - through pywebview. Edge,
Chrome and Firefox are never launched: there is no address bar, no tabs, no
browser profile, and the taskbar entry is Pepper with Pepper's icon.

(An earlier version opened Edge with --app=. That is the usual no-install trick
and it is still the fallback if pywebview is missing, but it IS a browser: the
taskbar showed Edge, and being handed a browser you did not choose is not an
app.)

WHY NOT tools/dashboard.py DIRECTLY

Its runs directory (output/testdata) is written into it and other workflows call
it, so this hands it --run instead. Everything it already does - the empty-run
refusal above all - still applies.
"""
import os
import subprocess
import sys

# ── pythonw has no streams ────────────────────────────────────────────────
# Launched without a console, sys.stdout and sys.stderr are None. Anything
# that writes to them - pywebview's own logging, a stray print - raises, and
# the process dies before it has drawn anything or written a crash log. This
# was the whole failure: the window never appeared, nothing bound the port,
# and there was no error anywhere because the error could not be printed.
# Give them somewhere harmless to go, first thing, before any import that logs.
# Give them a real file, not a stub: the WinForms host asks the streams for
# fileno() and friends, and a hand-rolled object that lacks them fails inside
# the GUI thread - the window opened and shut again in the same instant.
_devnull = open(os.devnull, "w")
if sys.stdout is None:
    sys.stdout = _devnull
if sys.stderr is None:
    sys.stderr = _devnull
import time
import urllib.request

def _demo_dir():
    r"""The Demo folder: the one holding "Testing Result", with the project
    (and tools/dashboard.py) as its parent.

    Not dirname(__file__): frozen, that points inside PyInstaller's temporary
    unpack folder. Not dirname(sys.executable) either, because the built app
    lives in Demo/app/Pepper/ and the runs are three levels up. So walk up from
    wherever this is running until the layout is recognised, and only fall back
    to the starting point if nothing matches.
    """
    if getattr(sys, "frozen", False):
        start = os.path.dirname(os.path.abspath(sys.executable))
    else:
        start = os.path.dirname(os.path.abspath(__file__))
    here = start
    for _ in range(5):
        looks_right = (os.path.isdir(os.path.join(here, "Testing Result")) and
                       os.path.exists(os.path.join(os.path.dirname(here),
                                                   "tools", "dashboard.py")))
        if looks_right:
            return here
        parent = os.path.dirname(here)
        if parent == here:
            break
        here = parent
    return start


# ── the launcher on disk wins ────────────────────────────────────────────
# Pepper.exe carries a copy of this file, frozen in when it was built - so a
# change here used to reach the app only through a rebuild. Now the exe looks
# for Demo\launch_pepper.py first and runs THAT, keeping its built-in copy as the
# fallback. A launcher fix lands the next time the app opens, like a frontend
# fix. The copy on disk is checked before it is trusted: if it does not compile,
# or fails while loading (an import the build did not bundle), the reason goes
# to pepper-error.log and the built-in copy carries on as if nothing happened.
if getattr(sys, "frozen", False) and not globals().get("__PEPPER_FROM_DISK__"):
    _src = os.path.join(_demo_dir(), "launch_pepper.py")
    if os.path.exists(_src):
        try:
            with open(_src, "r", encoding="utf-8") as _fh:
                _code = compile(_fh.read(), _src, "exec")
            exec(_code, {"__name__": "__main__", "__file__": _src,
                         "__PEPPER_FROM_DISK__": True, "__builtins__": __builtins__})
            sys.exit(0)
        except SystemExit:
            raise
        except BaseException:
            try:
                import traceback
                with open(os.path.join(_demo_dir(), "pepper-error.log"), "a",
                          encoding="utf-8") as _log:
                    _log.write(os.linesep + "[%s] launcher on disk refused, using the "
                               "built-in copy" % time.strftime("%Y-%m-%d %H:%M:%S")
                               + os.linesep)
                    traceback.print_exc(file=_log)
            except Exception:
                pass


def _icon_path(here):
    """The app icon, wherever it is: the art beside the app first (it was renamed
    Pepper-app.ico on 2026-10-09 so Windows would drop the cached old one), then
    the copy bundled into the build."""
    places = [os.path.join(here, "Pepper-app.ico"), os.path.join(here, "Pepper.ico")]
    bundle = getattr(sys, "_MEIPASS", "")
    if bundle:
        places += [os.path.join(bundle, "Pepper-app.ico"), os.path.join(bundle, "Pepper.ico")]
    for p in places:
        if os.path.exists(p):
            return p
    return places[0]


HERE = _demo_dir()
PROJECT = os.path.dirname(HERE)
RUNS = os.path.join(HERE, "Testing Result")
DASHBOARD = os.path.join(PROJECT, "tools", "dashboard.py")
ICON = _icon_path(HERE)
PORT = "8790"
#: the server loads a workbook before it answers; generous but finite
START_TRIES, START_WAIT = 40, 0.75


# White, with the octopus in blue: the logo went blue-and-white on 2026-10-09,
# and the old dark splash was there to sit behind the white-on-black one.
SPLASH = """<!doctype html><meta charset="utf-8"><title>Pepper</title>
<style>
  html,body{height:100%;margin:0;background:#FFFFFF;color:#1B2A41;
    font:15px/1.5 "Segoe UI",system-ui,sans-serif;
    display:grid;place-items:center;-webkit-user-select:none;user-select:none}
  .w{text-align:center}
  .m{width:84px;height:84px;margin:0 auto 22px;opacity:0;animation:in .5s .05s forwards}
  .m img{width:100%;height:100%;display:block}
  h1{margin:0;font-size:19px;font-weight:600;letter-spacing:-.01em;
    opacity:0;animation:in .5s .18s forwards}
  p{margin:7px 0 22px;font-size:13px;color:#8A94A3;opacity:0;animation:in .5s .3s forwards}
  .bar{width:190px;height:3px;border-radius:99px;background:#E2E7EE;overflow:hidden;
    margin:0 auto;opacity:0;animation:in .5s .4s forwards}
  .bar i{display:block;width:40%;height:100%;border-radius:99px;background:#3860BE;
    animation:slide 1.15s ease-in-out infinite}
  @keyframes in{to{opacity:1}}
  @keyframes slide{0%{transform:translateX(-100%)}100%{transform:translateX(250%)}}
</style>
<div class="w">
  <div class="m"><img src="__ICON__" alt=""></div>
  <h1>Pepper</h1>
  <p>Opening Pepper\u2026</p>
  <div class="bar"><i></i></div>
</div>
"""


def splash_html():
    r"""The window has something to show from the first frame.

    The server loads a workbook before it will answer, which takes long enough
    that an empty window reads as a crash - the worst possible thing to put on
    a screen during a demo. The window opens on this instead and swaps to the
    app the moment the books are up.
    """
    import base64
    try:
        with open(ICON, "rb") as fh:
            uri = "data:image/x-icon;base64," + base64.b64encode(fh.read()).decode()
    except Exception:
        uri = ""
    return SPLASH.replace("__ICON__", uri)


EMPTY = """<!doctype html><meta charset="utf-8"><title>Pepper</title>
<style>
  html,body{height:100%;margin:0;background:#F5F7FA;color:#1B2A41;
    font:15px/1.6 "Segoe UI",system-ui,sans-serif;
    display:grid;place-items:center;-webkit-user-select:none;user-select:none}
  .w{text-align:center;max-width:460px;padding:0 24px}
  .m{width:72px;height:72px;margin:0 auto 20px}
  .m img{width:100%;height:100%;display:block;border-radius:18px}
  h1{margin:0 0 6px;font-size:20px;font-weight:600;letter-spacing:-.01em}
  p{margin:0 0 18px;font-size:13.5px;color:#4A5769}
  code{display:block;font:12px/1.6 "Cascadia Mono",Consolas,monospace;color:#4A5769;
    background:#fff;border:1px solid #E2E7EE;border-radius:9px;padding:10px 12px;
    word-break:break-all;margin-bottom:16px}
  .s{display:inline-flex;align-items:center;gap:9px;font-size:12.5px;color:#8A94A3}
  .d{width:7px;height:7px;border-radius:50%;background:#3860BE;animation:p 1.3s infinite}
  @keyframes p{0%,100%{opacity:.25}50%{opacity:1}}
</style>
<div class="w">
  <div class="m"><img src="__ICON__" alt=""></div>
  <h1>Not enough data available</h1>
  <p>Connect a bank account or migrate your existing records, and this fills in.</p>
  <span class="s"><i class="d"></i>Waiting for data\u2026</span>
</div>
"""


def empty_html():
    r"""Shown INSIDE the app when Testing Result has nothing in it.

    This used to be a Win32 dialog and then the app exited - click Pepper with
    an empty folder and you got a message box and no application. Refusing to
    open is the wrong answer: the right one is to open, say plainly that there
    is nothing loaded, and watch the folder so a run that lands is picked up
    without relaunching. It still shows no figures, because there are none -
    an empty page is honest, a page of zeros is not.
    """
    import base64
    try:
        with open(ICON, "rb") as fh:
            uri = "data:image/x-icon;base64," + base64.b64encode(fh.read()).decode()
    except Exception:
        uri = ""
    return EMPTY.replace("__ICON__", uri)


def log_crash(where):
    r"""Write the traceback beside the app.

    A --windowed build has no console, so an exception here is completely
    silent: the process exits 0 and nothing appears. That is how this failed -
    the window never opened and there was nothing anywhere to say why.
    """
    import datetime
    import traceback
    try:
        path = os.path.join(HERE, "pepper-error.log")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n%s  %s\n" % (datetime.datetime.now().isoformat(" ")[:19], where))
            fh.write(traceback.format_exc())
    except Exception:
        pass


def say(title, message, kind="info"):
    r"""A dialog. An app launched from an icon has nowhere to print.

    Win32 MessageBoxW first, tkinter only as a fallback. Frozen and windowed,
    the Tk dialog did not come up at all - Pepper.exe sat running with no
    window, so clicking it with an empty Testing Result did visibly nothing,
    which is the worst way for this to fail. user32 is always present, needs
    nothing bundled, and is always on top, so the message cannot be missed.
    """
    try:
        import ctypes
        MB_OK, MB_ICONINFO, MB_ICONERROR, MB_TOPMOST = 0x0, 0x40, 0x10, 0x40000
        flags = MB_OK | MB_TOPMOST | (MB_ICONERROR if kind == "error" else MB_ICONINFO)
        ctypes.windll.user32.MessageBoxW(None, str(message), str(title), flags)
        return
    except Exception:
        pass
    try:
        import tkinter
        from tkinter import messagebox
        root = tkinter.Tk()
        root.withdraw()
        try:
            root.iconbitmap(ICON)
        except Exception:
            pass
        (messagebox.showerror if kind == "error" else messagebox.showinfo)(
            title, message, parent=root)
        root.destroy()
    except Exception:
        print("%s: %s" % (title, message))


def runs():
    """Newest first. A run is a folder holding entities.json; anything else in
    Testing Result is a note or a stray file and is ignored."""
    if not os.path.isdir(RUNS):
        return []
    found = [os.path.join(RUNS, n) for n in os.listdir(RUNS)]
    found = [d for d in found
             if os.path.isdir(d) and os.path.exists(os.path.join(d, "entities.json"))]
    return sorted(found, key=os.path.getmtime, reverse=True)


def alive(port):
    try:
        urllib.request.urlopen("http://127.0.0.1:%s/api/health" % port, timeout=1.5)
        return True
    except Exception:
        return False


def python_exe():
    r"""The interpreter that runs the SERVER.

    Not sys.executable: frozen into Pepper.exe that IS Pepper.exe, so handing it
    dashboard.py would relaunch the app.

    And not whatever is first on PATH. Windows ships an "App execution alias" at
    AppData/Local/Microsoft/WindowsApps/python.exe which is not Python at all -
    it is a stub that prints "Python was not found; run without arguments to
    install from the Microsoft Store" and exits. Picking it up made Pepper die
    on launch with exactly that message. Any path under WindowsApps is therefore
    refused, and the real installations are looked at first.
    """
    import glob
    import shutil

    if not getattr(sys, "frozen", False):
        return sys.executable

    def usable(path):
        if not path or not os.path.exists(path):
            return False
        return "windowsapps" not in path.lower()      # the Store alias, not Python

    roots = []
    for base in (os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python"),
                 os.environ.get("ProgramFiles", ""),
                 os.environ.get("ProgramFiles(x86)", "")):
        if base and os.path.isdir(base):
            roots.extend(sorted(glob.glob(os.path.join(base, "Python*")), reverse=True))
    for d in roots:
        for name in ("pythonw.exe", "python.exe"):
            cand = os.path.join(d, name)
            if usable(cand):
                return cand

    for name in ("pythonw.exe", "python.exe", "pyw.exe", "py.exe"):
        found = shutil.which(name)
        if usable(found):
            return found
    return ""


def serve_shell(port):
    r"""Serve the app itself with no books behind it.

    With nothing in Testing Result there is no root for the engine to open, so
    there is no API - but that is no reason to withhold the application. This
    puts the real frontend on the same port, so every screen, the nav and the
    company switcher all load exactly as they will with data; the figures are
    simply absent, because there are none. A page of zeros would be a lie; an
    app that refuses to open is just unhelpful.

    Returns the server so it can be shut down the moment a real run appears and
    the engine wants the port.
    """
    import http.server
    import socketserver
    import threading

    web = os.path.join(PROJECT, "frontend-display")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=web, **kw)

        def do_GET(self):
            # With no engine there is no API. Answering /api/... with the HTML
            # 404 page made every framed screen show
            # "Unexpected token '<', "<!DOCTYPE "... is not valid JSON", which
            # is a parser complaining, not an explanation. A JSON refusal lets
            # those pages print their own "no books" message instead.
            if self.path.split("?")[0].startswith("/api/"):
                body = ('{"error":"no_books",'
                        '"detail":"Not enough data available."}').encode("utf-8")
                self.send_response(503)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            return super().do_GET()

        def translate_path(self, path):
            # the shell asks for /assistant, /people and friends without .html,
            # the way the engine serves them
            clean = path.split("?")[0].split("#")[0].strip("/")
            if not clean:
                clean = "index.html"
            elif "." not in os.path.basename(clean):
                clean += ".html"
            return os.path.join(web, clean.replace("/", os.sep))

        def guess_type(self, path):
            # SimpleHTTPRequestHandler sends text/html with no charset, so the
            # browser falls back to Latin-1 and every non-ASCII character is
            # mangled - the title came out "Dashboard Ã‚Â· Pepper". The engine's
            # own server says utf-8; so does this one.
            base = super().guess_type(path)
            if base and base.startswith("text/") and "charset=" not in base:
                return base + "; charset=utf-8"
            return base

        def log_message(self, *a):
            pass                      # no console to log to

    class Quiet(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    try:
        srv = Quiet(("127.0.0.1", int(port)), Handler)
    except OSError:
        return None                   # something already has the port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def start_server(run_dir, port, writes):
    exe = python_exe()
    if not exe:
        say("Pepper could not start",
            "Could not find Python on this machine." + "\n\n" +
            "Pepper needs it to run. Install Python from "
            "python.org (not the Microsoft Store version).", "error")
        return None
    cmd = [exe, DASHBOARD, "--run", run_dir, "--port", port]
    if writes:
        cmd.append("--writes")
    return subprocess.Popen(cmd, cwd=PROJECT,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def claim_taskbar_identity():
    r"""Tell Windows this process is Pepper.

    The taskbar groups by AppUserModelID, and a window created by pythonw.exe
    inherits Python's - so it appeared as Python, with Python's icon, however
    the window itself was set up. Declaring an ID of our own gives it its own
    taskbar button, its own name, and the icon pywebview sets.
    """
    try:
        import ctypes
        # PCWSTR: it must be marshalled as a WIDE string. Passing a plain str
        # sends it as ANSI and the process dies on the spot, silently - the
        # window simply never appeared.
        fn = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [ctypes.c_wchar_p]
        fn.restype = ctypes.c_long
        fn(u"Pepper.Books.App")
    except Exception:
        pass


def window_size(webview):
    """The restore size: 1480 x 940 where it fits, otherwise 90% of the screen.
    pywebview reports screens in the same units it sizes windows in, so the two
    agree whatever the display scaling is."""
    try:
        sc = webview.screens[0]
        return (min(1480, int(sc.width * 0.9)), min(940, int(sc.height * 0.85)))
    except Exception:
        return (1280, 760)


def show(url, boot, have_run):
    r"""The native window: a Win32 window hosting the WebView2 runtime, the
    system component native Windows apps embed. No browser is launched.

    The window opens IMMEDIATELY - on the splash if there is a run to load, on
    the empty state if there is not - and `boot` runs behind it. Waiting for
    the server before showing anything left a dead screen; refusing to open at
    all when the folder was empty was worse.

    Returns False if pywebview is missing so the caller can fall back.
    """
    try:
        import webview
    except ImportError:
        return False
    claim_taskbar_identity()

    first = splash_html() if have_run else empty_html()
    # OPENS MAXIMIZED, like any desktop app: the whole window above the taskbar.
    # It used to open at a fixed 1480 x 940, and on a 1920 x 1080 screen at 125%
    # scaling the space above the taskbar is about 816 tall - so the bottom of the
    # app sat under the taskbar and the right edge ran off the screen. The size
    # below is only what the window RESTORES to when un-maximized, and it is cut
    # to fit the screen it is on; the minimum is small enough for a laptop.
    width, height = window_size(webview)
    window = webview.create_window(
        "Pepper", html=first, width=width, height=height, maximized=True,
        min_size=(860, 560), background_color="#FFFFFF", confirm_close=False)

    def ready():
        try:
            ok, message = boot(window)
        except Exception:
            log_crash("boot")
            return
        if ok:
            window.load_url(url)
        elif message:
            say("Pepper could not start", message, "error")

    try:
        webview.start(ready, icon=ICON)
    except TypeError:
        webview.start(ready)
    except Exception:
        log_crash("webview.start")
        return False          # let the caller fall back rather than vanish
    return True


def fallback(url):
    r"""Only if pywebview is missing. An Edge --app= window is still chromeless,
    and a window you can see beats an app that will not open."""
    import webbrowser
    pf86 = os.environ.get("ProgramFiles(x86)", "")
    edge = os.path.join(pf86, r"Microsoft\Edge\Application\msedge.exe")
    if os.path.exists(edge):
        return subprocess.Popen([edge, "--app=" + url,
                                 "--user-data-dir=" + os.path.join(HERE, ".appwindow"),
                                 "--window-size=1440,900",
                                 "--no-first-run", "--no-default-browser-check"])
    webbrowser.open(url)
    return None


def main(argv):
    writes = "--read-only" not in argv
    port = argv[argv.index("--port") + 1] if "--port" in argv else PORT
    url = "http://127.0.0.1:%s/" % port
    state = {"proc": None}

    def boot(window):
        """Behind the window. Waits for a run if there is not one yet, then
        starts the books. Returns (ok, message-if-it-failed)."""
        chosen = ""
        shell = None
        while True:
            found = runs()
            if found:
                chosen = found[0]
                break
            # Nothing to open. Serve the app itself so every screen is there
            # with no figures in it, and keep watching - a run dropped in is
            # picked up without relaunching.
            if shell is None:
                shell = serve_shell(port)
                state["shell"] = shell
                if shell is not None:
                    try:
                        window.load_url(url)
                    except Exception:
                        pass
            time.sleep(2.0)
            if state.get("closing"):
                return False, ""

        if shell is not None:
            # the engine wants this port now
            try:
                shell.shutdown()
                shell.server_close()
            except Exception:
                pass
            state["shell"] = None
            time.sleep(0.5)

        if not alive(port):
            try:
                window.load_html(splash_html())    # from empty state to loading
            except Exception:
                pass
            proc = start_server(chosen, port, writes)
            if proc is None:
                return False, ("Could not find Python on this machine. Pepper "
                               "needs it to run.")
            state["proc"] = proc
            for _ in range(START_TRIES):
                if proc.poll() is not None:
                    out = (proc.stdout.read() or b"").decode("utf-8", "replace")[-700:]
                    return False, out.strip() or "Pepper stopped while loading."
                if alive(port):
                    return True, ""
                time.sleep(START_WAIT)
            proc.terminate()
            return False, "Pepper did not finish loading."
        return True, ""

    try:
        if not show(url, boot, bool(runs())):
            ok, message = boot(None)             # no pywebview: start, then fall back
            if not ok:
                if message:
                    say("Pepper could not start", message, "error")
                return 1
            win = fallback(url)
            if win is not None:
                win.wait()
    finally:
        state["closing"] = True
        shell = state.get("shell")
        if shell is not None:
            try:
                shell.shutdown()
                shell.server_close()
            except Exception:
                pass
        proc = state["proc"]
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except Exception:
        log_crash("main")
        say("Pepper stopped unexpectedly",
            "The details were written to pepper-error.log beside the app.", "error")
        sys.exit(1)
