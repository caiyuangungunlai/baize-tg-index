# BAIZE TG INDEX｜白泽全球资源索引

> 🤖 **机器人已上线，直接用：[@BaizeGlobalIndexBot](https://t.me/BaizeGlobalIndexBot)**
> 在 Telegram 打开就能搜索资源、免费提交收录、免费提交收录。
## 🌐 网页版工具（点开直接用，不用装）

**https://caiyuangungunlai.github.io/baize-tg-index/**
> ⚠️ 工具页启用中：若上方链接暂时打不开，是 GitHub Pages 尚未启用（仓库 Settings → Pages → Deploy from a branch → main → /docs → Save 后约 1 分钟可用）。

手机/电脑点开就能用：输入参数出结果，可复制/下载。免费开放使用。觉得有用可随意打赏支持：[爱发电 opcbaize](https://afdian.com/a/opcbaize)（打赏自愿，不设收费档）。先沉淀积累、做背书，项目本身未验证前不收费。
> 资源自动更新、广告到期自动下线，持续运营机制见 [docs/AUTOMATION.md](docs/AUTOMATION.md)。

**WHITE SPACE / BAIZE · Project 001** — AI + Web3 + 全球商业综合资源索引。
opc|白泽出品：借AI之翼，立财富之基，守修行之魂。

帮助用户发现有价值的公开社群、AI 工具、Web3 项目、商业资源和专业频道。
不是全品类搜索引擎：**用户主动提交 + 授权确认 + 人工审核 + 自建目录**。

## 直接能用（零配置，Python 3 标准库）

```bash
git clone https://github.com/caiyuangungunlai/baize-tg-index
cd baize-tg-index
python3 baize_tg_index.py demo     # 48 条种子 + 搜索 + 下单→核验→Sponsored 全流程演示
python3 baize_tg_index.py serve    # 网页版 （本地运行后浏览器打开））
python3 baize_tg_index.py plans    # 推荐位说明（免费开放）
python3 baize_tg_index.py stats    # 收录/搜索/订单/已核验收入
python3 baize_tg_index.py dashboard # 后台看板数据 JSON（网页看板在 /admin 登录后）
python3 baize_tg_index.py maintain --online # 每日自动维护：种子同步/链接核验/到期下线/积压报告
```

## 接 Telegram Bot（傻瓜步骤见 [docs/DEPLOY.md](docs/DEPLOY.md)）

1. Telegram 找 **@BotFather** → `/newbot`，名称 `BAIZE Global Index`，
   用户名试 `BaizeGlobalIndexBot`
2. Token 是密码，不发聊天、不上 GitHub。拿到后：

```bash
BOT_TOKEN=你的Token python3 baize_tg_index.py bot
# 给 Bot 发 /myid 拿到你的数字ID，再带管理员重启：
BOT_TOKEN=你的Token ADMIN_IDS=你的数字ID python3 baize_tg_index.py bot
```

Bot 命令：`/start`（按钮菜单）`/search 关键词` `/categories`
`/submit 名称|链接|分类|简介` `/plans` `/order 套餐|资源编号|关键词`
`/orderstatus 订单号` `/report` `/myid` `/admin`（管理员审核/核验开通）。

## 赚钱闭环（已跑通，人工核验防假截图）

```
广告主下单 → 生成订单号 BZAD-XXXXXX → 爱发电付款备注订单号
→ 截图私信 → 管理员 /admin confirm 核验开通 → 推荐位标记 Sponsored
→ 到期自动失效 → stats 只统计已核验收入
```

收录与推荐全部免费开放。免费开放使用。觉得有用可随意打赏支持：[爱发电 opcbaize](https://afdian.com/a/opcbaize)（打赏自愿，不设收费档）。先沉淀积累、做背书，项目本身未验证前不收费。

| 服务 | 说明 |
|---|---|
| 基础收录 | 免费 |
| 认证审核与资料优化 | 免费 |
| 分类/关键词推荐 | 免费 |
| 首页精选/专题推广 | 免费（人工审核） |

不承诺曝光量与转化效果。招募话术见
[docs/ADVERTISER-KIT.md](docs/ADVERTISER-KIT.md)。

## 功能

- 🔍 搜索：只返回**已审核**资源，名称/简介/标签匹配（48 条官方网站种子起步）
- 📂 五大分类：AI & Agents / Web3 / Global Business / Developer Tools / Knowledge
- ➕ 提交：授权确认必填，默认 pending，重复链接拦截
- 🛡 审核：Bot `/admin` 或网页后台（`BAIZE_ADMIN_KEY`）approve / reject / suspend
- 💰 订单：下单、爱发电付款、截图核验开通、到期失效、取消、查单、收入统计
- ⭐ 广告：分类/关键词/首页/专题推广位，**明确标记 Sponsored**，展示/点击统计
- 📊 后台数据看板：`/admin` 登录直接看——资源/提交者/广告主/搜索/点击/订单/已核验收入卡片，近14天趋势图、分类与收入分布图、点击 Top 10，手机可看；收入只算已核验订单
- 🌐 网页版 + 落地页（`docs/index.html`，可开 GitHub Pages）+ Docker/systemd 部署

## 安全加固（防攻击）

限流防刷、SQL 注入/XSS/CSRF/SSRF 防护、后台登录会话（口令不走 URL）+
爆破限流、请求体上限、安全响应头、审计日志、密钥日志脱敏，攻击用例
实测见 `tests/test_security.py`，说明见 [docs/SECURITY.md](docs/SECURITY.md)。

## 合规底线

不抓取 Telegram 全站、不复制他人数据库、不做社工库/隐私查询、不索引未授权版权资源、
不把平台数据用于 AI 训练、不刷量不暗排名。详见 [docs/COMPLIANCE.md](docs/COMPLIANCE.md)。

## 文档

- [docs/GO-LIVE.md](docs/GO-LIVE.md) 落地傻瓜手册（今晚30分钟：建Bot→看后台→收款→首单）
- [docs/DEPLOY.md](docs/DEPLOY.md) 部署手册（长期运行 systemd/Docker）
- [docs/ADVERTISER-KIT.md](docs/ADVERTISER-KIT.md) 广告主招募包与首单 7 天节奏
- [docs/PRD.md](docs/PRD.md) 产品需求与路线
- [docs/MONETIZATION.md](docs/MONETIZATION.md) 变现与收入模型（假设，非承诺）
- [docs/SECURITY.md](docs/SECURITY.md) 防黑客攻击加固（限流/注入/XSS/CSRF/SSRF/审计）
- [docs/COMPLIANCE.md](docs/COMPLIANCE.md) 合规与安全
- [docs/schema.sql](docs/schema.sql) PostgreSQL/Supabase 版数据结构（扩容时用）

## 测试

```bash
python3 -m unittest discover -s tests -v   # 25 项：功能 8 + 看板 3 + 攻击用例 14（注入/XSS/CSRF/SSRF/爆破/限流）
```

MIT License。收入数字均为模型假设或演示订单，不构成承诺。
