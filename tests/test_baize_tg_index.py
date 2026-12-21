import os, sys, tempfile, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import baize_tg_index as B

class TestIndex(unittest.TestCase):
    def setUp(self):
        self.conn = B.db(os.path.join(tempfile.mkdtemp(), "t.db"))
    def approved(self, name="AI Agent 社区", url="https://t.me/ai_agent_demo"):
        rid = B.submit(self.conn, name, url, "group", "ai-agents", "zh",
                       "Agent 开发交流", "ai,agent", permission=True)
        B.review(self.conn, rid, "approve")
        return rid
    def test_submit_review_search(self):
        rid = B.submit(self.conn, "AI Agent 社区", "https://t.me/ai_agent_demo", "group",
                       "ai-agents", "zh", "Agent 开发交流", "ai,agent", permission=True)
        self.assertEqual(B.search(self.conn, "Agent")["total"], 0)  # pending 不可见
        B.review(self.conn, rid, "approve")
        self.assertEqual(B.search(self.conn, "Agent")["total"], 1)
    def test_permission_and_duplicate(self):
        with self.assertRaises(ValueError):
            B.submit(self.conn, "x频道", "https://t.me/x1", permission=False)
        B.submit(self.conn, "频道一", "https://t.me/dup1", permission=True)
        with self.assertRaises(ValueError):
            B.submit(self.conn, "频道二", "https://t.me/dup1", permission=True)
    def test_seed_expanded_official(self):
        n = B.seed(self.conn)
        self.assertGreaterEqual(n, 45)
        urls = [s[1] for s in B.SEED]
        self.assertEqual(len(urls), len(set(urls)))  # 无重复
        self.assertTrue(all(B.valid_url(u) for u in urls))
        cats = {s[3] for s in B.SEED}
        self.assertEqual(cats, {c[0] for c in B.CATEGORIES})  # 五大分类都有种子
        self.assertGreater(B.search(self.conn, "外贸")["total"], 3)
    def test_order_pay_confirm_sponsored(self):
        rid = self.approved()
        no = B.create_order(self.conn, "keyword-7", rid, "广告主", "tg:x", "AI")
        self.assertTrue(no.startswith("BZAD-"))
        self.assertEqual(B.search(self.conn, "AI")["sponsored"], [])  # 未付款不开通
        o = B.confirm_order(self.conn, no, "admin", "截图核验")
        self.assertEqual(o["status"], "paid_active")
        sp = B.search(self.conn, "AI")["sponsored"]
        self.assertTrue(sp and "Sponsored" in sp[0]["label"])
        st = B.stats(self.conn)
        self.assertEqual(st["orders_paid"], 1)
        self.assertEqual(st["revenue_confirmed_cny"], 299)
        with self.assertRaises(ValueError):
            B.confirm_order(self.conn, no)  # 不能重复开通
    def test_order_guards(self):
        rid = B.submit(self.conn, "待审频道", "https://t.me/pending1", permission=True)
        with self.assertRaises(ValueError):
            B.create_order(self.conn, "keyword-7", rid, keyword="AI")  # 未审核不能买推荐
        rid2 = self.approved("频道二", "https://t.me/ok2")
        with self.assertRaises(ValueError):
            B.create_order(self.conn, "keyword-7", rid2)  # 关键词必填
        with self.assertRaises(ValueError):
            B.create_order(self.conn, "nope", rid2)
        no = B.create_order(self.conn, "verify-99", rid2)
        o = B.confirm_order(self.conn, no)
        self.assertEqual(o["status"], "paid_done")
        self.assertEqual(B.stats(self.conn)["ads_active"], 0)
    def test_order_expire_and_cancel(self):
        rid = self.approved()
        no = B.create_order(self.conn, "category-7", rid, "广告主")
        B.confirm_order(self.conn, no)
        past = int(time.time()) - 10
        self.conn.execute("UPDATE orders SET expires_at=? WHERE order_no=?", (past, no))
        self.conn.execute("UPDATE ad_campaigns SET ends_at=?", (past,))
        self.conn.commit()
        B.expire_orders(self.conn)
        self.assertEqual(B.get_order(self.conn, no)["status"], "completed")
        self.assertEqual(B.search(self.conn, "AI", "ai-agents")["sponsored"], [])
    def test_bot_text_and_callback(self):
        B.seed(self.conn)
        self.assertIn("BAIZE", B.handle_text(self.conn, "/start"))
        self.assertIn("OpenAI", B.handle_text(self.conn, "/search OpenAI"))
        self.assertIn("无管理员权限", B.handle_text(self.conn, "/admin", uid="9", admins={"1"}))
        admin = B.handle_text(self.conn, "/admin", uid="1", admins={"1"})
        self.assertIn("已审核资源：", admin); self.assertIn("已核验收入：¥", admin)
        self.assertNotIn("resources_approved", admin); self.assertNotIn("{'", admin)
        self.assertIn("12345", B.handle_text(self.conn, "/myid", uid="12345"))
        self.assertIn("¥299", B.handle_text(self.conn, "/plans"))
        self.assertIn("¥199", B.handle_callback(self.conn, "plans"))
        rid = self.approved("下单频道", "https://t.me/order1")
        reply = B.handle_text(self.conn, f"/order keyword-7 | {rid} | AI", uid="7")
        self.assertIn("BZAD-", reply); self.assertIn("afdian.com/a/opcbaize", reply)
        no = reply.split("订单 ")[1].split("，")[0]
        self.assertIn("pending_payment", B.handle_text(self.conn, f"/orderstatus {no}"))
        self.assertIn("已核验开通", B.handle_text(self.conn, f"/admin confirm {no}", uid="1", admins={"1"}))
        self.assertIn("paid_active", B.handle_text(self.conn, f"/orderstatus {no}"))
    def test_web_render_and_admin(self):
        B.seed(self.conn)
        page = B.render(self.conn, "AI", "")
        self.assertIn("付费推荐位", page); self.assertIn("afdian.com/a/opcbaize", page)
        self.assertIn("Sponsored", B.render(self.conn, "", ""))  # 推广说明文案
        self.assertIn("BAIZE 后台", B.admin_page(self.conn, "k"))

if __name__ == "__main__":
    unittest.main()

class TestMaintain(unittest.TestCase):
    def test_maintain_seed_sync_and_report(self):
        conn = B.db(os.path.join(tempfile.mkdtemp(), 'm.db'))
        r = B.maintain(conn)
        self.assertEqual(r["seed_added"], 48)
        self.assertEqual(r["stats"]["resources_approved"], 48)
        self.assertTrue(r["manual_recheck_due"])  # 未联网时种子列待核验
        r2 = B.maintain(conn)
        self.assertEqual(r2["seed_added"], 0)  # 幂等，不重复收录
    def test_check_seed_url_rejects_private(self):
        self.assertEqual(B._check_seed_url("https://127.0.0.1/admin"), "invalid")
        self.assertEqual(B._check_seed_url("http://example.com"), "invalid")
