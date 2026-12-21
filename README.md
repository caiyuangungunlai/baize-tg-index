# BAIZE TG INDEX｜白泽全球资源索引

**WHITE SPACE / BAIZE · Project 001** — AI + Web3 + 全球商业综合资源索引。
opc|白泽出品：学白泽，知万物；用 AI，创未来。

帮助用户发现有价值的公开社群、AI 工具、Web3 项目、商业资源和专业频道。
不是全品类搜索引擎：**用户主动提交 + 授权确认 + 人工审核 + 自建目录**。

## 直接能用（零配置，Python 3 标准库）

```bash
git clone https://github.com/caiyuangungunlai/baize-tg-index
cd baize-tg-index
python3 baize_tg_index.py demo     # 种子资源 + 搜索/提交/审核/广告演示
python3 baize_tg_index.py serve    # 网页版 http://127.0.0.1:8766
python3 baize_tg_index.py search "AI Agent"
python3 baize_tg_index.py stats
```

## 接 Telegram Bot

1. 在 Telegram 找 **@BotFather** → `/newbot`，名称建议 `BAIZE Global Index`，用户名试 `BaizeGlobalIndexBot`
2. 拿到 Token 后（Token 是密码，不要发给任何人、不要提交 GitHub）：

```bash
BOT_TOKEN=你的token ADMIN_IDS=你的TG数字ID python3 baize_tg_index.py bot
```

Bot 命令：`/start` `/search 关键词` `/categories` `/submit 名称|链接|分类|简介` `/report` `/admin`（管理员审核）。

## 功能

- 🔍 搜索：只返回**已审核**资源，名称/简介/标签匹配
- 📂 五大分类：AI & Agents / Web3 / Global Business / Developer Tools / Knowledge
- ➕ 提交：授权确认必填，默认 pending，重复链接拦截
- 🛡 审核：管理员 approve / reject / suspend，记录操作人
- ⭐ 广告：分类/关键词/首页推广位，**明确标记 Sponsored**，到期自动失效，展示/点击统计
- 📊 统计：搜索只存查询哈希（不存原文），点击、举报、广告数据

## 变现（测试价，按真实流量调整）

| 服务 | 价格 |
|---|---|
| 基础收录 | 免费 |
| 分类推荐 7 天 | ¥199 |
| 关键词推荐 7 天 | ¥299 |
| 首页精选 30 天 | ¥599 |
| 专题推广 | ¥999 起 |

后续：会员订阅、广告代理、商业联盟。Telegram 内数字服务按 Stars 规则。

## 合规底线

不抓取 Telegram 全站、不复制他人数据库、不做社工库/隐私查询、不索引未授权版权资源、
不把平台数据用于 AI 训练。详见 [docs/COMPLIANCE.md](docs/COMPLIANCE.md)。

## 文档

- [docs/PRD.md](docs/PRD.md) 产品需求与路线
- [docs/MONETIZATION.md](docs/MONETIZATION.md) 变现与收入模型（假设，非承诺）
- [docs/COMPLIANCE.md](docs/COMPLIANCE.md) 合规与安全
- [docs/schema.sql](docs/schema.sql) PostgreSQL/Supabase 版数据结构（扩容时用）

## 测试

```bash
python3 -m unittest discover -s tests -v
```

MIT License。收入数字均为模型假设，不构成承诺。
