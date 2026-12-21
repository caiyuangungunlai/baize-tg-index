#!/usr/bin/env python3
"""BAIZE TG INDEX — 白泽全球资源索引 (Project 001) v2 能运行 · 能收钱

Zero-config, stdlib-only runnable product:
  python3 baize_tg_index.py demo      # seed + search + order→pay-confirm→Sponsored 全流程演示
  python3 baize_tg_index.py serve     # web UI http://127.0.0.1:8766 (搜索/提交/下单/后台)
  python3 baize_tg_index.py bot       # Telegram bot (needs BOT_TOKEN env, see docs/DEPLOY.md)
  python3 baize_tg_index.py plans     # 付费推荐位价目
  python3 baize_tg_index.py order create --plan keyword-7 --resource 1 --advertiser 张三 --keyword AI
  python3 baize_tg_index.py order confirm BZAD-XXXX   # 核验爱发电付款截图后开通
  python3 baize_tg_index.py stats

Money flow (honest, manual verification):
  下单生成订单号 → 爱发电付款(备注订单号) → 截图私信 → 管理员核验 confirm
  → 推荐位自动开通并标记 Sponsored → 到期自动失效。收入只统计已核验订单。

Compliance by design: no scraping, owner/authorized submission only,
manual review, sponsored results always labelled, search stats store
query hashes only. No income is promised anywhere.
"""
import argparse, csv, hashlib, hmac, html, io, ipaddress, json, os, re, secrets, sqlite3, sys, threading, time, urllib.request, urllib.error
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("BAIZE_DB", os.path.join(BASE, "baize_tg_index.db"))
AFDIAN_URL = os.environ.get("AFDIAN_URL", "https://afdian.com/a/opcbaize")
if not AFDIAN_URL.startswith("https://"): AFDIAN_URL = "https://afdian.com/a/opcbaize"  # 防 javascript: 等注入
MAX_BODY = 16384            # POST 请求体上限，防大包 DoS
ADMIN_KEY_MIN = 16          # 后台口令最短长度
SESSION_TTL = 8 * 3600

class RateLimiter:
    """滑动窗口限流（线程安全）。key 建议带 IP/用户ID。"""
    def __init__(self): self._hits = defaultdict(deque); self._lock = threading.Lock()
    def allow(self, key, limit, window):
        now = time.time()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window: q.popleft()
            if len(q) >= limit: return False
            q.append(now); return True
    def reset(self):
        with self._lock: self._hits.clear()
LIMITER = RateLimiter()

def clean_text(v, maxlen):
    """去控制字符（含 CRLF，防日志/响应头注入）并限长。"""
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(v or "")).strip()[:maxlen]

def redact(v):
    """日志脱敏：Bot Token / 口令绝不进日志。"""
    out = re.sub(r"bot\d+:[A-Za-z0-9_-]+", "bot<redacted>", str(v))
    for secret in (os.environ.get("BOT_TOKEN", ""), os.environ.get("BAIZE_ADMIN_KEY", "")):
        if secret: out = out.replace(secret, "<redacted>")
    return out

def audit(conn, actor, action, detail=""):
    try:
        conn.execute("INSERT INTO audit_log(actor,action,detail,created_at) VALUES(?,?,?,?)",
                     (clean_text(actor, 64), clean_text(action, 64), clean_text(detail, 200), int(time.time())))
        conn.commit()
    except sqlite3.Error: pass
CATEGORIES = [
    ("ai-agents", "AI & Agents", "AI 产品、Agent、自动化社区"),
    ("web3", "Web3 & Blockchain", "Web3 官方项目与开发者社区"),
    ("global-business", "Global Business", "跨境电商、外贸、商业合作"),
    ("developer-tools", "Developer Tools", "GitHub 项目、API、SaaS"),
    ("knowledge", "Knowledge & Communities", "行业研究、专业社群"),
]
TYPES = ("channel", "group", "bot", "website", "tool", "project")
# Paid plans (test prices; adjust to real traffic). verify-99 aligns with the
# ¥99 Afdian tier; ad plans are paid via Afdian custom amount + order no. note.
PLANS = {
    "verify-99":   {"name": "认证审核与资料优化", "price": 99,  "days": 0,  "placement": None,
                    "desc": "人工核验资源真实性、优化名称/简介/标签，搜索结果显示已审核"},
    "category-7":  {"name": "分类推荐 7 天",     "price": 199, "days": 7,  "placement": "category",
                    "desc": "在所属分类搜索顶部展示，标记 Sponsored"},
    "keyword-7":   {"name": "关键词推荐 7 天",   "price": 299, "days": 7,  "placement": "keyword",
                    "desc": "用户搜索指定关键词时顶部展示，标记 Sponsored"},
    "homepage-30": {"name": "首页精选 30 天",    "price": 599, "days": 30, "placement": "homepage",
                    "desc": "首页与全部搜索顶部展示 30 天，标记 Sponsored"},
    "topic-30":    {"name": "专题推广 30 天",    "price": 999, "days": 30, "placement": "sponsored_post",
                    "desc": "专题位展示 + 一次专题介绍（人工排期），标记 Sponsored"},
}
# Demo seed: well-known OFFICIAL public websites only (editorial submission,
# spot-checked 2026-12-21). Real growth comes from authorized submissions —
# never fabricate channels/groups or copy another index's database.
SEED = [
    # AI & Agents
    ("OpenAI", "https://openai.com", "website", "ai-agents", "en", "AI research and products, official site", "ai,llm,agent"),
    ("Anthropic", "https://www.anthropic.com", "website", "ai-agents", "en", "Claude AI, official site", "ai,llm,claude"),
    ("Google DeepMind", "https://deepmind.google", "website", "ai-agents", "en", "Google DeepMind official site", "ai,research,gemini"),
    ("Hugging Face", "https://huggingface.co", "website", "ai-agents", "en", "Open ML models and datasets hub", "ai,models,open-source"),
    ("LangChain", "https://www.langchain.com", "website", "ai-agents", "en", "LLM application and agent framework", "ai,agent,framework,llm"),
    ("LlamaIndex", "https://www.llamaindex.ai", "website", "ai-agents", "en", "Data framework for LLM apps, RAG", "ai,rag,llm,agent"),
    ("Ollama", "https://ollama.com", "tool", "ai-agents", "en", "Run open LLMs locally", "ai,llm,local,open-source"),
    ("OpenRouter", "https://openrouter.ai", "website", "ai-agents", "en", "One API for many LLM models", "ai,api,llm,router"),
    ("Dify", "https://dify.ai", "website", "ai-agents", "en", "Open-source LLM app platform", "ai,agent,workflow,llm"),
    ("n8n", "https://n8n.io", "tool", "ai-agents", "en", "Workflow automation platform", "automation,workflow,ai,agent"),
    # Web3
    ("Ethereum.org", "https://ethereum.org", "website", "web3", "en", "Ethereum official portal and docs", "web3,ethereum,developer"),
    ("Bitcoin.org", "https://bitcoin.org", "website", "web3", "en", "Bitcoin official community site", "web3,bitcoin,crypto"),
    ("Solana", "https://solana.com", "website", "web3", "en", "Solana official site", "web3,solana,developer"),
    ("Arbitrum", "https://arbitrum.io", "website", "web3", "en", "Arbitrum L2 official site", "web3,layer2,ethereum"),
    ("Chainlink", "https://chain.link", "website", "web3", "en", "Chainlink oracle network official", "web3,oracle,defi"),
    ("Uniswap", "https://uniswap.org", "website", "web3", "en", "Uniswap protocol official site", "web3,defi,dex"),
    ("CoinGecko", "https://www.coingecko.com", "website", "web3", "en", "Crypto market data", "web3,crypto,data,行情"),
    ("DefiLlama", "https://defillama.com", "website", "web3", "en", "DeFi TVL and protocol data", "web3,defi,data"),
    ("Etherscan", "https://etherscan.io", "website", "web3", "en", "Ethereum block explorer", "web3,ethereum,explorer"),
    ("Binance Academy", "https://academy.binance.com", "website", "web3", "en", "Crypto education, official", "web3,education,crypto"),
    # Global Business
    ("Alibaba.com", "https://www.alibaba.com", "website", "global-business", "en", "Global B2B trade marketplace", "export,trade,b2b,外贸"),
    ("Made-in-China", "https://www.made-in-china.com", "website", "global-business", "en", "Chinese manufacturers B2B platform", "export,manufacturing,外贸"),
    ("Global Sources", "https://www.globalsources.com", "website", "global-business", "en", "B2B sourcing platform and trade shows", "export,sourcing,b2b,外贸"),
    ("DHgate", "https://www.dhgate.com", "website", "global-business", "en", "Cross-border wholesale marketplace", "export,wholesale,跨境电商"),
    ("广交会 Canton Fair", "https://www.cantonfair.org.cn", "website", "global-business", "zh", "中国进出口商品交易会官方站", "外贸,展会,canton fair,export"),
    ("UN Comtrade", "https://comtradeplus.un.org", "website", "global-business", "en", "UN official global trade statistics", "外贸,数据,trade data,海关"),
    ("ITC Trade Map", "https://www.trademap.org", "website", "global-business", "en", "ITC trade statistics and market analysis", "外贸,数据,trade data,市场"),
    ("WTO", "https://www.wto.org", "website", "global-business", "en", "World Trade Organization official", "外贸,贸易规则,wto,trade"),
    ("Shopify", "https://www.shopify.com", "website", "global-business", "en", "E-commerce store platform", "跨境电商,ecommerce,独立站"),
    ("白泽全球商业增长", "https://github.com/caiyuangungunlai/baize-global-growth", "project", "global-business", "zh", "AI 全球买家开发引擎，开源工具", "外贸,获客,ai,buyer"),
    # Developer Tools
    ("GitHub", "https://github.com", "website", "developer-tools", "en", "Code hosting and open source", "git,open-source,developer"),
    ("Telegram Bot API", "https://core.telegram.org/bots/api", "website", "developer-tools", "en", "Official Telegram Bot API docs", "telegram,bot,api"),
    ("Supabase", "https://supabase.com", "website", "developer-tools", "en", "Postgres backend platform", "database,postgres,backend"),
    ("Vercel", "https://vercel.com", "website", "developer-tools", "en", "Frontend cloud platform", "deploy,frontend,hosting"),
    ("Cloudflare", "https://www.cloudflare.com", "website", "developer-tools", "en", "CDN, DNS and edge platform", "cdn,dns,hosting,developer"),
    ("Docker", "https://www.docker.com", "website", "developer-tools", "en", "Container platform official", "docker,container,devops"),
    ("Kubernetes", "https://kubernetes.io", "website", "developer-tools", "en", "Container orchestration official", "kubernetes,devops,cloud"),
    ("MDN Web Docs", "https://developer.mozilla.org", "website", "developer-tools", "en", "Web platform documentation by Mozilla", "web,docs,developer,前端"),
    ("Product Hunt", "https://www.producthunt.com", "website", "developer-tools", "en", "New product discovery", "product,launch,startup,产品"),
    ("Indie Hackers", "https://www.indiehackers.com", "website", "developer-tools", "en", "Indie founder community", "indie,startup,community,独立开发"),
    # Knowledge
    ("arXiv", "https://arxiv.org", "website", "knowledge", "en", "Open research preprints", "research,papers,知识"),
    ("MIT OpenCourseWare", "https://ocw.mit.edu", "website", "knowledge", "en", "Free MIT course materials", "education,courses,知识,课程"),
    ("Khan Academy", "https://www.khanacademy.org", "website", "knowledge", "en", "Free education platform", "education,learning,知识"),
    ("Coursera", "https://www.coursera.org", "website", "knowledge", "en", "Online courses platform", "education,courses,课程"),
    ("Wikipedia", "https://www.wikipedia.org", "website", "knowledge", "en", "Free encyclopedia", "knowledge,百科,知识"),
    ("Internet Archive", "https://archive.org", "website", "knowledge", "en", "Digital library archive", "library,archive,知识"),
    ("Notion", "https://www.notion.so", "tool", "knowledge", "en", "Notes and workspace tool", "notes,productivity,知识管理"),
    ("Obsidian", "https://obsidian.md", "tool", "knowledge", "en", "Local-first knowledge base", "notes,knowledge,知识管理"),
]

