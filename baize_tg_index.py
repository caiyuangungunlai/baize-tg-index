#!/usr/bin/env python3
"""BAIZE TG INDEX — 白泽全球资源索引 (Project 001)

Zero-config, stdlib-only runnable product:
  python3 baize_tg_index.py demo      # seed + search demo
  python3 baize_tg_index.py serve     # web UI http://127.0.0.1:8766
  python3 baize_tg_index.py bot       # Telegram bot (needs BOT_TOKEN env)
  python3 baize_tg_index.py search "AI Agent"
  python3 baize_tg_index.py submit --name X --url https://t.me/x --category ai-agents
  python3 baize_tg_index.py admin list|approve <id>|reject <id>
  python3 baize_tg_index.py stats

Compliance by design: no scraping, owner/authorized submission only,
manual review, sponsored results always labelled, search stats store
query hashes only.
"""
import argparse, hashlib, html, json, os, re, sqlite3, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

DB_PATH = os.environ.get("BAIZE_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "baize_tg_index.db"))
CATEGORIES = [
    ("ai-agents", "AI & Agents", "AI 产品、Agent、自动化社区"),
    ("web3", "Web3 & Blockchain", "Web3 官方项目与开发者社区"),
    ("global-business", "Global Business", "跨境电商、外贸、商业合作"),
    ("developer-tools", "Developer Tools", "GitHub 项目、API、SaaS"),
    ("knowledge", "Knowledge & Communities", "行业研究、专业社群"),
]
TYPES = ("channel", "group", "bot", "website", "tool", "project")
# Demo seed: well-known official public resources, editorial submission.
SEED = [
    ("OpenAI", "https://openai.com", "website", "ai-agents", "en", "AI research and products, official site", "ai,llm,agent"),
    ("Anthropic", "https://www.anthropic.com", "website", "ai-agents", "en", "Claude AI, official site", "ai,llm,claude"),
    ("Hugging Face", "https://huggingface.co", "website", "ai-agents", "en", "Open ML models and datasets hub", "ai,models,open-source"),
    ("Ethereum.org", "https://ethereum.org", "website", "web3", "en", "Ethereum official portal and docs", "web3,ethereum,developer"),
    ("Binance Academy", "https://academy.binance.com", "website", "web3", "en", "Crypto education, official", "web3,education,crypto"),
    ("GitHub", "https://github.com", "website", "developer-tools", "en", "Code hosting and open source", "git,open-source,developer"),
    ("Telegram Bots API", "https://core.telegram.org/bots/api", "website", "developer-tools", "en", "Official Telegram Bot API docs", "telegram,bot,api"),
    ("Supabase", "https://supabase.com", "website", "developer-tools", "en", "Postgres backend platform", "database,postgres,backend"),
    ("Alibaba.com", "https://www.alibaba.com", "website", "global-business", "en", "Global B2B trade marketplace", "export,trade,b2b,外贸"),
    ("Made-in-China", "https://www.made-in-china.com", "website", "global-business", "en", "Chinese manufacturers B2B platform", "export,manufacturing,外贸"),
    ("白泽全球商业增长", "https://github.com/caiyuangungunlai/baize-global-growth", "project", "global-business", "zh", "AI 全球买家开发引擎，开源工具", "外贸,获客,ai,buyer"),
    ("arXiv", "https://arxiv.org", "website", "knowledge", "en", "Open research preprints", "research,papers,知识"),
]

def db(path=None):
    conn = sqlite3.connect(path or DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS categories(slug TEXT PRIMARY KEY,name TEXT,description TEXT);
    CREATE TABLE IF NOT EXISTS resources(
      id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,url TEXT UNIQUE NOT NULL,
      resource_type TEXT NOT NULL,category TEXT,language TEXT DEFAULT 'en',
      description TEXT,tags TEXT DEFAULT '',permission_confirmed INTEGER DEFAULT 0,
      source_method TEXT DEFAULT 'owner_submission',
      status TEXT DEFAULT 'pending',submitted_by TEXT,
      approved_by TEXT,approved_at INTEGER,created_at INTEGER);
    CREATE TABLE IF NOT EXISTS ad_campaigns(
      id INTEGER PRIMARY KEY AUTOINCREMENT,resource_id INTEGER,advertiser TEXT,
      placement TEXT,keyword TEXT,price REAL DEFAULT 0,currency TEXT DEFAULT 'CNY',
      status TEXT DEFAULT 'active',starts_at INTEGER,ends_at INTEGER,
      impressions INTEGER DEFAULT 0,clicks INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS search_events(id INTEGER PRIMARY KEY AUTOINCREMENT,query_hash TEXT,result_count INTEGER,created_at INTEGER);
    CREATE TABLE IF NOT EXISTS click_events(id INTEGER PRIMARY KEY AUTOINCREMENT,resource_id INTEGER,campaign_id INTEGER,created_at INTEGER);
    CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY AUTOINCREMENT,resource_id INTEGER,reason TEXT,status TEXT DEFAULT 'open',created_at INTEGER);
    """)
    for slug, name, desc in CATEGORIES:
        conn.execute("INSERT OR IGNORE INTO categories VALUES(?,?,?)", (slug, name, desc))
    conn.commit()
    return conn

def valid_url(u):
    p = urlparse(u or "")
    return p.scheme == "https" and bool(p.netloc) and "." in p.netloc

def submit(conn, name, url, resource_type="channel", category="ai-agents", language="zh",
           description="", tags="", permission=False, submitted_by="web"):
    if not (2 <= len(name.strip()) <= 80): raise ValueError("名称需 2-80 字")
    if not valid_url(url): raise ValueError("链接必须是有效的 https 地址")
    if resource_type not in TYPES: raise ValueError(f"类型必须是 {TYPES}")
    if category not in [c[0] for c in CATEGORIES]: raise ValueError("分类不存在")
    if not permission: raise ValueError("必须确认拥有该资源或已获得提交授权")
    try:
        cur = conn.execute(
            "INSERT INTO resources(name,url,resource_type,category,language,description,tags,permission_confirmed,submitted_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (name.strip(), url.strip(), resource_type, category, language, description[:500], tags, 1, submitted_by, int(time.time())))
        conn.commit(); return cur.lastrowid
    except sqlite3.IntegrityError:
        raise ValueError("该链接已收录/已提交，请勿重复提交")

def review(conn, rid, action, admin="admin"):
    status = {"approve": "approved", "reject": "rejected", "suspend": "suspended"}[action]
    cur = conn.execute("UPDATE resources SET status=?,approved_by=?,approved_at=? WHERE id=?",
                       (status, admin, int(time.time()), rid))
    conn.commit()
    if cur.rowcount == 0: raise ValueError("资源不存在")
    return status

def search(conn, query="", category=None, limit=10, offset=0, log=True):
    q = (query or "").strip()
    if q and not (1 <= len(q) <= 80): raise ValueError("关键词长度 1-80")
    rows = conn.execute("SELECT * FROM resources WHERE status='approved'").fetchall()
    def score(r):
        s = 0; hay = f"{r['name']} {r['description'] or ''} {r['tags'] or ''}".lower()
        for w in re.split(r"\s+", q.lower()):
            if w and w in r["name"].lower(): s += 5
            elif w and w in hay: s += 2
        return s
    out = [r for r in rows if (not category or r["category"] == category) and (not q or score(r) > 0)]
    out.sort(key=lambda r: (-score(r), -(r["created_at"] or 0)))
    total = len(out); page = out[offset:offset + limit]
    if log:
        conn.execute("INSERT INTO search_events(query_hash,result_count,created_at) VALUES(?,?,?)",
                     (hashlib.sha256(q.lower().encode()).hexdigest()[:16], total, int(time.time())))
        conn.commit()
    sponsored = sponsored_for(conn, q, category)
    return {"total": total, "results": [dict(r) for r in page], "sponsored": sponsored}

def sponsored_for(conn, query="", category=None):
    now = int(time.time())
    rows = conn.execute(
        """SELECT a.id campaign_id,a.placement,a.keyword,r.* FROM ad_campaigns a
           JOIN resources r ON r.id=a.resource_id
           WHERE a.status='active' AND r.status='approved'
             AND (a.starts_at IS NULL OR a.starts_at<=?) AND (a.ends_at IS NULL OR a.ends_at>=?)""",
        (now, now)).fetchall()
    out = []
    for r in rows:
        if r["placement"] == "keyword" and r["keyword"] and r["keyword"].lower() not in (query or "").lower(): continue
        if r["placement"] == "category" and category and r["category"] != category: continue
        d = dict(r); d["sponsored"] = True; d["label"] = "Sponsored · 商业推广"
        conn.execute("UPDATE ad_campaigns SET impressions=impressions+1 WHERE id=?", (r["campaign_id"],))
        out.append(d)
    conn.commit(); return out

def create_ad(conn, resource_id, advertiser, placement="category", keyword="", price=199, days=7):
    if placement not in ("category", "keyword", "homepage", "sponsored_post"): raise ValueError("广告位不存在")
    now = int(time.time())
    cur = conn.execute("INSERT INTO ad_campaigns(resource_id,advertiser,placement,keyword,price,starts_at,ends_at) VALUES(?,?,?,?,?,?,?)",
                       (resource_id, advertiser, placement, keyword, price, now, now + days * 86400))
    conn.commit(); return cur.lastrowid

def click(conn, resource_id, campaign_id=None):
    conn.execute("INSERT INTO click_events(resource_id,campaign_id,created_at) VALUES(?,?,?)",
                 (resource_id, campaign_id, int(time.time())))
    if campaign_id: conn.execute("UPDATE ad_campaigns SET clicks=clicks+1 WHERE id=?", (campaign_id,))
    conn.commit()

def report(conn, resource_id, reason):
    cur = conn.execute("INSERT INTO reports(resource_id,reason,created_at) VALUES(?,?,?)",
                       (resource_id, reason[:300], int(time.time()))); conn.commit(); return cur.lastrowid

def stats(conn):
    one = lambda sql: conn.execute(sql).fetchone()[0]
    return {"resources_approved": one("SELECT COUNT(*) FROM resources WHERE status='approved'"),
            "resources_pending": one("SELECT COUNT(*) FROM resources WHERE status='pending'"),
            "searches": one("SELECT COUNT(*) FROM search_events"),
            "clicks": one("SELECT COUNT(*) FROM click_events"),
            "ads_active": one("SELECT COUNT(*) FROM ad_campaigns WHERE status='active'"),
            "reports_open": one("SELECT COUNT(*) FROM reports WHERE status='open'")}

def seed(conn):
    n = 0
    for name, url, typ, cat, lang, desc, tags in SEED:
        try:
            rid = submit(conn, name, url, typ, cat, lang, desc, tags, permission=True, submitted_by="editorial")
            conn.execute("UPDATE resources SET source_method='editorial_submission' WHERE id=?", (rid,))
            review(conn, rid, "approve", "editorial"); n += 1
        except ValueError: pass
    return n

# ---------- Web UI ----------
PAGE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BAIZE TG INDEX｜白泽全球资源索引</title>
<style>body{font-family:system-ui;background:#FAF6EE;color:#4A3F33;margin:0;padding:24px;max-width:860px;margin:auto}
h1{color:#5A4A38}.gold{color:#B28D3E}input,select,textarea{padding:10px;border:1px solid #d8c9a8;border-radius:8px;width:100%;box-sizing:border-box;margin:4px 0}
button{background:#B28D3E;color:#fff;border:0;padding:10px 22px;border-radius:8px;cursor:pointer}
.card{background:#fff;border:1px solid #e8dcc0;border-radius:12px;padding:14px;margin:10px 0}
.tag{background:#f3e9d2;border-radius:20px;padding:2px 10px;font-size:12px}.sp{color:#B28D3E;font-weight:700}
a{color:#8a6d2f}</style></head><body>
<h1>BAIZE TG INDEX</h1><p class="gold">白泽全球资源索引 · AI / Web3 / 全球商业 / 开发者 / 知识</p>
<p>只收录经授权提交、人工审核的公开资源。商业推广明确标记 Sponsored。</p>
<form method="get" action="/"><input name="q" placeholder="搜索 AI Agent、外贸、Web3…" value="{q}">
<select name="cat"><option value="">全部分类</option>{cats}</select><button>搜索</button></form>
{results}
<h2>提交资源（免费收录，人工审核）</h2>
<form method="post" action="/submit">
<input name="name" placeholder="资源名称" required><input name="url" placeholder="https:// 官方链接" required>
<select name="category">{cats2}</select>
<select name="type"><option>channel</option><option>group</option><option>bot</option><option>website</option><option>tool</option><option>project</option></select>
<textarea name="description" placeholder="简介"></textarea><input name="tags" placeholder="标签，逗号分隔">
<label><input type="checkbox" name="permission" style="width:auto"> 我拥有该资源或已获得提交及展示授权，内容合法合规</label><br>
<button>提交审核</button></form>
<p>商务合作：分类推荐 ¥199/7天 · 关键词推荐 ¥299/7天 · 首页精选 ¥599/30天（测试价）</p>
<p id="msg">{msg}</p></body></html>"""

def render(conn, q="", cat="", msg=""):
    cats = "".join(f'<option value="{s}"{" selected" if cat==s else ""}>{n}</option>' for s, n, _ in CATEGORIES)
    res = search(conn, q, cat or None, limit=20)
    cards = ""
    for r in res["sponsored"]:
        cards += f'<div class="card"><span class="sp">{r["label"]}</span> <a href="{html.escape(r["url"])}">{html.escape(r["name"])}</a><p>{html.escape(r["description"] or "")}</p></div>'
    for r in res["results"]:
        cards += (f'<div class="card"><a href="{html.escape(r["url"])}"><b>{html.escape(r["name"])}</b></a> '
                  f'<span class="tag">{r["category"]}</span> <span class="tag">{r["resource_type"]}</span>'
                  f'<p>{html.escape(r["description"] or "")}</p></div>')
    if not cards: cards = "<p>暂无匹配的已审核资源，欢迎提交。</p>"
    return (PAGE.replace("{q}", html.escape(q)).replace("{cats2}", cats)
            .replace("{cats}", cats).replace("{results}", cards).replace("{msg}", html.escape(msg)))

def serve(port=8766):
    conn = db(); seed(conn)
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def send_html(self, body):
            b = body.encode(); self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(b)))
            self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            p = parse_qs(urlparse(self.path).query)
            self.send_html(render(conn, p.get("q", [""])[0], p.get("cat", [""])[0]))
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            p = parse_qs(self.rfile.read(n).decode())
            g = lambda k: p.get(k, [""])[0]
            try:
                rid = submit(conn, g("name"), g("url"), g("type"), g("category"), "zh", g("description"), g("tags"), permission=bool(g("permission")))
                msg = f"✅ 已提交，审核编号 BZ-{rid}，状态 Pending，人工审核通过后进入搜索。"
            except ValueError as e: msg = f"⚠️ {e}"
            self.send_html(render(conn, "", "", msg))
    print(f"BAIZE TG INDEX web: http://127.0.0.1:{port}")
    HTTPServer(("127.0.0.1", port), H).serve_forever()

