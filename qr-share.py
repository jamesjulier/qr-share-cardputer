#!/usr/bin/env python3
"""QR Share: browse the CardputerZero's files from a phone.

The app shows a QR code holding the device address and a password made for this
run. Sharing exists only while the app is open. Hidden files are never served,
and nothing can be deleted or overwritten from the phone.
"""
import argparse, errno, fcntl, hmac, html, io, json, mimetypes, mmap, os, secrets
import select, shutil, signal, socket, struct, subprocess, sys, threading, time
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit

PORT = 8020
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no I, L, O, 0, 1
IMAGES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
# Types a browser may show directly. Anything else is downloaded, so a stray
# HTML or SVG file can never run script inside the logged-in page.
INLINE = ("image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp",
          "video/", "audio/", "application/pdf", "text/plain")
KEEP_FREE = 200 * 1024 * 1024
SESSION_ACTIVE = 120


class Share:
    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        self.sessions = {}
        self.lock = threading.Lock()
        self.thumb_slots = threading.Semaphore(2)
        self.thumbs = {}

    def login(self, code):
        code = (code or "").strip().upper()
        if not hmac.compare_digest(code.encode(), self.code.encode()):
            time.sleep(0.5)
            return None
        sid = secrets.token_urlsafe(24)
        with self.lock:
            self.sessions[sid] = time.monotonic()
        return sid

    def valid(self, sid):
        with self.lock:
            if sid not in self.sessions:
                return False
            self.sessions[sid] = time.monotonic()
            return True

    def active(self):
        now = time.monotonic()
        with self.lock:
            return sum(now - t < SESSION_ACTIVE for t in self.sessions.values())

    def resolve(self, rel):
        """Real path for a request, or None if outside the root or hidden."""
        if "\0" in rel:
            return None
        parts = [p for p in rel.split("/") if p]
        if any(p.startswith(".") for p in parts):
            return None
        real = os.path.realpath(os.path.join(self.root, *parts))
        if real != self.root and not real.startswith(self.root + os.sep):
            return None
        inside = os.path.relpath(real, self.root)
        if inside != "." and any(p.startswith(".") for p in inside.split(os.sep)):
            return None  # a link that points at something hidden
        return real

    def thumb(self, path):
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
        with self.lock:
            if key in self.thumbs:
                return self.thumbs[key]
        from PIL import Image, ImageOps
        with self.thumb_slots, Image.open(path) as im:
            im.draft("RGB", (320, 320))
            im = ImageOps.exif_transpose(im)
            im.thumbnail((320, 320))
            out = io.BytesIO()
            im.convert("RGB").save(out, "JPEG", quality=78)
        data = out.getvalue()
        with self.lock:
            while len(self.thumbs) >= 300:
                self.thumbs.pop(next(iter(self.thumbs)))
            self.thumbs[key] = data
        return data


