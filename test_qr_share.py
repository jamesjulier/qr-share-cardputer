"""Run: python3 test_qr_share.py  (no device needed)"""
import http.client, importlib.util, io, os, pathlib, sys, tempfile, threading, time, unittest, zipfile
from urllib.parse import quote
spec = importlib.util.spec_from_file_location("qs", os.path.join(os.path.dirname(os.path.abspath(__file__)), "qr-share.py"))
qs = importlib.util.module_from_spec(spec); spec.loader.exec_module(qs)

class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); base = os.path.realpath(self.tmp.name)
        self.root = os.path.join(base, "home"); os.makedirs(self.root + "/.ssh"); os.makedirs(self.root + "/Docs")
        os.makedirs(base + "/home2")
        put = lambda p, d: pathlib.Path(base, p).write_bytes(d)
        put("outside.txt", b"SECRET"); put("home2/x.txt", b"SECRET"); put("home/.ssh/id", b"SECRET")
        put("home/a.txt", b"0123456789"); put("home/x.html", b"<script>1</script>"); put("home/Docs/<b> & #é?.txt", b"odd")
        os.symlink(base + "/outside.txt", self.root + "/link.txt"); os.symlink(self.root + "/.ssh", self.root + "/keys")
        self.share = qs.Share(self.root); self.srv = qs.start_server(self.share, 0, "127.0.0.1")
        self.cookie = self.req("GET", "/?k=" + self.share.code, auth=False)[1]["Set-Cookie"].split(";")[0]
    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()
    def req(self, m, p, body=None, headers=None, auth=True):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        h = dict(headers or {})
        if auth: h["Cookie"] = self.cookie
        c.request(m, p, body, h); r = c.getresponse(); d = r.read(); c.close(); return r.status, r.headers, d
    def test_needs_password(self):
        for p in ("/", "/b/", "/f/a.txt", "/t/a.txt", "/v/a.txt"):
            s, _, d = self.req("GET", p, auth=False); self.assertEqual(s, 401); self.assertNotIn(b"0123456789", d)
        self.assertEqual(self.req("PUT", "/u/?name=z", b"z", auth=False)[0], 401)
        self.assertEqual(self.req("GET", "/?k=WRONG", auth=False)[0], 403)
        self.assertEqual(self.req("GET", "/b/", headers={"Cookie": "qrshare=nope"}, auth=False)[0], 401)
        self.assertEqual(self.req("POST", "/login", "k=" + self.share.code.lower(), auth=False)[0], 303)
    def test_cannot_escape(self):
        for p in ("../outside.txt", "%2e%2e/outside.txt", "..%2foutside.txt", "../home2/x.txt", "/etc/passwd", ".ssh/id",
                  "Docs/../.ssh/id", "link.txt", "keys/id", "a.txt%00", "%2fetc/passwd"):
            for k in "fvt":
                s, _, d = self.req("GET", f"/{k}/{p}"); self.assertEqual(s, 404, p); self.assertNotIn(b"SECRET", d)
        d = self.req("GET", "/b/")[2]
        self.assertIn(b"a.txt", d)
        for n in (b".ssh", b"link.txt", b"keys"): self.assertNotIn(n, d)
    def test_download_and_range(self):
        self.assertEqual(self.req("GET", "/f/a.txt")[2], b"0123456789")
        for r, want in (("bytes=2-4", b"234"), ("bytes=7-", b"789"), ("bytes=-2", b"89"), ("bytes=0-99", b"0123456789")):
            s, _, d = self.req("GET", "/f/a.txt", headers={"Range": r}); self.assertEqual((s, d), (206, want))
        self.assertEqual(self.req("GET", "/f/a.txt", headers={"Range": "bytes=50-"})[0], 416)
        self.assertTrue(self.req("GET", "/f/x.html")[1]["Content-Disposition"].startswith("attachment"))
    def test_odd_names(self):
        d = self.req("GET", "/b/Docs/")[2].decode(); self.assertIn("&lt;b&gt; &amp;", d); self.assertNotIn("<b> &", d)
        self.assertEqual(self.req("GET", "/f/Docs/" + quote("<b> & #é?.txt"))[2], b"odd")
    def test_upload(self):
        big = os.urandom(3_000_000)
        self.assertEqual(self.req("PUT", "/u/Docs/?name=n.bin", big)[0], 201)
        self.assertEqual(self.req("PUT", "/u/Docs/?name=n.bin", b"two")[2], b"n_2.bin")
        self.assertEqual(pathlib.Path(self.root, "Docs/n.bin").read_bytes(), big)
        for n in ("..%2Fz", ".hid", "", "%00"): self.assertEqual(self.req("PUT", "/u/?name=" + n, b"z")[0], 400)
        self.assertEqual(self.req("PUT", "/u/.ssh/?name=z", b"z")[0], 404)
        self.assertEqual([f for f in os.listdir(self.root + "/Docs") if f.startswith(".")], [])
    def test_full_disk_refused(self):
        qs.KEEP_FREE, old = 1 << 60, qs.KEEP_FREE
        try: self.assertEqual(self.req("PUT", "/u/?name=z", bytes(5_000_000))[::2], (507, b"Not enough space"))
        finally: qs.KEEP_FREE = old
    def test_no_delete(self):
        self.assertEqual(self.req("DELETE", "/f/a.txt")[0], 501)

    def zip(self, p):
        s, h, d = self.req("GET", p); self.assertEqual(s, 200); self.assertEqual(int(h["Content-Length"]), len(d))
        z = zipfile.ZipFile(io.BytesIO(d)); self.assertIsNone(z.testzip()); return {n: z.read(n) for n in z.namelist()}
    def test_zip(self):
        pathlib.Path(self.root, "empty").touch()
        self.assertEqual(self.zip("/z/?n=a.txt&n=empty"), {"a.txt": b"0123456789", "empty": b""})
        self.assertEqual(set(self.zip("/z/?all=1")), {"a.txt", "empty", "x.html"})
        self.assertEqual(self.zip("/z/Docs/?n=" + quote("<b> & #é?.txt")), {"<b> & #é?.txt": b"odd"})
        self.assertEqual(set(self.zip("/z/?n=a.txt&n=link.txt&n=../outside.txt&n=.ssh/id&n=.ssh")), {"a.txt"})
        for p in ("/z/", "/z/?n=link.txt", "/z/?n=../outside.txt", "/z/?n=Docs"): self.assertEqual(self.req("GET", p)[0], 400, p)
        self.assertEqual(self.req("GET", "/z/.ssh/?all=1")[0], 404)
        self.assertEqual(self.req("GET", "/z/?all=1", auth=False)[0], 401)
    def test_zip_too_big(self):
        with open(self.root + "/huge", "wb") as f: f.truncate(5_000_000_000)
        self.assertEqual(self.req("GET", "/z/?n=huge")[0], 400)
    def test_photo_link(self):
        go = lambda: self.req("GET", "/?k=" + self.share.code + "&p", auth=False)[1]["Location"]
        self.assertEqual(go(), "/p/"); self.assertIn(b"No photos yet", self.req("GET", "/p/")[2])
    def test_photos_from_every_app(self):
        made = ["Pictures/DCIM/One/same.jpg", "Pictures/DCIM/Two/same.jpg", "Pictures/top é.PNG"]
        for i, f in enumerate(made + ["Pictures/.hid/h.jpg", "Pictures/note.txt", "Docs/d.jpg"]):
            q = pathlib.Path(self.root, f); q.parent.mkdir(parents=True, exist_ok=True); q.write_bytes(f.encode()); os.utime(q, (1e9 + i, 1e9 + i))
        os.symlink(os.path.dirname(self.root) + "/outside.txt", self.root + "/Pictures/out.jpg")
        self.assertEqual([n for n, _ in self.share.photos()], made[::-1])
        self.assertEqual(self.zip("/z/?photos=1&all=1"), {f: f.encode() for f in made})
        self.assertEqual(set(self.zip("/z/?photos=1&n=" + quote(made[0]) + "&n=Docs/d.jpg&n=.ssh/id")), {made[0]})
        d = self.req("GET", "/v/" + quote(made[1], safe="") + "?p")[2].decode()
        for m in (made[0], made[2]): self.assertIn(f'/v/{quote(m, safe="")}?p', d)
        self.assertEqual(self.req("GET", "/p/", auth=False)[0], 401)
    def test_idle(self):
        self.assertFalse(self.share.idle()); self.share.used -= qs.IDLE_STOP + 1; self.assertTrue(self.share.idle())
        self.req("GET", "/b/", auth=False); self.req("GET", "/?k=BAD", auth=False); self.assertTrue(self.share.idle())
        self.req("GET", "/b/"); self.assertFalse(self.share.idle())