def db(path=None):
    conn = sqlite3.connect(path or DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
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
    CREATE TABLE IF NOT EXISTS orders(
      id INTEGER PRIMARY KEY AUTOINCREMENT,order_no TEXT UNIQUE NOT NULL,
      plan TEXT NOT NULL,resource_id INTEGER,advertiser TEXT,contact TEXT,keyword TEXT,
      amount REAL NOT NULL,status TEXT DEFAULT 'pending_payment',
      campaign_id INTEGER,payment_ref TEXT,created_at INTEGER,paid_at INTEGER,expires_at INTEGER);
    CREATE TABLE IF NOT EXISTS search_events(id INTEGER PRIMARY KEY AUTOINCREMENT,query_hash TEXT,result_count INTEGER,created_at INTEGER);
    CREATE TABLE IF NOT EXISTS click_events(id INTEGER PRIMARY KEY AUTOINCREMENT,resource_id INTEGER,campaign_id INTEGER,created_at INTEGER);
    CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY AUTOINCREMENT,resource_id INTEGER,reason TEXT,status TEXT DEFAULT 'open',created_at INTEGER);
    CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT,actor TEXT,action TEXT,detail TEXT,created_at INTEGER);
    """)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(click_events)")]
    if "ip_hash" not in cols: conn.execute("ALTER TABLE click_events ADD COLUMN ip_hash TEXT")
    rcols = [r[1] for r in conn.execute("PRAGMA table_info(resources)")]
    if "last_checked_at" not in rcols: conn.execute("ALTER TABLE resources ADD COLUMN last_checked_at INTEGER")
    if "check_status" not in rcols: conn.execute("ALTER TABLE resources ADD COLUMN check_status TEXT DEFAULT 'unchecked'")
    try: os.chmod(path or DB_PATH, 0o600)  # 数据库文件仅属主可读写
    except OSError: pass
    for slug, name, desc in CATEGORIES:
        conn.execute("INSERT OR IGNORE INTO categories VALUES(?,?,?)", (slug, name, desc))
    conn.commit()
    return conn

def valid_url(u):
    """只允许公网 https。服务器从不抓取用户 URL（防 SSRF 本体），
    这里再拦内网/回环/保留地址、localhost、URL 内嵌账号、非 443 端口、
    空白与控制字符（防跳转响应头注入）。"""
    u = str(u or "")
    if not u or len(u) > 500 or re.search(r"[\s\x00-\x1f\x7f\"<>]", u): return False
    p = urlparse(u)
    if p.scheme != "https" or not p.hostname or p.username or p.password: return False
    try:
        if p.port not in (None, 443): return False
    except ValueError: return False
    host = p.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".local", ".internal", ".lan", ".home")): return False
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_global  # 私有/回环/链路本地/保留地址一律拒绝
    except ValueError:
        return "." in host and bool(re.fullmatch(r"[a-z0-9.-]+", host))

def submit(conn, name, url, resource_type="channel", category="ai-agents", language="zh",
           description="", tags="", permission=False, submitted_by="web"):
    name, description, tags = clean_text(name, 80), clean_text(description, 500), clean_text(tags, 200)
    language = clean_text(language, 10)
    if not (2 <= len(name) <= 80): raise ValueError("名称需 2-80 字")
    if not re.fullmatch(r"[a-z]{2}(-[A-Z]{2})?", language or "zh"): raise ValueError("语言代码不合法")
    if not valid_url(url): raise ValueError("链接必须是有效的 https 地址")
    if resource_type not in TYPES: raise ValueError(f"类型必须是 {TYPES}")
    if category not in [c[0] for c in CATEGORIES]: raise ValueError("分类不存在")
    if not permission: raise ValueError("必须确认拥有该资源或已获得提交授权")
    try:
        cur = conn.execute(
            "INSERT INTO resources(name,url,resource_type,category,language,description,tags,permission_confirmed,submitted_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (name, url.strip(), resource_type, category, language or "zh", description, tags, 1, clean_text(submitted_by, 64), int(time.time())))
        conn.commit(); audit(conn, submitted_by, "submit", f"resource={cur.lastrowid}"); return cur.lastrowid
    except sqlite3.IntegrityError:
        conn.rollback()  # 不回滚会留写事务锁库（重启 serve 时种子重复提交触发）
        raise ValueError("该链接已收录/已提交，请勿重复提交")

def review(conn, rid, action, admin="admin"):
    if action not in ("approve", "reject", "suspend"): raise ValueError("审核动作不合法")
    rid = int(rid)
    status = {"approve": "approved", "reject": "rejected", "suspend": "suspended"}[action]
    cur = conn.execute("UPDATE resources SET status=?,approved_by=?,approved_at=? WHERE id=?",
                       (status, admin, int(time.time()), rid))
    conn.commit()
    if cur.rowcount == 0: raise ValueError("资源不存在")
    audit(conn, admin, f"review:{action}", f"resource={rid}")
    return status

def get_resource(conn, rid):
    r = conn.execute("SELECT * FROM resources WHERE id=?", (rid,)).fetchone()
    return dict(r) if r else None

def search(conn, query="", category=None, limit=10, offset=0, log=True):
    q = clean_text(query, 200)
    if len(q) > 80: raise ValueError("关键词长度 1-80")
    if category and category not in [c[0] for c in CATEGORIES]: raise ValueError("分类不存在")
    limit = max(1, min(int(limit), 50)); offset = max(0, min(int(offset), 10000))
    rows = conn.execute("SELECT * FROM resources WHERE status='approved'").fetchall()
    def hit(w, text):
        if not w: return False
        if re.fullmatch(r"[a-z0-9]+", w):  # ascii token: word-boundary, avoid ai∈fair
            return bool(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text))
        return w in text
    def score(r):
        s = 0; hay = f"{r['name']} {r['description'] or ''} {r['tags'] or ''}".lower()
        for w in re.split(r"\s+", q.lower()):
            if hit(w, r["name"].lower()): s += 5
            elif hit(w, hay): s += 2
        return s
    out = [r for r in rows if (not category or r["category"] == category) and (not q or score(r) > 0)]
    out.sort(key=lambda r: (-score(r), -(r["created_at"] or 0)))
    total = len(out); page = out[offset:offset + limit]
    if log:
        conn.execute("INSERT INTO search_events(query_hash,result_count,created_at) VALUES(?,?,?)",
                     (hashlib.sha256(q.lower().encode()).hexdigest()[:16], total, int(time.time())))
        conn.commit()
    return {"total": total, "results": [dict(r) for r in page], "sponsored": sponsored_for(conn, q, category)}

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

# ---------- Orders: the money flow ----------
def create_order(conn, plan, resource_id, advertiser="", contact="", keyword=""):
    if plan not in PLANS: raise ValueError(f"套餐不存在，可选：{', '.join(PLANS)}")
    p = PLANS[plan]
    r = get_resource(conn, resource_id)
    if not r: raise ValueError("资源不存在，请先提交并通过审核，拿到资源编号")
    if p["placement"] and r["status"] != "approved":
        raise ValueError("该资源尚未通过审核，审核通过后才能购买推荐位")
    if plan == "keyword-7" and not keyword.strip(): raise ValueError("关键词推荐必须填写关键词")
    order_no = "BZAD-" + secrets.token_hex(4).upper()  # 8 位随机，防枚举查单
    conn.execute(
        "INSERT INTO orders(order_no,plan,resource_id,advertiser,contact,keyword,amount,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (order_no, plan, int(resource_id), clean_text(advertiser, 80), clean_text(contact, 120), clean_text(keyword, 40), p["price"], int(time.time())))
    conn.commit(); audit(conn, advertiser or "web", "order:create", order_no)
    return order_no

def get_order(conn, order_no):
    no = clean_text(order_no, 20).upper()
    if not re.fullmatch(r"BZAD-[0-9A-F]{6,8}", no): return None
    r = conn.execute("SELECT * FROM orders WHERE order_no=?", (no,)).fetchone()
    return dict(r) if r else None

def confirm_order(conn, order_no, admin="admin", payment_ref=""):
    """Admin verifies the Afdian payment screenshot, then calls this to activate."""
    o = get_order(conn, order_no)
    if not o: raise ValueError("订单不存在")
    if o["status"] != "pending_payment": raise ValueError(f"订单状态为 {o['status']}，不能重复开通")
    p = PLANS[o["plan"]]; now = int(time.time()); campaign_id = None; expires = None
    if p["placement"]:
        campaign_id = create_ad(conn, o["resource_id"], o["advertiser"] or admin,
                                p["placement"], o["keyword"] or "", p["price"], p["days"])
        expires = now + p["days"] * 86400
        status = "paid_active"
    else:
        status = "paid_done"  # verify-99: manual optimisation, no ad slot
    conn.execute("UPDATE orders SET status=?,campaign_id=?,payment_ref=?,paid_at=?,expires_at=? WHERE order_no=?",
                 (status, campaign_id, clean_text(payment_ref, 120), now, expires, o["order_no"]))
    conn.commit(); audit(conn, admin, "order:confirm", o["order_no"])
    return get_order(conn, o["order_no"])

def cancel_order(conn, order_no, admin="admin"):
    o = get_order(conn, order_no)
    if not o: raise ValueError("订单不存在")
    if o["campaign_id"]:
        conn.execute("UPDATE ad_campaigns SET status='cancelled' WHERE id=?", (o["campaign_id"],))
    conn.execute("UPDATE orders SET status='cancelled' WHERE order_no=?", (o["order_no"],))
    conn.commit(); audit(conn, admin, "order:cancel", o["order_no"]); return get_order(conn, o["order_no"])

def expire_orders(conn):
    now = int(time.time())
    cur = conn.execute("UPDATE orders SET status='completed' WHERE status='paid_active' AND expires_at<?", (now,))
    conn.execute("UPDATE ad_campaigns SET status='expired' WHERE status='active' AND ends_at<?", (now,))
    conn.commit(); return cur.rowcount

def pay_instructions(order_no, amount):
    return (f"订单 {order_no}，应付 ¥{amount:g}。付款：打开爱发电 {AFDIAN_URL}，"
            f"按订单金额付款（自选金额/对应档位），备注填写订单号 {order_no}；"
            f"付完把付款截图+订单号私信管理员，核验后立即开通推荐位（标记 Sponsored）。"
            f"未核验不开通；不承诺曝光量与转化效果。")

def click(conn, resource_id, campaign_id=None, ip=""):
    resource_id = int(resource_id); campaign_id = int(campaign_id) if campaign_id else None
    ip_hash = hashlib.sha256(str(ip).encode()).hexdigest()[:16] if ip else ""
    now = int(time.time())
    if ip_hash:  # 同 IP 同资源 60 秒内只计一次，防刷点击
        dup = conn.execute("SELECT 1 FROM click_events WHERE resource_id=? AND ip_hash=? AND created_at>?",
                           (resource_id, ip_hash, now - 60)).fetchone()
        if dup: return
    conn.execute("INSERT INTO click_events(resource_id,campaign_id,created_at,ip_hash) VALUES(?,?,?,?)",
                 (resource_id, campaign_id, now, ip_hash))
    if campaign_id: conn.execute("UPDATE ad_campaigns SET clicks=clicks+1 WHERE id=?", (campaign_id,))
    conn.commit()

def report(conn, resource_id, reason):
    if not get_resource(conn, int(resource_id)): raise ValueError("资源不存在")
    reason = clean_text(reason, 300)
    if len(reason) < 2: raise ValueError("举报理由太短")
    cur = conn.execute("INSERT INTO reports(resource_id,reason,created_at) VALUES(?,?,?)",
                       (int(resource_id), reason, int(time.time()))); conn.commit(); return cur.lastrowid

def stats(conn):
    expire_orders(conn)
    one = lambda sql: conn.execute(sql).fetchone()[0]
    return {"resources_approved": one("SELECT COUNT(*) FROM resources WHERE status='approved'"),
            "resources_pending": one("SELECT COUNT(*) FROM resources WHERE status='pending'"),
            "searches": one("SELECT COUNT(*) FROM search_events"),
            "clicks": one("SELECT COUNT(*) FROM click_events"),
            "ads_active": one("SELECT COUNT(*) FROM ad_campaigns WHERE status='active'"),
            "orders_pending_payment": one("SELECT COUNT(*) FROM orders WHERE status='pending_payment'"),
            "orders_paid": one("SELECT COUNT(*) FROM orders WHERE status IN ('paid_active','paid_done','completed')"),
            "revenue_confirmed_cny": one("SELECT COALESCE(SUM(amount),0) FROM orders WHERE status IN ('paid_active','paid_done','completed')"),
            "reports_open": one("SELECT COUNT(*) FROM reports WHERE status='open'")}

def dashboard_data(conn, days=14):
    """后台看板数据（只读聚合）。收入只算已核验订单；用户数是提交者/广告主
    去重代理指标——Bot 未建用户表，不把搜索次数冒充用户数。"""
    expire_orders(conn)
    days = max(1, min(int(days), 90))
    now = int(time.time()); start_day = now - (now % 86400) - (days - 1) * 86400
    one = lambda sql, p=(): conn.execute(sql, p).fetchone()[0]
    def grouped(sql, p=()):
        return [{"label": str(r[0] or "未知"), "value": r[1]} for r in conn.execute(sql, p)]
    def daily(table, col, extra="", agg="COUNT(*)"):
        rows = {r[0]: r[1] for r in conn.execute(
            f"SELECT date({col},'unixepoch','localtime'),{agg} FROM {table} "
            f"WHERE {col}>=? {extra} GROUP BY 1", (start_day,))}
        out = []
        for i in range(days):
            d = time.strftime("%Y-%m-%d", time.localtime(start_day + i * 86400))
            out.append({"date": d, "value": rows.get(d, 0) or 0})
        return out
    paid = "status IN ('paid_active','paid_done','completed')"
    cat_names = {s: n for s, n, _ in CATEGORIES}
    by_cat = grouped("SELECT category,COUNT(*) FROM resources WHERE status='approved' GROUP BY category ORDER BY 2 DESC")
    for x in by_cat: x["label"] = cat_names.get(x["label"], x["label"])
    by_plan = grouped(f"SELECT plan,COALESCE(SUM(amount),0) FROM orders WHERE {paid} GROUP BY plan ORDER BY 2 DESC")
    for x in by_plan: x["label"] = PLANS.get(x["label"], {}).get("name", x["label"])
    top = [{"id": r["id"], "name": r["name"], "category": r["category"], "clicks": r["c"]}
           for r in conn.execute(
               """SELECT r.id,r.name,r.category,COUNT(c.id) c FROM resources r
                  LEFT JOIN click_events c ON c.resource_id=r.id
                  WHERE r.status='approved' GROUP BY r.id ORDER BY c DESC,r.id LIMIT 10""")]
    recent_orders = [dict(r) for r in conn.execute(
        "SELECT order_no,plan,amount,status,advertiser,created_at,paid_at,expires_at "
        "FROM orders ORDER BY id DESC LIMIT 10")]
    for o in recent_orders: o["plan_name"] = PLANS.get(o["plan"], {}).get("name", o["plan"])
    return {
        "generated_at": now, "days": days, "kpi": {
            **stats(conn),
            "resources_total": one("SELECT COUNT(*) FROM resources"),
            "resources_rejected": one("SELECT COUNT(*) FROM resources WHERE status='rejected'"),
            "submitters": one("SELECT COUNT(DISTINCT submitted_by) FROM resources "
                              "WHERE submitted_by IS NOT NULL AND submitted_by!='editorial'"),
            "advertisers": one("SELECT COUNT(DISTINCT advertiser) FROM orders WHERE advertiser!=''"),
            "orders_total": one("SELECT COUNT(*) FROM orders"),
            "revenue_pending_cny": one("SELECT COALESCE(SUM(amount),0) FROM orders WHERE status='pending_payment'"),
            "impressions": one("SELECT COALESCE(SUM(impressions),0) FROM ad_campaigns"),
            "ad_clicks": one("SELECT COALESCE(SUM(clicks),0) FROM ad_campaigns"),
        },
        "resources_by_category": by_cat,
        "resources_by_status": grouped("SELECT status,COUNT(*) FROM resources GROUP BY status ORDER BY 2 DESC"),
        "orders_by_status": grouped("SELECT status,COUNT(*) FROM orders GROUP BY status ORDER BY 2 DESC"),
        "revenue_by_plan": by_plan,
        "trend": {
            "searches": daily("search_events", "created_at"),
            "clicks": daily("click_events", "created_at"),
            "submissions": daily("resources", "created_at"),
            "orders": daily("orders", "created_at"),
            "revenue_cny": daily("orders", "paid_at", f"AND {paid}", "COALESCE(SUM(amount),0)"),
        },
        "top_resources": top, "recent_orders": recent_orders,
        "note": "收入只统计已核验订单；用户为提交者/广告主去重代理指标，非 Bot 注册用户数。",
    }

def seed(conn):
    n = 0
    for name, url, typ, cat, lang, desc, tags in SEED:
        try:
            rid = submit(conn, name, url, typ, cat, lang, desc, tags, permission=True, submitted_by="editorial")
            conn.execute("UPDATE resources SET source_method='editorial_submission' WHERE id=?", (rid,))
            review(conn, rid, "approve", "editorial"); n += 1
        except ValueError: pass
    return n

def _check_seed_url(url, timeout=5):
    """只核验编辑种子（官方公开网站）的链接是否还活着。
    用户提交的链接服务器永不抓取（防 SSRF），只标记待人工复核。
    重定向逐跳用 valid_url 复验，拒绝跳到内网/非 https。"""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    cur = url
    for _ in range(4):
        if not valid_url(cur): return "invalid"
        req = urllib.request.Request(cur, method="HEAD",
              headers={"User-Agent": "BAIZE-TG-INDEX-linkcheck/1.0"})
        try:
            with opener.open(req, timeout=timeout) as r:
                return "ok" if r.status < 400 else f"http_{r.status}"
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                loc = e.headers.get("Location", "")
                from urllib.parse import urljoin
                cur = urljoin(cur, loc); continue
            if e.code in (403, 405):  # 部分官网拒 HEAD/机器人，不等于失效
                return "blocked_unverified"
            return f"http_{e.code}"
        except Exception:
            return "unreachable"
    return "too_many_redirects"

def maintain(conn, online=False, stale_days=30, limit=60):
    """持续运营自动化（建议每天定时跑一次，见 docs/AUTOMATION.md）：
    1) 种子同步：新种子自动收录，已有种子简介/标签自动更新；
    2) 广告/订单到期自动失效下线；
    3) 种子链接定期核验（online=True 才联网，只查编辑种子，
       连续失效只标记不自动删除，人工确认后 suspend）；
    4) 用户提交资源超 stale_days 未复核的，列入待人工复核清单；
    5) 待审核积压与待付款订单汇总，供管理员一键处理。
    人工只保留两件事：审核提交、核验付款截图（防假截图/防垃圾资源）。"""
    now = int(time.time()); report = {}
    report["seed_added"] = seed(conn)
    updated = 0
    for name, url, typ, cat, lang, desc, tags in SEED:
        cur = conn.execute(
            "UPDATE resources SET name=?,description=?,tags=?,category=? "
            "WHERE url=? AND source_method='editorial_submission' "
            "AND (name!=? OR description!=? OR tags!=? OR category!=?)",
            (name, desc, tags, cat, url, name, desc, tags, cat))
        updated += cur.rowcount
    conn.commit(); report["seed_updated"] = updated
    report["orders_expired"] = expire_orders(conn)
    stale_before = now - stale_days * 86400
    due = [dict(r) for r in conn.execute(
        "SELECT id,name,url,source_method,last_checked_at FROM resources "
        "WHERE status='approved' AND (last_checked_at IS NULL OR last_checked_at<?) "
        "ORDER BY COALESCE(last_checked_at,0) LIMIT ?", (stale_before, int(limit)))]
    checked, dead, manual = 0, [], []
    for r in due:
        if r["source_method"] == "editorial_submission" and online:
            st = _check_seed_url(r["url"]); checked += 1
            conn.execute("UPDATE resources SET last_checked_at=?,check_status=? WHERE id=?",
                         (now, st, r["id"]))
            if st not in ("ok", "blocked_unverified"):
                dead.append({"id": r["id"], "name": r["name"], "url": r["url"], "check_status": st})
        elif r["source_method"] == "editorial_submission":
            manual.append({"id": r["id"], "name": r["name"], "reason": "种子待联网核验（加 --online）"})
        else:
            manual.append({"id": r["id"], "name": r["name"], "reason": "用户提交资源待人工复核（服务器不抓取用户链接）"})
    conn.commit()
    report["seed_checked_online"] = checked
    report["seed_dead_suspects"] = dead
    report["manual_recheck_due"] = manual
    report["pending_review"] = [dict(r) for r in conn.execute(
        "SELECT id,name,url,category,created_at FROM resources WHERE status='pending' ORDER BY created_at LIMIT 50")]
    report["pending_payment_orders"] = [dict(r) for r in conn.execute(
        "SELECT order_no,plan,amount,advertiser,created_at FROM orders WHERE status='pending_payment' ORDER BY created_at LIMIT 50")]
    report["stats"] = stats(conn)
    audit(conn, "maintain", "maintain",
          f"seed+{report['seed_added']} upd{updated} expired{report['orders_expired']} checked{checked} dead{len(dead)}")
    return report


def plans_text():
    lines = ["⭐ BAIZE TG INDEX 付费推荐位（测试价，按真实流量调整，不承诺曝光/转化）"]
    for k, p in PLANS.items():
        lines.append(f"• {p['name']} ¥{p['price']}（{k}）— {p['desc']}")
    lines.append(f"\n下单：/order 套餐代码 | 资源编号 | 关键词(选填)\n付款：爱发电 {AFDIAN_URL}（备注订单号，截图核验后开通）\n基础收录免费：/submit")
    return "\n".join(lines)

# ---------- Web UI ----------
PAGE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BAIZE TG INDEX｜白泽全球资源索引</title>
<style>body{font-family:system-ui;background:#FAF6EE;color:#4A3F33;margin:0;padding:24px;max-width:880px;margin:auto}
h1{color:#5A4A38}.gold{color:#B28D3E}input,select,textarea{padding:10px;border:1px solid #d8c9a8;border-radius:8px;width:100%;box-sizing:border-box;margin:4px 0;background:#fff}
button{background:#B28D3E;color:#fff;border:0;padding:10px 22px;border-radius:8px;cursor:pointer;font-size:15px}
.card{background:#fff;border:1px solid #e8dcc0;border-radius:12px;padding:14px;margin:10px 0}
.tag{background:#f3e9d2;border-radius:20px;padding:2px 10px;font-size:12px}.sp{color:#B28D3E;font-weight:700}
.plan{display:inline-block;vertical-align:top;width:31%;min-width:230px}
a{color:#8a6d2f}.msg{background:#fff8e6;border:1px solid #B28D3E;border-radius:12px;padding:14px}</style></head><body>
<h1>BAIZE TG INDEX</h1><p class="gold">白泽全球资源索引 · AI / Web3 / 全球商业 / 开发者 / 知识</p>
<p>只收录经授权提交、人工审核的公开资源。商业推广明确标记 Sponsored。已收录 {nres} 条 · 搜索 {nsearch} 次</p>
{msg}
<form method="get" action="/"><input name="q" placeholder="搜索 AI Agent、外贸、Web3…" value="{q}">
<select name="cat"><option value="">全部分类</option>{cats}</select><button>搜索</button></form>
{results}
<h2>⭐ 付费推荐位（广告主）</h2>{plans}
<div class="card"><h3>下单购买推荐位</h3>
<form method="post" action="/order">
<select name="plan">{planopts}</select>
<input name="resource_id" placeholder="资源编号（提交审核通过后获得，如 12）" required>
<input name="keyword" placeholder="关键词（仅关键词推荐必填）">
<input name="advertiser" placeholder="广告主名称"><input name="contact" placeholder="联系方式（TG/微信，用于开通通知）">
<button>生成订单</button></form>
<p>生成订单后到 <a href="{afdian}">爱发电</a> 按金额付款并备注订单号，截图私信管理员核验后开通。不承诺曝光量与转化。</p>
<form method="get" action="/order"><input name="no" placeholder="查询订单状态：BZAD-XXXXXX"><button>查订单</button></form></div>
<h2>提交资源（免费收录，人工审核）</h2>
<form method="post" action="/submit">
<input name="name" placeholder="资源名称" required><input name="url" placeholder="https:// 官方链接" required>
<select name="category">{cats2}</select>
<select name="type"><option>channel</option><option>group</option><option>bot</option><option>website</option><option>tool</option><option>project</option></select>
<textarea name="description" placeholder="简介"></textarea><input name="tags" placeholder="标签，逗号分隔">
<label><input type="checkbox" name="permission" style="width:auto"> 我拥有该资源或已获得提交及展示授权，内容合法合规</label><br>
<button>提交审核</button></form>
<p>opc|白泽 · 借AI之翼，立财富之基，守修行之魂。基础收录免费，推广明码标价。</p>
</body></html>"""

