"""攻击用例实测：SQL注入/XSS/SSRF/CSRF/爆破/限流/大包/枚举/响应头。"""
import os, sys, tempfile, threading, time, unittest, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import baize_tg_index as B

class TestUnitSecurity(unittest.TestCase):
    def setUp(self):
        B.LIMITER.reset()
        self.conn = B.db(os.path.join(tempfile.mkdtemp(), "t.db"))
        B.seed(self.conn)
    def test_sql_injection(self):
        for payload in ("' OR 1=1--", "AI'; DROP TABLE resources;--", "' UNION SELECT * FROM orders--"):
            self.assertEqual(B.search(self.conn, payload)["total"], 0)
        self.assertGreater(B.stats(self.conn)["resources_approved"], 40)  # 表还在
        self.assertIsNone(B.get_order(self.conn, "BZAD-1' OR '1'='1"))
    def test_ssrf_and_url_attacks(self):
        bad = ["https://127.0.0.1/admin", "https://10.0.0.1/", "https://192.168.1.1/",
               "https://169.254.169.254/latest/meta-data/", "https://[::1]/",
               "https://localhost/", "https://foo.local/", "https://user:pass@t.me/x",
               "https://t.me:8443/x", "javascript:alert(1)", "http://t.me/x",
               "https://t.me/x\r\nSet-Cookie: evil=1", "https://t.me/x y"]
        for u in bad:
            self.assertFalse(B.valid_url(u), u)
            with self.assertRaises(ValueError):
                B.submit(self.conn, "攻击频道", u, permission=True)
        self.assertTrue(B.valid_url("https://t.me/example"))
    def test_xss_escaped_in_render(self):
        rid = B.submit(self.conn, "<script>alert(1)</script>", "https://t.me/xss1",
                       description="<img src=x onerror=alert(2)>", tags="xss", permission=True)
        B.review(self.conn, rid, "approve")
        page = B.render(self.conn, "xss", "")
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("onerror=alert(2)>", page.replace("&gt;", ""))
    def test_input_validation(self):
        with self.assertRaises(ValueError): B.search(self.conn, "x" * 81)
        with self.assertRaises(ValueError): B.search(self.conn, "AI", category="nope")
        self.assertLessEqual(len(B.search(self.conn, "", limit=99999)["results"]), 50)
        with self.assertRaises(ValueError): B.report(self.conn, 999999, "不存在的资源举报")
        with self.assertRaises(ValueError):
            B.submit(self.conn, "频道", "https://t.me/lang1", language="zh;DROP", permission=True)
    def test_session_and_csrf(self):
        key = "a-very-long-admin-key-123"
        sess = B.make_session(key)
        self.assertTrue(B.valid_session(key, sess))
        self.assertFalse(B.valid_session(key, sess[:-2] + "ff"))       # 篡改签名
        self.assertFalse(B.valid_session("wrong-key-wrong-key", sess))  # 错口令
        self.assertFalse(B.valid_session(key, "1.abc.def"))             # 过期
        self.assertNotEqual(B.csrf_token(key, sess), B.csrf_token(key, B.make_session(key)))
    def test_rate_limiter_and_redact(self):
        lim = B.RateLimiter()
        self.assertTrue(all(lim.allow("k", 3, 60) for _ in range(3)))
        self.assertFalse(lim.allow("k", 3, 60))
        os.environ["BOT_TOKEN"] = "123456:SECRETTOKEN"
        try: self.assertNotIn("SECRETTOKEN", B.redact("err bot123456:SECRETTOKEN x"))
        finally: del os.environ["BOT_TOKEN"]
    def test_audit_log(self):
        rid = B.submit(self.conn, "审计频道", "https://t.me/audit1", permission=True)
        B.review(self.conn, rid, "approve", "admin-x")
        actions = [r[0] for r in self.conn.execute("SELECT action FROM audit_log")]
        self.assertIn("submit", actions); self.assertIn("review:approve", actions)

class TestHttpSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        os.environ["BAIZE_DB"] = os.path.join(cls.tmp, "web.db")
        os.environ["BAIZE_ADMIN_KEY"] = "test-admin-key-0123456789"
        B.DB_PATH = os.environ["BAIZE_DB"]
        B.LIMITER.reset()
        # 复用 serve 的 handler：起线程跑 serve 到随机端口
        cls.port = 18766
        cls.thread = threading.Thread(target=B.serve, args=(cls.port, "127.0.0.1"), daemon=True)
        cls.thread.start(); time.sleep(1.5)
        cls.base = f"http://127.0.0.1:{cls.port}"
    def req(self, path, data=None, headers=None, method=None):
        r = urllib.request.Request(self.base + path, data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, resp.headers, resp.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode()
    def form(self, path, body, headers=None):
        h = {"Content-Type": "application/x-www-form-urlencoded"}; h.update(headers or {})
        return self.req(path, body.encode(), h)
    def test_security_headers_and_no_version_leak(self):
        code, h, _ = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn("default-src 'self'", h["Content-Security-Policy"])
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertEqual(h["X-Frame-Options"], "DENY")
        self.assertNotIn("Python", h.get("Server", ""))
    def test_admin_requires_login_old_key_url_dead(self):
        code, _, body = self.req("/admin?key=test-admin-key-0123456789")  # 旧版 URL 口令必须失效
        self.assertIn("后台登录", body); self.assertNotIn("待审核资源", body)
        code, _, _ = self.form("/admin/action", "action=approve&rid=1")   # 未登录操作
        self.assertEqual(code, 403)
    def test_login_csrf_flow(self):
        code, h, body = self.form("/admin/login", "password=test-admin-key-0123456789")
        self.assertEqual(code, 200); self.assertIn("待审核资源", body)
        cookie = h["Set-Cookie"]; self.assertIn("HttpOnly", cookie); self.assertIn("SameSite=Strict", cookie)
        sess = cookie.split(";")[0]
        code, _, _ = self.form("/admin/action", "action=approve&rid=1", {"Cookie": sess})  # 无 CSRF
        self.assertEqual(code, 403)
        code, _, _ = self.form("/admin/action", "action=approve&rid=1&csrf=deadbeef", {"Cookie": sess})
        self.assertEqual(code, 403)
    def test_login_bruteforce_rate_limited(self):
        B.LIMITER.reset()
        codes = [self.form("/admin/login", "password=wrong")[0] for _ in range(7)]
        self.assertIn(429, codes)
        B.LIMITER.reset()
    def test_oversized_body_and_bad_content_type(self):
        code, _, _ = self.form("/submit", "name=" + "x" * 20000)
        self.assertEqual(code, 413)
        code, _, _ = self.req("/submit", b"{}", {"Content-Type": "application/json"})
        self.assertEqual(code, 415)
    def test_traversal_and_methods(self):
        self.assertEqual(self.req("/../baize_tg_index.py")[0], 404)
        self.assertEqual(self.req("/%2e%2e/%2e%2e/etc/passwd")[0], 404)
        self.assertEqual(self.req("/", method="PUT")[0], 405)
        self.assertEqual(self.req("/go/999999")[0], 404)
        self.assertEqual(self.req("/go/abc")[0], 400)
    def test_api_injection_and_order_enumeration(self):
        code, _, body = self.req("/api/search?q=%27%20OR%201%3D1--")
        self.assertEqual(code, 200); self.assertIn('"total": 0', body)
        code, _, body = self.req("/order?no=BZAD-00000000")
        self.assertIn("订单不存在", body)

if __name__ == "__main__":
    unittest.main()