# ---------- Telegram Bot (stdlib long polling) ----------
def run_bot():
    import urllib.request
    token = os.environ.get("BOT_TOKEN", "")
    if not token:
        print("未设置 BOT_TOKEN。请先在 Telegram 找 @BotFather 创建机器人，再运行：\n  BOT_TOKEN=你的token ADMIN_IDS=你的TG数字ID python3 baize_tg_index.py bot\n本地演示无需 Token：python3 baize_tg_index.py demo / serve")
        return 1
    admins = {x.strip() for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip()}
    conn = db(); seed(conn); offset = 0
    api = lambda m, **kw: json.loads(urllib.request.urlopen(urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{m}", data=json.dumps(kw).encode(),
        headers={"Content-Type": "application/json"}), timeout=35).read())
    print("BAIZE TG INDEX bot polling…")
    while True:
        try: updates = api("getUpdates", offset=offset, timeout=30).get("result", [])
        except Exception as e: print("poll error", e); time.sleep(3); continue
        for u in updates:
            offset = u["update_id"] + 1
            msg = u.get("message") or {}; text = (msg.get("text") or "").strip()
            chat = (msg.get("chat") or {}).get("id"); uid = str((msg.get("from") or {}).get("id", ""))
            if not chat or not text: continue
            reply = handle_text(conn, text, uid, admins)
            if reply: api("sendMessage", chat_id=chat, text=reply, disable_web_page_preview=True)