def render(conn, q="", cat="", msg=""):
    st = stats(conn)
    cats = "".join(f'<option value="{s}"{" selected" if cat==s else ""}>{n}</option>' for s, n, _ in CATEGORIES)
    res = search(conn, q, cat or None, limit=30)
    cards = ""
    for r in res["sponsored"]:
        cards += (f'<div class="card"><span class="sp">{html.escape(r["label"])}</span> '
                  f'<a href="/go/{r["id"]}?camp={r["campaign_id"]}"><b>{html.escape(r["name"])}</b></a>'
                  f'<p>{html.escape(r["description"] or "")}</p></div>')
    for r in res["results"]:
        cards += (f'<div class="card"><a href="/go/{r["id"]}"><b>{html.escape(r["name"])}</b></a> '
                  f'<span class="tag">{html.escape(r["category"] or "")}</span> <span class="tag">{html.escape(r["resource_type"] or "")}</span> '
                  f'<span class="tag">编号 {r["id"]}</span><p>{html.escape(r["description"] or "")}</p></div>')
    if not cards: cards = "<p>暂无匹配的已审核资源，欢迎提交。</p>"
    plans = "".join(f'<div class="card plan"><b>{p["name"]}</b><br><span class="gold" style="font-size:22px">¥{p["price"]}</span>'
                    f'<p>{p["desc"]}</p><span class="tag">{k}</span></div>' for k, p in PLANS.items())
    planopts = "".join(f'<option value="{k}">{p["name"]} ¥{p["price"]}</option>' for k, p in PLANS.items())
    return (PAGE.replace("{q}", html.escape(q)).replace("{cats2}", cats).replace("{cats}", cats)
            .replace("{results}", cards).replace("{plans}", plans).replace("{planopts}", planopts)
            .replace("{afdian}", html.escape(AFDIAN_URL, quote=True)).replace("{nres}", str(st["resources_approved"]))
            .replace("{nsearch}", str(st["searches"]))
            .replace("{msg}", f'<div class="msg">{msg}</div>' if msg else ""))

