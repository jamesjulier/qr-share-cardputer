"""Run: python3 test_qr_share.py  (no device needed)"""
import http.client, importlib.util, os, pathlib, tempfile, unittest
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
        try: self.assertEqual(self.req("PUT", "/u/?name=z", b"z")[0], 507)
        finally: qs.KEEP_FREE = old
    def test_no_delete(self):
        self.assertEqual(self.req("DELETE", "/f/a.txt")[0], 501)
unittest.main()