def size_text(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024


STYLE = """
:root{color-scheme:light dark;--bg:#f6f6f4;--card:#fff;--ink:#1b1c1e;--dim:#65686e;--line:#dfdfdb;--go:#0b63ce}
@media(prefers-color-scheme:dark){:root{--bg:#141517;--card:#1f2124;--ink:#f0f0ee;--dim:#a2a5ab;--line:#33363b;--go:#7db4ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.4 system-ui,sans-serif;padding:0 16px 40px}
main{max-width:760px;margin:auto}h1{font-size:24px;margin:20px 0 4px;overflow-wrap:anywhere}a{color:var(--go);text-decoration:none}
nav{color:var(--dim);font-size:15px;overflow-wrap:anywhere}nav a{display:inline-block;padding:8px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:6px;margin:16px 0}
.grid a{aspect-ratio:1;background:var(--line);border-radius:6px;overflow:hidden}.grid img{width:100%;height:100%;object-fit:cover;display:block}
.list{list-style:none;margin:16px 0;padding:0;background:var(--card);border:1px solid var(--line);border-radius:10px}
.list li+li{border-top:1px solid var(--line)}.list a{display:flex;justify-content:space-between;gap:12px;padding:13px 14px;color:var(--ink)}
.list span:first-child{overflow-wrap:anywhere}.list span+span{color:var(--dim);white-space:nowrap}
button,.btn{font:inherit;font-weight:600;color:var(--bg);background:var(--go);border:0;border-radius:8px;padding:11px 16px;display:inline-block}
input[name=k]{font:inherit;width:100%;padding:12px;margin:12px 0;border:1px solid var(--dim);border-radius:8px;background:var(--card);color:var(--ink)}
#msg{color:var(--dim);margin-left:10px}.photo img{width:100%;max-height:74vh;object-fit:contain;display:block;margin:12px 0}
.row{display:flex;justify-content:space-between;align-items:center;gap:10px}
"""

UPLOAD_JS = """
const pick=document.getElementById('pick'),msg=document.getElementById('msg');
document.getElementById('up').onclick=()=>pick.click();
pick.onchange=async()=>{let n=0,all=[...pick.files];
 for(const f of all){try{await new Promise((ok,bad)=>{const x=new XMLHttpRequest();
  x.open('PUT',pick.dataset.url+'?name='+encodeURIComponent(f.name));
  x.upload.onprogress=e=>{if(e.lengthComputable)msg.textContent=`${n+1} of ${all.length}: ${Math.round(e.loaded/e.total*100)}%`};
  x.onload=()=>x.status==201?ok():bad(x.responseText);x.onerror=()=>bad('Connection lost');x.send(f)});n++}
  catch(e){msg.textContent=f.name+' was not sent: '+e;return}}
 location.reload()};
"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "QRShare"
    sys_version = ""
    timeout = 60
    share = None

    def log_message(self, *args):
        pass  # the request line can hold the password

    def reply(self, status, body=b"", ctype="text/html; charset=utf-8", headers=(), nonce=None):
        if isinstance(body, str):
            body = body.encode("utf-8", "replace")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.common(nonce)
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def common(self, nonce=None):
        script = f"script-src 'nonce-{nonce}'; connect-src 'self'; " if nonce else ""
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; "
                         + script + "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")

    def page(self, title, body, status=200, script=None):
        nonce = secrets.token_urlsafe(12) if script else None
        tail = f'<script nonce="{nonce}">{script}</script>' if script else ""
        self.reply(status, "<!doctype html><html lang=en><meta charset=utf-8>"
                   '<meta name=viewport content="width=device-width,initial-scale=1">'
                   f"<title>{html.escape(title)}</title><style>{STYLE}</style><main>{body}</main>{tail}</html>",
                   headers=[("Cache-Control", "no-store")], nonce=nonce)

    def login_page(self, wrong=False):
        note = "That password is not right. Check the CardputerZero's screen." if wrong else \
               "Enter the password shown on the CardputerZero, or scan its QR code again."
        self.page("QR Share", f"<h1>QR Share</h1><p>{note}</p><form method=post action=/login>"
                  "<label>Password<input name=k autocomplete=off autocapitalize=characters autofocus></label>"
                  "<button>Open files</button></form>", 403 if wrong else 401)

    def missing(self):
        self.page("Not found", "<h1>Not found</h1><p>This file or folder is not available.</p>"
                  "<p><a href=/b/>Back to files</a></p>", 404)

    def logged_in(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie", "")).get("qrshare")
        except CookieError:
            return False
        return bool(c) and self.share.valid(c.value)

    def welcome(self, code):
        sid = self.share.login(code)
        if not sid:
            return self.login_page(wrong=True)
        # Lax, not Strict: the phone arrives here from its camera app.
        self.reply(303, headers=[("Location", "/b/"), ("Cache-Control", "no-store"),
                                 ("Set-Cookie", f"qrshare={sid}; HttpOnly; SameSite=Lax; Path=/")])

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/":
            key = parse_qs(url.query).get("k")
            if key:
                return self.welcome(key[0])
            if self.logged_in():
                return self.reply(303, headers=[("Location", "/b/")])
            return self.login_page()
        if not self.logged_in():
            return self.login_page()
        kind, rel = url.path[:3], unquote(url.path[3:], errors="surrogateescape")
        path = self.share.resolve(rel) if kind in ("/b/", "/v/", "/f/", "/t/") else None
        try:
            if path and kind == "/b/" and os.path.isdir(path):
                return self.browse(path, rel.strip("/"))
            if path and os.path.isfile(path):
                if kind == "/v/":
                    return self.view(path, rel)
                if kind == "/f/":
                    return self.send_file(path, "dl" in parse_qs(url.query, keep_blank_values=True))
                if kind == "/t/":
                    try:
                        data = self.share.thumb(path)
                    except Exception:  # damaged or half-written picture
                        return self.reply(404)
                    return self.reply(200, data, "image/jpeg", [("Cache-Control", "private, max-age=300")])
        except PermissionError:
            pass
        self.missing()

    do_HEAD = do_GET

    def do_POST(self):
        self.close_connection = True
        if self.path != "/login":
            return self.reply(404)
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            n = -1
        if not 0 <= n <= 1000:
            return self.reply(400)
        form = parse_qs(self.rfile.read(n).decode("ascii", "replace"))
        self.welcome(form.get("k", [""])[0])

    def entries(self, path):
        folders, photos, files = [], [], []
        with os.scandir(path) as it:
            for e in it:
                if e.name.startswith("."):
                    continue
                try:
                    st = e.stat()
                    if e.is_symlink() and not self.share.resolve(os.path.relpath(e.path, self.share.root)):
                        continue
                    if e.is_dir():
                        folders.append((e.name, st))
                    elif e.is_file():
                        is_photo = os.path.splitext(e.name)[1].lower() in IMAGES
                        (photos if is_photo else files).append((e.name, st))
                except OSError:
                    continue
        folders.sort(key=lambda x: x[0].lower())
        files.sort(key=lambda x: x[0].lower())
        photos.sort(key=lambda x: (-x[1].st_mtime, x[0]))
        return folders, photos, files

    def crumbs(self, rel):
        out, acc = ["<a href=/b/>Files</a>"], ""
        for p in [p for p in rel.split("/") if p]:
            acc += quote(p, errors="surrogateescape") + "/"
            out.append(f'<a href="/b/{acc}">{html.escape(p)}</a>')
        return "<nav>" + " / ".join(out) + "</nav>"

    def browse(self, path, rel):
        folders, photos, files = self.entries(path)
        base = quote(rel + "/" if rel else "", errors="surrogateescape")
        q = lambda name: base + quote(name, safe="", errors="surrogateescape")
        body = [self.crumbs(rel), f"<h1>{html.escape(rel.split('/')[-1] or 'CardputerZero')}</h1>"]
        shots = self.share.resolve("Pictures/DCIM/PhimTho")
        if not rel and shots and os.path.isdir(shots):
            body.append('<p><a class=btn href="/b/Pictures/DCIM/PhimTho/">Retro Camera photos</a></p>')
        if folders:
            body.append("<ul class=list>" + "".join(
                f'<li><a href="/b/{q(n)}/"><span>{html.escape(n)}</span><span>Folder</span></a>'
                for n, _ in folders) + "</ul>")
        if photos:
            body.append("<div class=grid>" + "".join(
                f'<a href="/v/{q(n)}"><img loading=lazy src="/t/{q(n)}" alt="{html.escape(n)}"></a>'
                for n, _ in photos) + "</div>")
        if files:
            body.append("<ul class=list>" + "".join(
                f'<li><a href="/f/{q(n)}"><span>{html.escape(n)}</span><span>{size_text(st.st_size)}</span></a>'
                for n, st in files) + "</ul>")
        if not (folders or photos or files):
            body.append("<p>This folder is empty.</p>")
        script = None
        if os.access(path, os.W_OK):
            body.append(f'<input id=pick type=file multiple hidden data-url="/u/{base}">'
                        "<button id=up>Send files here</button><span id=msg role=status></span>")
            script = UPLOAD_JS
        self.page(rel or "CardputerZero", "".join(body).encode("utf-8", "replace").decode(), script=script)

    def view(self, path, rel):
        folder, _, name = rel.strip("/").rpartition("/")
        q = lambda n: quote((folder + "/" if folder else "") + n, errors="surrogateescape")
        names = [n for n, _ in self.entries(os.path.dirname(path))[1]]
        links = ["<span></span>", "<span></span>"]
        if name in names:
            i = names.index(name)
            if i:
                links[0] = f'<a href="/v/{q(names[i-1])}">Newer</a>'
            if i + 1 < len(names):
                links[1] = f'<a href="/v/{q(names[i+1])}">Older</a>'
        self.page(name, f'{self.crumbs(folder)}<div class=photo><img src="/f/{q(name)}" alt="{html.escape(name)}"></div>'
                  f'<div class=row>{links[0]}<a class=btn href="/f/{q(name)}?dl">Save photo</a>{links[1]}</div>'
                  f"<p>{html.escape(name)}, {size_text(os.path.getsize(path))}</p>")

    def send_file(self, path, download):
        with open(path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            inline = ctype.startswith(INLINE) and not download
            start, end, status = 0, size - 1, 200
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes=") and "," not in rng and size:
                a, _, b = rng[6:].partition("-")
                try:
                    if a:
                        start, end = int(a), min(int(b), size - 1) if b else size - 1
                    else:
                        start = max(0, size - int(b))
                    status = 206
                except ValueError:
                    start, end = 0, size - 1
                if status == 206 and not 0 <= start <= end:
                    return self.reply(416, headers=[("Content-Range", f"bytes */{size}")])
            left = end - start + 1
            self.send_response(status)
            self.send_header("Content-Type", ctype if inline else "application/octet-stream")
            self.send_header("Content-Length", str(left))
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            name = quote(os.path.basename(path), safe="", errors="surrogateescape")
            self.send_header("Content-Disposition", f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{name}")
            self.send_header("Cache-Control", "private, no-cache")
            self.common()
            self.end_headers()
            if self.command == "HEAD":
                return
            f.seek(start)
            while left > 0:
                chunk = f.read(min(262144, left))
                if not chunk:
                    self.close_connection = True
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def do_PUT(self):
        self.close_connection = True
        say = lambda status, text: self.reply(status, text, "text/plain; charset=utf-8")
        if not self.logged_in():
            return say(401, "Scan the QR code again")
        url = urlsplit(self.path)
        folder = self.share.resolve(unquote(url.path[3:], errors="surrogateescape")) if url.path.startswith("/u/") else None
        name = parse_qs(url.query).get("name", [""])[0]
        if not folder or not os.path.isdir(folder):
            return say(404, "Folder not found")
        if not name or name.startswith(".") or "/" in name or "\0" in name or len(name.encode("utf-8", "replace")) > 200:
            return say(400, "That file name cannot be used")
        try:
            left = int(self.headers.get("Content-Length", ""))
        except ValueError:
            left = -1
        if left < 0:
            return say(411, "File size missing")
        if left > shutil.disk_usage(folder).free - KEEP_FREE:
            return say(507, "Not enough space")
        tmp = os.path.join(folder, f".qrshare-{secrets.token_hex(6)}.part")
        try:
            with open(tmp, "xb") as f:
                while left > 0:
                    chunk = self.rfile.read(min(262144, left))
                    if not chunk:
                        return
                    f.write(chunk)
                    left -= len(chunk)
            stem, ext = os.path.splitext(name)
            for i in range(1, 1000):
                final = name if i == 1 else f"{stem}_{i}{ext}"
                try:
                    os.link(tmp, os.path.join(folder, final))  # fails if it exists, so never overwrites
                    return say(201, final)
                except FileExistsError:
                    continue
            say(409, "Too many files with that name")
        except PermissionError:
            say(403, "This folder is read-only")
        finally:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def start_server(share, port=PORT, host="0.0.0.0"):
    handler = type("BoundHandler", (Handler,), {"share": share})
    try:
        srv = Server((host, port), handler)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        srv = Server((host, 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def address():
    """(interface, IPv4) a phone can reach: Wi-Fi first, then wired."""
    names = sorted((n for _, n in socket.if_nameindex()), key=lambda n: (not n.startswith("wl"), n))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for n in names:
            if n.startswith(("wl", "eth", "en", "usb")):
                try:
                    raw = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", n.encode()[:15]))
                    return n, socket.inet_ntoa(raw[20:24])
                except OSError:
                    continue
    return None, None


def wifi_name(iface):
    if not iface or not iface.startswith("wl"):
        return "wired network" if iface else ""
    for cmd in (["iwgetid", iface, "-r"], ["nmcli", "-g", "GENERAL.CONNECTION", "device", "show", iface]):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=4).stdout.strip()
            if out:
                return out
        except (OSError, subprocess.TimeoutExpired):
            pass
    return "Wi-Fi"


def draw_screen(ip, port, code, wifi, active, size=(320, 170)):
    from PIL import Image, ImageDraw, ImageFont
    fonts = "/usr/share/fonts/truetype/dejavu/"
    font = lambda n, bold=False: ImageFont.truetype(fonts + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), n)
    im = Image.new("RGB", size, (16, 18, 22))
    d = ImageDraw.Draw(im)
    ink, dim, ok = (245, 245, 242), (168, 173, 182), (120, 220, 150)
    if not ip:
        d.text((16, 40), "No Wi-Fi", font=font(24, True), fill=ink)
        d.text((16, 78), "Connect in Settings.\nThe QR code will then appear.", font=font(14), fill=dim)
        d.text((16, 144), "Esc to close", font=font(12), fill=dim)
        return im
    import qrcode
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, border=4)
    qr.add_data(f"http://{ip}:{port}/?k={code}")
    qr.make(fit=True)
    grid = qr.get_matrix()
    scale = 164 // len(grid)
    side = scale * len(grid)
    top = (size[1] - side) // 2
    d.rectangle((3, top, 3 + side - 1, top + side - 1), fill="white")
    for y, row in enumerate(grid):
        for x, dark in enumerate(row):
            if dark:
                d.rectangle((3 + x * scale, top + y * scale, 2 + (x + 1) * scale, top + (y + 1) * scale - 1), fill="black")
    x = side + 13
    room = size[0] - x - 4

    def fit(y, text, n, fill, bold=False):
        while n > 9 and d.textlength(text, font=font(n, bold)) > room:
            n -= 1
        while len(text) > 2 and d.textlength(text, font=font(n, bold)) > room:
            text = text[:-2] + "…"
        d.text((x, y), text, font=font(n, bold), fill=fill)

    fit(8, "Scan to open", 17, ink, True)
    fit(33, "Phone on Wi-Fi:", 12, dim)
    fit(47, wifi, 14, ink)
    fit(70, "Or type:", 12, dim)
    fit(84, f"{ip}:{port}", 14, ink)
    fit(105, code, 20, ink, True)
    fit(132, f"{active} connected" if active else "Waiting for phone", 12, ok if active else dim)
    fit(149, "Esc to close", 12, dim)
    return im


class Panel:
    def __init__(self):
        dev = os.environ.get("APPLAUNCH_LINUX_FBDEV_DEVICE", "/dev/fb0")
        name = os.path.basename(os.path.realpath(dev))
        read = lambda k: open(f"/sys/class/graphics/{name}/{k}").read().strip()
        self.w, self.h = map(int, read("virtual_size").split(","))
        self.stride = int(read("stride"))
        if read("bits_per_pixel") != "16":
            raise RuntimeError("expected a 16-bit screen")
        self.fd = os.open(dev, os.O_RDWR)
        self.mm = mmap.mmap(self.fd, self.stride * self.h)

    def show(self, im):
        import numpy as np
        a = np.asarray(im.convert("RGB"), dtype=np.uint16)
        px = ((a[..., 0] >> 3) << 11 | (a[..., 1] >> 2) << 5 | a[..., 2] >> 3).astype("<u2")
        for y in range(self.h):
            self.mm[y * self.stride:y * self.stride + self.w * 2] = px[y].tobytes()


def keyboards():
    from evdev import InputDevice, ecodes, list_devices
    found = []
    for path in list_devices():
        try:
            dev = InputDevice(path)
            if ecodes.KEY_ESC in dev.capabilities().get(ecodes.EV_KEY, []):
                found.append(dev)
            else:
                dev.close()
        except OSError:
            pass
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.expanduser("~"))
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--headless", action="store_true", help="no screen; print the session as JSON (for tests)")
    ap.add_argument("--preview", metavar="PNG", help="draw the screen with a sample password and exit")
    args = ap.parse_args()
    if args.preview:
        iface, ip = address()
        draw_screen(ip, args.port, "SAMPLE23", wifi_name(iface), 0).save(args.preview)
        return
    stop = threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, lambda *_: stop.set())
    share = Share(args.root)
    srv = start_server(share, args.port, args.host)
    port = srv.server_address[1]
    if args.headless:
        print(json.dumps({"port": port, "code": share.code}), flush=True)
        stop.wait()
        return
    from evdev import ecodes
    panel, keys = Panel(), keyboards()
    last, wifi, iface_ip, checked = None, "", (None, None), -99
    while not stop.is_set():
        now = time.monotonic()
        if now - checked > 5:
            fresh = address()
            if fresh != iface_ip or checked < 0:
                iface_ip, wifi = fresh, wifi_name(fresh[0])
            checked = now
        state = (iface_ip[1], port, share.code, wifi, share.active())
        if state != last:
            panel.show(draw_screen(*state, size=(panel.w, panel.h)))
            last = state
        ready = select.select(keys, [], [], 0.5)[0]
        for dev in ready:
            try:
                if any(e.type == ecodes.EV_KEY and e.code == ecodes.KEY_ESC and e.value == 1 for e in dev.read()):
                    stop.set()
            except OSError:
                keys.remove(dev)


if __name__ == "__main__":
    main()
