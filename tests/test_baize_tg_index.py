import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import baize_tg_index as B

class TestIndex(unittest.TestCase):
    def setUp(self):
        self.conn = B.db(os.path.join(tempfile.mkdtemp(), "t.db"))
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
    def test_sponsored_labelled_and_stats(self):
        B.seed(self.conn)
        rid = B.search(self.conn, "AI")["results"][0]["id"]
        B.create_ad(self.conn, rid, "广告主", "keyword", "AI", 299, 7)
        sp = B.search(self.conn, "AI")["sponsored"]
        self.assertTrue(sp and "Sponsored" in sp[0]["label"])
        self.assertGreater(B.stats(self.conn)["resources_approved"], 5)
    def test_bot_text(self):
        B.seed(self.conn)
        self.assertIn("BAIZE", B.handle_text(self.conn, "/start"))
        self.assertIn("OpenAI", B.handle_text(self.conn, "/search OpenAI"))
        self.assertIn("无管理员权限", B.handle_text(self.conn, "/admin", uid="9", admins={"1"}))

if __name__ == "__main__":
    unittest.main()