@unittest.skipUnless(importlib.util.find_spec("evdev") and importlib.util.find_spec("PIL"), "needs evdev and Pillow (run on the device)")
class Screen(unittest.TestCase):
    """Runs the real app loop with a pretend screen and keyboard."""
    def test_keys_and_idle_stop(self):
        from types import SimpleNamespace as NS
        from evdev import ecodes as ec
        rd, wr = os.pipe(); shown, seen, real = [], [], qs.draw_screen
        def draw(*a, **k): seen.append(a); return real(*a, **k)
        key = NS(fileno=lambda: rd, read=lambda: [NS(type=ec.EV_KEY, value=1, code=c) for c in os.read(rd, 9)])
        def wait(f):
            end = time.monotonic() + 15
            while not (seen and f(seen[-1])):
                if time.monotonic() > end: raise AssertionError(seen[-1:])
                time.sleep(0.05)
        def alive(port):
            try: http.client.HTTPConnection("127.0.0.1", port, timeout=3).connect(); return True
            except OSError: return False
        errors = []
        def drive():
            try:
                wait(lambda a: not a[6]); first = seen[-1]; self.assertTrue(alive(first[1]))
                os.write(wr, bytes([ec.KEY_P])); wait(lambda a: a[5])
                qs.IDLE_STOP = 0.5; wait(lambda a: a[6]); self.assertFalse(alive(first[1]))
                qs.IDLE_STOP = 600; os.write(wr, bytes([ec.KEY_A])); wait(lambda a: not a[6])
                self.assertNotEqual(seen[-1][2], first[2]); self.assertTrue(alive(seen[-1][1]))
            except BaseException as e: errors.append(e)
            os.write(wr, bytes([ec.KEY_ESC]))
        qs.Panel = lambda: NS(w=320, h=170, show=shown.append); qs.keyboards = lambda: [key]; qs.draw_screen = draw
        sys.argv = ["qr-share", "--port", "0", "--host", "127.0.0.1"]
        t = threading.Thread(target=drive); t.start(); qs.main(); t.join()
        if errors: raise errors[0]
        self.assertEqual(len(shown), len(seen))

unittest.main()
