import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import baize_tg_index as b

class DashboardTest(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db"); os.close(fd)
        self.conn = b.db(self.path); b.seed(self.conn)
    def tearDown(self):
        self.conn.close(); os.unlink(self.path)

    def test_dashboard_data_counts_only_confirmed_revenue(self):
        rid = b.submit(self.conn, "测试频道", "https://t.me/baize_dash_test", "channel",
                       "ai-agents", "zh", "dash", "ai", permission=True, submitted_by="tg:42")
        b.review(self.conn, rid, "approve")
        b.search(self.conn, "AI"); b.click(self.conn, rid, ip="1.2.3.4")
        pending = b.create_order(self.conn, "category-7", rid, "广告主甲")
        paid = b.create_order(self.conn, "keyword-7", rid, "广告主乙", keyword="AI")
        b.confirm_order(self.conn, paid, "admin")
        d = b.dashboard_data(self.conn)
        self.assertEqual(d["kpi"]["revenue_confirmed_cny"], 299)
        self.assertEqual(d["kpi"]["revenue_pending_cny"], 199)
        self.assertEqual(d["kpi"]["orders_total"], 2)
        self.assertGreaterEqual(d["kpi"]["submitters"], 1)
        self.assertEqual(len(d["trend"]["searches"]), 14)
        self.assertEqual(sum(x["value"] for x in d["trend"]["revenue_cny"]), 299)
        self.assertTrue(d["resources_by_category"])
        self.assertEqual(d["recent_orders"][0]["order_no"], paid)

    def test_admin_page_renders_charts_and_escapes(self):
        b.submit(self.conn, "<script>alert(1)</script>", "https://t.me/baize_xss_dash",
                 "channel", "ai-agents", "zh", "x", "ai", permission=True)
        page = b.admin_page(self.conn, csrf="test-csrf")
        for text in ("后台数据看板", "已核验收入", "搜索趋势", "资源分类分布",
                     "收入构成", "点击 Top 10", "/admin/dashboard.json"):
            self.assertIn(text, page)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)

    def test_empty_dashboard_ok(self):
        fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
        try:
            conn = b.db(path); d = b.dashboard_data(conn)
            self.assertEqual(d["kpi"]["revenue_confirmed_cny"], 0)
            self.assertIn("暂无订单", b.admin_page(conn))
            conn.close()
        finally:
            os.unlink(path)

if __name__ == "__main__":
    unittest.main()