def handle_text(conn, text, uid="local", admins=()):
    if text.startswith("/start") or text.startswith("/help"):
        return ("🐉 BAIZE TG INDEX｜白泽全球资源索引\n发现 AI、Web3、全球商业、开发者与知识资源。\n\n"
                "/search 关键词 — 搜索已审核资源\n/categories — 五大分类\n"
                "/submit 名称 | https://链接 | 分类slug | 简介 — 提交资源（需授权）\n"
                "/report 资源ID 理由 — 举报\n商务合作：分类推荐¥199/7天 关键词¥299/7天 首页精选¥599/30天\n"
                "所有收录经人工审核，商业推广标记 Sponsored。")
    if text.startswith("/categories"):
        return "\n".join(f"• {n}（{s}）{d}" for s, n, d in CATEGORIES)
    if text.startswith("/search"):
        q = text[7:].strip()
        if not q: return "用法：/search AI Agent"
        r = search(conn, q, limit=10)
        lines = [f"🔎「{q}」找到 {r['total']} 条已审核资源"]
        for x in r["sponsored"]: lines.append(f"⭐ Sponsored · {x['name']}\n{x['url']}")
        for x in r["results"]: lines.append(f"• {x['name']} [{x['category']}]\n{x['description'] or ''}\n{x['url']}")
        return "\n\n".join(lines) if r["total"] or r["sponsored"] else "暂无匹配资源，欢迎 /submit 提交。"
    if text.startswith("/submit"):
        parts = [p.strip() for p in text[7:].split("|")]
        if len(parts) < 3: return "用法：/submit 名称 | https://链接 | 分类slug | 简介\n提交即确认你拥有该资源或已获授权。"
        try:
            rid = submit(conn, parts[0], parts[1], "channel", parts[2], "zh",
                         parts[3] if len(parts) > 3 else "", "", permission=True, submitted_by=uid)
            return f"✅ 已提交，审核编号 BZ-{rid}，状态 Pending。"
        except ValueError as e: return f"⚠️ {e}"
    if text.startswith("/report"):
        p = text.split(maxsplit=2)
        if len(p) < 3: return "用法：/report 资源ID 理由"
        return f"已收到举报 #{report(conn, int(p[1]), p[2])}，管理员将处理。"
    if text.startswith("/admin"):
        if uid not in admins: return "无管理员权限。"
        p = text.split()
        if len(p) >= 3 and p[1] in ("approve", "reject", "suspend"):
            return f"资源 {p[2]} 已{review(conn, int(p[2]), p[1], uid)}"
        pend = conn.execute("SELECT id,name,url FROM resources WHERE status='pending'").fetchall()
        return "待审核：\n" + ("\n".join(f"BZ-{r['id']} {r['name']} {r['url']}" for r in pend) or "无") + f"\n统计：{stats(conn)}"
    return "发送 /help 查看功能，或 /search 关键词 搜索资源。"