def admin_key():
    return os.environ.get("BAIZE_ADMIN_KEY", "")

def make_session(key):
    exp = int(time.time()) + SESSION_TTL; nonce = secrets.token_hex(8)
    sig = hmac.new(key.encode(), f"{exp}.{nonce}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{nonce}.{sig}"

def valid_session(key, value):
    try:
        exp, nonce, sig = (value or "").split(".")
        if int(exp) < time.time(): return False
        expect = hmac.new(key.encode(), f"{exp}.{nonce}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expect)
    except (ValueError, AttributeError): return False

def csrf_token(key, session):
    return hmac.new(key.encode(), ("csrf:" + session).encode(), hashlib.sha256).hexdigest()[:32]

ADMIN_CSS = ("<style>body{font-family:system-ui;background:#FAF6EE;color:#4A3F33;padding:24px;max-width:1080px;margin:auto}"
             "h1,h2{color:#5A4A38}.card{background:#fff;border:1px solid #e8dcc0;border-radius:12px;padding:14px;margin:10px 0}"
             ".kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}"
             ".kpi{background:#fff;border:1px solid #e8dcc0;border-radius:12px;padding:14px}"
             ".kpi b{display:block;font-size:26px;color:#5A4A38}.kpi span{color:#8a7a5f;font-size:13px}"
             ".grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:10px}"
             "table{width:100%;border-collapse:collapse}td,th{padding:7px;border-bottom:1px solid #f0e4c8;text-align:left}"
             "button{background:#B28D3E;color:#fff;border:0;padding:8px 16px;border-radius:8px;cursor:pointer}"
             "input{padding:10px;border:1px solid #d8c9a8;border-radius:8px;width:100%;box-sizing:border-box;margin:6px 0}</style>")

def _bar_chart(title, items, unit=""):
    """纯内联 SVG 横向条形图：无外部 JS，适配 CSP 与手机。"""
    items = items or [{"label": "暂无数据", "value": 0}]
    mx = max((float(x["value"]) for x in items), default=0) or 1
    rows = ""
    for x in items:
        w = max(2, int(220 * float(x["value"]) / mx)) if x["value"] else 2
        rows += (f'<div style="margin:7px 0"><span style="display:inline-block;width:130px;vertical-align:top">'
                 f'{html.escape(str(x["label"]))}</span>'
                 f'<svg width="230" height="16" role="img"><rect width="{w}" height="16" rx="4" fill="#B28D3E"/></svg> '
                 f'<b>{x["value"]:g}{unit}</b></div>')
    return f'<div class="card"><h3>{html.escape(title)}</h3>{rows}</div>'

def _trend_chart(title, series, unit=""):
    mx = max((float(x["value"]) for x in series), default=0) or 1
    bars = ""
    for x in series:
        hgt = max(2, int(90 * float(x["value"]) / mx)) if x["value"] else 2
        bars += (f'<span title="{x["date"]}：{x["value"]:g}{unit}" style="display:inline-block;vertical-align:bottom;'
                 f'width:22px;height:{hgt}px;margin:0 2px;background:#B28D3E;border-radius:4px 4px 0 0"></span>')
    total = sum(float(x["value"]) for x in series)
    return (f'<div class="card"><h3>{html.escape(title)}（近{len(series)}天合计 {total:g}{unit}）</h3>'
            f'<div style="min-height:96px">{bars}</div>'
            f'<p style="color:#8a7a5f">{series[0]["date"]} → {series[-1]["date"]}，悬停/长按看单日数值</p></div>')

def login_page(msg=""):
    return ("<!doctype html><html lang=zh><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>" + ADMIN_CSS +
            "</head><body><h1>BAIZE 后台登录</h1>"
            + (f"<p>{html.escape(msg)}</p>" if msg else "")
            + "<form method=post action=/admin/login>"
              "<input type=password name=password placeholder=后台口令 autocomplete=current-password>"
              "<button>登录</button></form></body></html>")

def admin_page(conn, csrf=""):
    d = dashboard_data(conn); k = d["kpi"]
    pend = conn.execute("SELECT * FROM resources WHERE status='pending' ORDER BY id").fetchall()
    orders = conn.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 30").fetchall()
    logs = conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 20").fetchall()
    cards = [("已审核资源", k["resources_approved"]), ("待审核", k["resources_pending"]),
             ("提交者(去重)", k["submitters"]), ("广告主(去重)", k["advertisers"]),
             ("累计搜索", k["searches"]), ("累计点击", k["clicks"]),
             ("订单总数", k["orders_total"]), ("待付款订单", k["orders_pending_payment"]),
             ("已核验收入 ¥", f'{k["revenue_confirmed_cny"]:g}'),
             ("待核验金额 ¥", f'{k["revenue_pending_cny"]:g}'),
             ("在投推荐位", k["ads_active"]), ("待处理举报", k["reports_open"])]
    h = "<h1>BAIZE 后台数据看板</h1>"
    h += f'<p>{html.escape(d["note"])} 数据更新：{time.strftime("%Y-%m-%d %H:%M", time.localtime(d["generated_at"]))} · <a href="/admin/dashboard.json">导出 JSON</a></p>'
    h += ('<form method=post action=/admin/logout>'
          f'<input type=hidden name=csrf value="{html.escape(csrf, quote=True)}"><button>退出登录</button></form>')
    h += '<div class="kpis">' + "".join(
        f'<div class="kpi"><span>{html.escape(t)}</span><b>{html.escape(str(v))}</b></div>' for t, v in cards) + "</div>"
    h += '<div class="grid">'
    h += _trend_chart("搜索趋势", d["trend"]["searches"], " 次")
    h += _trend_chart("已核验收入趋势", d["trend"]["revenue_cny"], " 元")
    h += _trend_chart("新提交趋势", d["trend"]["submissions"], " 条")
    h += _trend_chart("新订单趋势", d["trend"]["orders"], " 单")
    h += _bar_chart("资源分类分布", d["resources_by_category"], " 条")
    h += _bar_chart("资源状态", d["resources_by_status"], " 条")
    h += _bar_chart("订单状态", d["orders_by_status"], " 单")
    h += _bar_chart("收入构成（已核验）", d["revenue_by_plan"], " 元")
    h += "</div>"
    h += '<div class="card"><h3>点击 Top 10 资源</h3><table><tr><th>编号</th><th>名称</th><th>分类</th><th>点击</th></tr>'
    h += "".join(f'<tr><td>{r["id"]}</td><td>{html.escape(r["name"])}</td>'
                 f'<td>{html.escape(r["category"] or "")}</td><td>{r["clicks"]}</td></tr>'
                 for r in d["top_resources"]) + "</table></div>"
    h += "<h2>待审核资源</h2>"
    if not pend: h += '<div class="card">暂无待审核，干得漂亮。</div>'
    for r in pend:
        h += (f'<div class="card">BZ-{r["id"]} {html.escape(r["name"])} {html.escape(r["url"])} [{html.escape(r["category"] or "")}]'
              f'<form method="post" action="/admin/action"><input type="hidden" name="csrf" value="{html.escape(csrf, quote=True)}">'
              f'<input type="hidden" name="rid" value="{r["id"]}">'
              f'<button name="action" value="approve">通过</button> <button name="action" value="reject">拒绝</button></form></div>')
    h += "<h2>订单（核验爱发电截图后点开通）</h2>"
    if not orders: h += '<div class="card">暂无订单。先免费收录攒资源，再按广告主招募包私信。</div>'
    for o in orders:
        h += (f'<div class="card">{o["order_no"]} {PLANS[o["plan"]]["name"]} ¥{o["amount"]:g} 资源#{o["resource_id"]} '
              f'{html.escape(o["advertiser"] or "")} {html.escape(o["contact"] or "")} 状态 {o["status"]}'
              f'<form method="post" action="/admin/action"><input type="hidden" name="csrf" value="{html.escape(csrf, quote=True)}">'
              f'<input type="hidden" name="order_no" value="{o["order_no"]}">'
              f'<button name="action" value="confirm">核验开通</button> <button name="action" value="cancel">取消</button></form></div>')
    h += "<h2>审计日志（最近 20 条）</h2>" + "".join(
        f'<div class="card">{time.strftime("%m-%d %H:%M", time.localtime(l["created_at"]))} '
        f'{html.escape(l["actor"] or "")} {html.escape(l["action"] or "")} {html.escape(l["detail"] or "")}</div>'
        for l in logs)
    return ("<!doctype html><html lang=zh><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            + ADMIN_CSS + "</head><body>" + h + "</body></html>")

SECURITY_HEADERS = [
    ("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; img-src 'self' data:; "
     "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
    ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
    ("Cache-Control", "no-store"),
]

def serve(port=None, host=None):
    port = port or int(os.environ.get("PORT", "8766"))
    host = host or os.environ.get("HOST", "127.0.0.1")  # 默认只绑本机；公网部署走反代 HTTPS
    _c = db(); seed(_c); _c.commit(); _c.close()
    class H(BaseHTTPRequestHandler):
        server_version = "BAIZE"; sys_version = ""  # 不暴露 Python 版本
        timeout = 15  # 慢连接超时，防 Slowloris 占线程
        def log_message(self, *a): pass
        def client_ip(self):
            if os.environ.get("BAIZE_TRUST_PROXY") == "1":
                xff = self.headers.get("X-Forwarded-For", "")
                if xff: return xff.split(",")[0].strip()[:45]
            return self.client_address[0]
        def _headers(self, code, ctype, length, extra=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(length))
            for k, v in SECURITY_HEADERS: self.send_header(k, v)
            if self.headers.get("X-Forwarded-Proto") == "https":
                self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            for k, v in extra: self.send_header(k, v)
            self.end_headers()
        def send_html(self, body, code=200, extra=()):
            b = body.encode(); self._headers(code, "text/html; charset=utf-8", len(b), extra); self.wfile.write(b)
        def send_json(self, obj, code=200):
            b = json.dumps(obj, ensure_ascii=False).encode()
            self._headers(code, "application/json; charset=utf-8", len(b)); self.wfile.write(b)
        def session(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "baize_admin": return v
            return ""
        def authed(self):
            key = admin_key()
            return len(key) >= ADMIN_KEY_MIN and valid_session(key, self.session())
        def rate(self, bucket, limit, window):
            return LIMITER.allow(f"{bucket}:{self.client_ip()}", limit, window)
        def too_many(self):
            return self.send_html("请求太频繁，请稍后再试", 429, [("Retry-After", "60")])
        def do_GET(self):
            conn = db(); u = urlparse(self.path); p = parse_qs(u.query)
            g = lambda k: clean_text(p.get(k, [""])[0], 200)
            if not self.rate("get", 300, 60): return self.too_many()
            if u.path.startswith("/go/"):
                if not self.rate("go", 120, 60): return self.too_many()
                try: rid = int(u.path.split("/")[2])
                except Exception: return self.send_html("bad id", 400)
                r = get_resource(conn, rid)
                if not r or r["status"] != "approved" or not valid_url(r["url"]):
                    return self.send_html("资源不存在或未审核", 404)
                click(conn, rid, int(g("camp")) if g("camp").isdigit() else None, ip=self.client_ip())
                self._headers(302, "text/plain", 0, [("Location", r["url"])]); return
            if u.path in ("/api/search", "/api/stats"):
                if not self.rate("api", 60, 60): return self.too_many()
                try:
                    return self.send_json(search(conn, g("q"), g("cat") or None, limit=30)
                                          if u.path == "/api/search" else stats(conn))
                except ValueError as e: return self.send_json({"error": str(e)}, 400)
            if u.path == "/order":
                if not self.rate("orderq", 20, 60): return self.too_many()
                o = get_order(conn, g("no"))
                msg = (f"订单 {o['order_no']}：{PLANS[o['plan']]['name']} ¥{o['amount']:g}，状态 {o['status']}"
                       + (f"，到期 {time.strftime('%Y-%m-%d', time.localtime(o['expires_at']))}" if o["expires_at"] else "")
                       ) if o else "⚠️ 订单不存在，请核对订单号"
                return self.send_html(render(conn, "", "", html.escape(msg)))
            if u.path == "/admin/dashboard.json":
                if not self.authed(): return self.send_json({"error": "未登录"}, 403)
                return self.send_json(dashboard_data(conn))
            if u.path == "/admin":
                if len(admin_key()) < ADMIN_KEY_MIN:
                    return self.send_html(f"后台未启用：设置环境变量 BAIZE_ADMIN_KEY（至少 {ADMIN_KEY_MIN} 位强口令）后重启")
                if not self.authed(): return self.send_html(login_page())
                return self.send_html(admin_page(conn, csrf_token(admin_key(), self.session())))
            if u.path != "/": return self.send_html("not found", 404)
            try: self.send_html(render(conn, g("q"), g("cat")))
            except ValueError as e: self.send_html(render(conn, "", "", html.escape(f"⚠️ {e}")), 400)
        def do_POST(self):
            conn = db(); u = urlparse(self.path)
            try: n = int(self.headers.get("Content-Length", 0))
            except ValueError: return self.send_html("bad request", 400)
            if n < 0 or n > MAX_BODY: return self.send_html("请求体过大", 413)
            if "application/x-www-form-urlencoded" not in (self.headers.get("Content-Type") or ""):
                return self.send_html("unsupported media type", 415)
            p = parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
            g = lambda k: p.get(k, [""])[0]
            if not self.rate("post", 60, 60): return self.too_many()
            try:
                if u.path == "/admin/login":
                    if not self.rate("login", 5, 300):
                        audit(conn, self.client_ip(), "admin:login:ratelimited"); return self.too_many()
                    key = admin_key()
                    if len(key) >= ADMIN_KEY_MIN and hmac.compare_digest(g("password"), key):
                        sess = make_session(key); audit(conn, self.client_ip(), "admin:login:ok")
                        secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
                        return self.send_html(admin_page(conn, csrf_token(key, sess)), 200,
                            [("Set-Cookie", f"baize_admin={sess}; Path=/admin; HttpOnly; SameSite=Strict; Max-Age={SESSION_TTL}{secure}")])
                    audit(conn, self.client_ip(), "admin:login:fail")
                    time.sleep(0.5)  # 失败延迟，拖慢爆破
                    return self.send_html(login_page("口令不对"), 403)
                if u.path == "/admin/logout":
                    if not self.authed() or not hmac.compare_digest(g("csrf"), csrf_token(admin_key(), self.session())):
                        return self.send_html("未登录或 CSRF 校验失败", 403)
                    audit(conn, self.client_ip(), "admin:logout")
                    return self.send_html(login_page("已退出"), 200,
                        [("Set-Cookie", "baize_admin=; Path=/admin; HttpOnly; SameSite=Strict; Max-Age=0")])
                if u.path == "/submit":
                    if not self.rate("submit", 10, 3600): return self.too_many()
                    rid = submit(conn, g("name"), g("url"), g("type"), g("category"), "zh",
                                 g("description"), g("tags"), permission=bool(g("permission")),
                                 submitted_by="web:" + self.client_ip())
                    msg = f"✅ 已提交，审核编号 BZ-{rid}，状态 Pending，人工审核通过后进入搜索。审核通过后可用编号 {rid} 购买推荐位。"
                elif u.path == "/order":
                    if not self.rate("order", 20, 3600): return self.too_many()
                    no = create_order(conn, g("plan"), int(g("resource_id")), g("advertiser"), g("contact"), g("keyword"))
                    o = get_order(conn, no)
                    msg = "✅ " + pay_instructions(no, o["amount"]) + f' <a href="{html.escape(AFDIAN_URL, quote=True)}">去爱发电付款</a>'
                    return self.send_html(render(conn, "", "", msg))
                elif u.path == "/admin/action":
                    if not self.authed(): return self.send_html("未登录", 403)
                    if not hmac.compare_digest(g("csrf"), csrf_token(admin_key(), self.session())):
                        audit(conn, self.client_ip(), "admin:csrf:fail")
                        return self.send_html("CSRF 校验失败", 403)
                    if g("action") in ("approve", "reject"):
                        msg = f"资源 {g('rid')} 已{review(conn, int(g('rid')), g('action'), 'web-admin')}"
                    elif g("action") == "confirm":
                        o = confirm_order(conn, g("order_no"), "web-admin"); msg = f"订单 {o['order_no']} 已开通，状态 {o['status']}"
                    elif g("action") == "cancel":
                        o = cancel_order(conn, g("order_no"), "web-admin"); msg = f"订单 {o['order_no']} 已取消"
                    else: msg = "未知操作"
                    return self.send_html(admin_page(conn, csrf_token(admin_key(), self.session()))
                                          + f"<p>{html.escape(msg)}</p>")
                else:
                    return self.send_html("not found", 404)
            except (ValueError, TypeError) as e:
                msg = f"⚠️ {e}"
            self.send_html(render(conn, "", "", html.escape(msg)))
        def _method_not_allowed(self): self.send_html("method not allowed", 405)
        do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _method_not_allowed
    print(f"BAIZE TG INDEX web: http://{host}:{port}  (后台 /admin 登录，口令走 BAIZE_ADMIN_KEY)")
    ThreadingHTTPServer((host, port), H).serve_forever()

# ---------- Telegram Bot (stdlib long polling, inline keyboards) ----------
START_KB = {"inline_keyboard": [
    [{"text": "🔍 搜索资源", "callback_data": "search"}, {"text": "📂 五大分类", "callback_data": "cats"}],
    [{"text": "➕ 免费提交", "callback_data": "submit"}, {"text": "⭐ 付费推荐位", "callback_data": "plans"}],
    [{"text": "💰 商务合作", "callback_data": "plans"}, {"text": "🛡 举报/帮助", "callback_data": "help"}]]}

def handle_callback(conn, data, uid="local"):
    if data == "cats":
        return "\n".join(f"• {n}（{s}）{d}\n  搜索：/search 关键词" for s, n, d in CATEGORIES)
    if data == "plans": return plans_text()
    if data == "search": return "发送：/search AI Agent（也可换外贸、Web3、开发者等关键词）"
    if data == "submit": return "发送：/submit 名称 | https://链接 | 分类slug | 简介\n分类slug：ai-agents / web3 / global-business / developer-tools / knowledge\n提交即确认你拥有该资源或已获授权，人工审核后进入搜索。"
    if data == "help": return "举报：/report 资源ID 理由\n查订单：/orderstatus BZAD-XXXXXX\n我的ID：/myid\n所有收录经人工审核，商业推广标记 Sponsored。"
    return "发送 /help 查看功能。"

def handle_text(conn, text, uid="local", admins=()):
    text = (text or "").strip()
    if len(text) > 2000: return "⚠️ 消息太长，请缩短后再发。"
    if uid != "local" and not LIMITER.allow(f"bot:{uid}", 30, 60):
        return "请求太频繁，请一分钟后再试。"
    if text.startswith("/start") or text.startswith("/help"):
        return ("🐉 BAIZE TG INDEX｜白泽全球资源索引\n发现 AI、Web3、全球商业、开发者与知识资源。\n\n"
                "/search 关键词 — 搜索已审核资源\n/categories — 五大分类\n"
                "/submit 名称 | https://链接 | 分类slug | 简介 — 免费提交（需授权）\n"
                "/plans — 付费推荐位价目\n/order 套餐 | 资源编号 | 关键词 — 下单\n"
                "/orderstatus 订单号 — 查订单\n/report 资源ID 理由 — 举报\n/myid — 我的 TG 数字ID\n"
                "所有收录经人工审核，商业推广标记 Sponsored。")
    if text.startswith("/myid"):
        return f"你的 TG 数字ID：{uid}\n（管理员把这个数字填进 ADMIN_IDS 环境变量即可审核/开通订单）"
    if text.startswith("/categories"):
        return handle_callback(conn, "cats", uid)
    if text.startswith("/plans"):
        return plans_text()
    if text.startswith("/search"):
        q = text[7:].strip()
        if not q: return "用法：/search AI Agent"
        r = search(conn, q, limit=10)
        lines = [f"🔎「{q}」找到 {r['total']} 条已审核资源"]
        for x in r["sponsored"]: lines.append(f"⭐ Sponsored · 商业推广\n{x['name']}\n{x['url']}")
        for x in r["results"]: lines.append(f"• {x['name']} [{x['category']}] 编号{x['id']}\n{x['description'] or ''}\n{x['url']}")
        return "\n\n".join(lines) if r["total"] or r["sponsored"] else "暂无匹配资源，欢迎 /submit 免费提交。"
    if text.startswith("/submit"):
        parts = [p.strip() for p in text[7:].split("|")]
        if len(parts) < 3: return handle_callback(conn, "submit", uid)
        try:
            rid = submit(conn, parts[0], parts[1], "channel", parts[2], "zh",
                         parts[3] if len(parts) > 3 else "", "", permission=True, submitted_by=uid)
            return f"✅ 已提交，审核编号 BZ-{rid}，状态 Pending。审核通过后可用编号 {rid} 购买推荐位（/plans）。"
        except ValueError as e: return f"⚠️ {e}"
    if text.startswith("/orderstatus"):
        no = text.split(maxsplit=1)[1] if len(text.split()) > 1 else ""
        o = get_order(conn, no)
        if not o: return "⚠️ 订单不存在，用法：/orderstatus BZAD-XXXXXX"
        return f"订单 {o['order_no']}：{PLANS[o['plan']]['name']} ¥{o['amount']:g}，状态 {o['status']}" + \
               (f"，到期 {time.strftime('%Y-%m-%d', time.localtime(o['expires_at']))}" if o["expires_at"] else "")
    if text.startswith("/order"):
        parts = [p.strip() for p in text[6:].split("|")]
        if len(parts) < 2: return "用法：/order 套餐代码 | 资源编号 | 关键词(选填)\n套餐代码见 /plans"
        try:
            no = create_order(conn, parts[0], int(parts[1]), advertiser=f"tg:{uid}",
                              contact=f"tg:{uid}", keyword=parts[2] if len(parts) > 2 else "")
            o = get_order(conn, no)
            return "✅ " + pay_instructions(no, o["amount"])
        except (ValueError, TypeError) as e: return f"⚠️ {e}"
    if text.startswith("/report"):
        p = text.split(maxsplit=2)
        if len(p) < 3: return "用法：/report 资源ID 理由"
        try: return f"已收到举报 #{report(conn, int(p[1]), p[2])}，管理员将处理。"
        except ValueError: return "⚠️ 资源ID必须是数字"
    if text.startswith("/admin"):
        if uid not in admins: return "无管理员权限。（先发 /myid 拿到数字ID，填进 ADMIN_IDS 后重启 Bot）"
        p = text.split()
        try:
            if len(p) >= 3 and p[1] in ("approve", "reject", "suspend"):
                return f"资源 {p[2]} 已{review(conn, int(p[2]), p[1], uid)}"
            if len(p) >= 3 and p[1] == "confirm":
                o = confirm_order(conn, p[2], uid); return f"订单 {o['order_no']} 已核验开通，状态 {o['status']}"
            if len(p) >= 3 and p[1] == "cancel":
                o = cancel_order(conn, p[2], uid); return f"订单 {o['order_no']} 已取消"
        except ValueError as e: return f"⚠️ {e}"
        pend = conn.execute("SELECT id,name,url FROM resources WHERE status='pending'").fetchall()
        ords = conn.execute("SELECT order_no,plan,amount,status FROM orders WHERE status='pending_payment'").fetchall()
        st = stats(conn)
        return ("📊 BAIZE 数据后台\n\n"
                "待审核：\n" + ("\n".join(f"BZ-{r['id']} {r['name']} {r['url']}" for r in pend) or "无")
                + "\n\n待核验订单：\n" + ("\n".join(f"{o['order_no']} {o['plan']} ¥{o['amount']:g}" for o in ords) or "无")
                + "\n\n—— 数据统计 ——\n"
                + f"已审核资源：{st['resources_approved']} 条\n"
                + f"待审核资源：{st['resources_pending']} 条\n"
                + f"搜索次数：{st['searches']} 次\n"
                + f"点击次数：{st['clicks']} 次\n"
                + f"在投推荐位：{st['ads_active']} 个\n"
                + f"待付款订单：{st['orders_pending_payment']} 单\n"
                + f"已付款订单：{st['orders_paid']} 单\n"
                + f"已核验收入：¥{st['revenue_confirmed_cny']:g}\n"
                + f"待处理举报：{st['reports_open']} 条\n\n"
                + "操作：\n通过审核：/admin approve 编号\n开通订单：/admin confirm 订单号")
    return "发送 /help 查看功能，或 /search 关键词 搜索资源。"

def run_bot():
    import urllib.request
    token = os.environ.get("BOT_TOKEN", "")
    if not token:
        print("未设置 BOT_TOKEN。傻瓜步骤见 docs/DEPLOY.md：\n"
              "1) Telegram 搜索 @BotFather → /newbot → 名称 BAIZE Global Index，用户名试 BaizeGlobalIndexBot\n"
              "2) 复制 Token（密码，不要发聊天/GitHub）\n"
              "3) BOT_TOKEN=你的token python3 baize_tg_index.py bot\n"
              "4) 给 Bot 发 /myid 拿到你的数字ID，停掉后加 ADMIN_IDS=数字ID 重启\n"
              "本地演示无需 Token：python3 baize_tg_index.py demo / serve")
        return 1
    admins = {x.strip() for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip()}
    conn = db(); seed(conn); offset = 0
    def api(m, **kw):
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{m}",
                                     data=json.dumps(kw).encode(), headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=35).read())
    try:
        api("setMyCommands", commands=[
            {"command": c, "description": d} for c, d in [
                ("start", "开始"), ("search", "搜索资源"), ("categories", "五大分类"),
                ("submit", "免费提交资源"), ("plans", "付费推荐位"), ("order", "下单"),
                ("orderstatus", "查订单"), ("report", "举报"), ("myid", "我的ID"), ("help", "帮助")]])
    except Exception as e:
        print("setMyCommands failed (non-fatal):", redact(e))
    print("BAIZE TG INDEX bot polling… (Ctrl+C 停止)")
    while True:
        try: updates = api("getUpdates", offset=offset, timeout=30).get("result", [])
        except Exception as e: print("poll error", redact(e)); time.sleep(3); continue
        for u in updates:
            offset = u["update_id"] + 1
            try:
                cb = u.get("callback_query")
                if cb:
                    chat = cb["message"]["chat"]["id"]; uid = str(cb["from"]["id"])
                    api("answerCallbackQuery", callback_query_id=cb["id"])
                    api("sendMessage", chat_id=chat, text=handle_callback(conn, cb.get("data", ""), uid),
                        disable_web_page_preview=True)
                    continue
                msg = u.get("message") or {}; text = (msg.get("text") or "").strip()
                chat = (msg.get("chat") or {}).get("id"); uid = str((msg.get("from") or {}).get("id", ""))
                if not chat or not text: continue
                reply = handle_text(conn, text, uid, admins)
                kw = {"chat_id": chat, "text": reply, "disable_web_page_preview": True}
                if text.startswith("/start"): kw["reply_markup"] = START_KB
                api("sendMessage", **kw)
            except Exception as e:
                print("update error", redact(e))

def main(argv=None):
    ap = argparse.ArgumentParser(description="BAIZE TG INDEX 白泽全球资源索引")
    sub = ap.add_subparsers(dest="cmd")
    for c in ("demo", "serve", "bot", "stats", "dashboard", "categories", "plans", "seed", "export"):
        sub.add_parser(c)
    mt = sub.add_parser("maintain"); mt.add_argument("--online", action="store_true", help="联网核验编辑种子链接")
    mt.add_argument("--stale-days", type=int, default=30)
    for c in ():
        sub.add_parser(c)
    s = sub.add_parser("search"); s.add_argument("query", nargs="*", default=[]); s.add_argument("--category")
    sm = sub.add_parser("submit"); sm.add_argument("--name", required=True); sm.add_argument("--url", required=True)
    sm.add_argument("--category", default="ai-agents"); sm.add_argument("--type", default="channel")
    sm.add_argument("--description", default=""); sm.add_argument("--tags", default=""); sm.add_argument("--permission", action="store_true")
    ad = sub.add_parser("admin"); ad.add_argument("action", choices=["list", "approve", "reject", "suspend"]); ad.add_argument("id", nargs="?")
    od = sub.add_parser("order"); od.add_argument("action", choices=["create", "list", "confirm", "status", "cancel"])
    od.add_argument("order_no", nargs="?"); od.add_argument("--plan"); od.add_argument("--resource", type=int)
    od.add_argument("--advertiser", default=""); od.add_argument("--contact", default=""); od.add_argument("--keyword", default="")
    a = ap.parse_args(argv); conn = db()
    if a.cmd in (None, "demo"):
        print(f"种子资源新增 {seed(conn)} 条（官方公开网站，编辑收录；总数见 stats）")
        for q in ("AI Agent", "外贸", "Web3"):
            r = search(conn, q); print(f"\n🔎 {q}: {r['total']} 条")
            for x in r["results"][:5]: print(f"  • {x['name']} [{x['category']}] {x['url']}")
        print("\n--- 赚钱全流程演示（演示订单，不产生真实收入）---")
        try:
            rid = submit(conn, "示例AI频道", "https://t.me/example_baize_demo", "channel", "ai-agents", "zh", "演示提交", "ai,agent", permission=True)
            print(f"1) 广告主提交资源 BZ-{rid} pending → 管理员审核 →", review(conn, rid, "approve"))
        except ValueError:
            rid = conn.execute("SELECT id FROM resources WHERE url='https://t.me/example_baize_demo'").fetchone()[0]
            print(f"1) 示例资源已存在 编号 {rid}")
        no = create_order(conn, "keyword-7", rid, "示例广告主", "demo", "AI")
        print(f"2) 下单 {no} ¥299 → {pay_instructions(no, 299)}")
        o = confirm_order(conn, no, "demo-admin", "演示核验")
        print(f"3) 管理员核验付款截图 → 开通，状态 {o['status']}，到期 {time.strftime('%Y-%m-%d', time.localtime(o['expires_at']))}")
        print("4) 搜索 AI 顶部 Sponsored:", [x["name"] + " (" + x["label"] + ")" for x in search(conn, "AI")["sponsored"]])
        print("统计（收入只算已核验订单，演示订单请勿当真实收入）:", stats(conn))
        print("\n网页版: python3 baize_tg_index.py serve → http://127.0.0.1:8766")
        print("Bot 上线傻瓜步骤: docs/DEPLOY.md")
    elif a.cmd == "serve": serve()
    elif a.cmd == "bot": return run_bot()
    elif a.cmd == "maintain":
        print(json.dumps(maintain(conn, online=a.online, stale_days=a.stale_days), ensure_ascii=False, indent=2))
    elif a.cmd == "seed": print(f"种子新增 {seed(conn)} 条，当前已审核 {stats(conn)['resources_approved']} 条")
    elif a.cmd == "plans": print(plans_text())
    elif a.cmd == "stats": print(json.dumps(stats(conn), ensure_ascii=False, indent=2))
    elif a.cmd == "dashboard": print(json.dumps(dashboard_data(conn), ensure_ascii=False, indent=2))
    elif a.cmd == "categories": print("\n".join(f"{s}  {n}  {d}" for s, n, d in CATEGORIES))
    elif a.cmd == "export":
        buf = io.StringIO(); w = csv.writer(buf)
        w.writerow(["id", "name", "url", "type", "category", "language", "description", "tags"])
        safe = lambda v: "'" + str(v) if str(v or "")[:1] in "=+@\t\r" or str(v or "").startswith("-") else v
        for r in conn.execute("SELECT * FROM resources WHERE status='approved' ORDER BY category,id"):
            w.writerow([r["id"], safe(r["name"]), r["url"], r["resource_type"], r["category"], r["language"], safe(r["description"]), safe(r["tags"])])
        print(buf.getvalue())
    elif a.cmd == "search":
        r = search(conn, " ".join(a.query), a.category)
        for x in r["sponsored"]: print(f"⭐ Sponsored {x['name']} {x['url']}")
        for x in r["results"]: print(f"• {x['name']} [{x['category']}] 编号{x['id']} {x['url']}")
        print(f"共 {r['total']} 条")
    elif a.cmd == "submit":
        print("BZ-" + str(submit(conn, a.name, a.url, a.type, a.category, "zh", a.description, a.tags, a.permission)))
    elif a.cmd == "admin":
        if a.action == "list":
            for r in conn.execute("SELECT id,name,url,status FROM resources ORDER BY id DESC LIMIT 50"):
                print(r["id"], r["status"], r["name"], r["url"])
        else: print(review(conn, int(a.id), a.action))
    elif a.cmd == "order":
        if a.action == "create":
            no = create_order(conn, a.plan, a.resource, a.advertiser, a.contact, a.keyword)
            print(pay_instructions(no, get_order(conn, no)["amount"]))
        elif a.action == "list":
            for o in conn.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 50"):
                print(o["order_no"], o["plan"], f"¥{o['amount']:g}", o["status"], o["advertiser"], o["contact"])
        elif a.action == "confirm":
            o = confirm_order(conn, a.order_no); print(f"{o['order_no']} 已开通 {o['status']}")
        elif a.action == "cancel":
            o = cancel_order(conn, a.order_no); print(f"{o['order_no']} 已取消")
        elif a.action == "status":
            print(json.dumps(get_order(conn, a.order_no), ensure_ascii=False))

if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except ValueError as e:
        print(f"⚠️ {e}"); sys.exit(1)
