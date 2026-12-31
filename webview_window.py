"""WebView2 host. The desktop launcher owns the service and the database."""
import ctypes
import json
import os
import sys
from pathlib import Path


def fit(bounds, area):
    """Keep the title bar reachable after monitor or resolution changes."""
    x, y, width, height = bounds
    left, top, available_width, available_height = area
    width = min(width, available_width)
    height = min(height, available_height)
    return (max(left, min(x, left + available_width - width)),
            max(top, min(y, top + available_height - height)), width, height)


def restore(form, path):
    from System.Drawing import Rectangle
    from System.Windows.Forms import FormStartPosition, FormWindowState, Screen

    try:
        x, y, width, height, maximized = json.loads(path.read_text("utf8"))
        if not all(type(v) is int and abs(v) < 100000 for v in (x, y, width, height)):
            return
        if width <= 0 or height <= 0:
            return
        target = Screen.FromRectangle(Rectangle(x, y, width, height))
    except (ValueError, TypeError, OSError):
        x, y, width, height = form.Left, form.Top, form.Width, form.Height
        target = Screen.PrimaryScreen
        maximized = False
    area = target.WorkingArea
    if path.exists():
        form.StartPosition = FormStartPosition.Manual
    form.Bounds = Rectangle(*fit((x, y, width, height), (area.X, area.Y, area.Width, area.Height)))
    if maximized is True:
        form.WindowState = FormWindowState.Maximized


def allowed_navigation(url, uri):
    return uri == url or uri.startswith((url + "#", url + "api/export?", "blob:" + url))


def run(port, tag):
    # Only this child process owns the isolated Chromium profile.
    os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--disk-cache-size=67108864")
    import webview

    root = Path(__file__).resolve().parent
    data = Path(os.environ["LOCALAPPDATA"]) / "Silver Ledger"
    geometry = data / "window.json"
    url = f"http://127.0.0.1:{port}/"
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SilverLedger.Desktop")
    webview.settings.update(ALLOW_DOWNLOADS=True, OPEN_EXTERNAL_LINKS_IN_BROWSER=True,
                            ALLOW_FILE_URLS=False)
    window = webview.create_window("白银账簿", url, width=1260, height=840,
                                   min_size=(800, 520), background_color="#191821")
    ready = False
    maximized = False

    def guard(sender, args):
        if not allowed_navigation(url, str(args.Uri)):
            args.Cancel = True

    def resized(sender, args):
        nonlocal maximized
        if str(sender.WindowState) != "Minimized":
            maximized = str(sender.WindowState) == "Maximized"

    def prepare():
        form = window.native
        hwnd = ctypes.c_void_p(form.Handle.ToInt64())
        ctypes.windll.user32.SetPropW(hwnd, "starting-" + tag.removeprefix("wv-"), 1)
        form.webview.NavigationStarting += guard
        form.Resize += resized
        restore(form, geometry)
        resized(form, None)

    def loaded():
        nonlocal ready
        hwnd = ctypes.c_void_p(window.native.Handle.ToInt64())
        ready = bool(ctypes.windll.user32.SetPropW(hwnd, tag, 1))

    def closing():
        if not ready:
            return
        form = window.native
        rect = form.Bounds if str(form.WindowState) == "Normal" else form.RestoreBounds
        try:
            geometry.write_text(json.dumps([rect.X, rect.Y, rect.Width, rect.Height, maximized]), "utf8")
        except OSError:
            pass

    window.events.initialized += lambda renderer: renderer == "edgechromium"
    window.events.before_show += prepare
    window.events.loaded += loaded
    window.events.closing += closing
    icon = root / "web/local-brand/wuning.ico"
    if not icon.is_file():
        icon = root / "web/ledger.ico"
    webview.start(gui="edgechromium", icon=str(icon),
                  private_mode=False, storage_path=str(data / "WebView2"))
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(run(int(sys.argv[1]), sys.argv[2]))