def main(argv=None):
    ap = argparse.ArgumentParser(description="BAIZE TG INDEX 白泽全球资源索引")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("demo"); sub.add_parser("serve"); sub.add_parser("bot"); sub.add_parser("stats"); sub.add_parser("categories")
    s = sub.add_parser("search"); s.add_argument("query", nargs="*", default=[]); s.add_argument("--category")
    sm = sub.add_parser("submit"); sm.add_argument("--name", required=True); sm.add_argument("--url", required=True)
    sm.add_argument("--category", default="ai-agents"); sm.add_argument("--type", default="channel")
    sm.add_argument("--description", default=""); sm.add_argument("--tags", default=""); sm.add_argument("--permission", action="store_true")
    ad = sub.add_parser("admin"); ad.add_argument("action", choices=["list", "approve", "reject", "suspend"]); ad.add_argument("id", nargs="?")
    a = ap.parse_args(argv); conn = db()
    if a.cmd in (None, "demo"):
        print(f"种子资源新增 {seed(conn)} 条（官方公开资源，编辑收录）")
        for q in ("AI Agent", "外贸", "Web3"):
            r = search(conn, q); print(f"\n🔎 {q}: {r['total']} 条")
            for x in r["results"][:5]: print(f"  • {x['name']} [{x['category']}] {x['url']}")
        rid = submit(conn, "示例待审频道", "https://t.me/example_baize_demo", "channel", "ai-agents", "zh", "演示提交", "ai", permission=True)
        print(f"\n提交演示 BZ-{rid} pending → 管理员审核 →", review(conn, rid, "approve"))
        create_ad(conn, rid, "示例广告主", "keyword", "AI", 299, 7)
        print("Sponsored 演示:", [x["name"] + " (" + x["label"] + ")" for x in search(conn, "AI")["sponsored"]])
        print("统计:", stats(conn)); print("\n网页版: python3 baize_tg_index.py serve → http://127.0.0.1:8766")
    elif a.cmd == "serve": serve()
    elif a.cmd == "bot": return run_bot()
    elif a.cmd == "stats": print(json.dumps(stats(conn), ensure_ascii=False, indent=2))
    elif a.cmd == "categories": print("\n".join(f"{s}  {n}  {d}" for s, n, d in CATEGORIES))
    elif a.cmd == "search":
        r = search(conn, " ".join(a.query), a.category)
        for x in r["sponsored"]: print(f"⭐ Sponsored {x['name']} {x['url']}")
        for x in r["results"]: print(f"• {x['name']} [{x['category']}] {x['url']}")
        print(f"共 {r['total']} 条")
    elif a.cmd == "submit":
        print("BZ-" + str(submit(conn, a.name, a.url, a.type, a.category, "zh", a.description, a.tags, a.permission)))
    elif a.cmd == "admin":
        if a.action == "list":
            for r in conn.execute("SELECT id,name,url,status FROM resources ORDER BY id DESC LIMIT 30"):
                print(r["id"], r["status"], r["name"], r["url"])
        else: print(review(conn, int(a.id), a.action))

if __name__ == "__main__":
    sys.exit(main() or 0)
