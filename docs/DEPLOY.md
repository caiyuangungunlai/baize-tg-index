# 部署傻瓜手册：从零到 Bot 上线收钱

> 目标顺序别乱：①建 Bot 拿到 Token → ②本地跑通 → ③填管理员 ID →
> ④爱发电能付款 → ⑤发招募文案。Token 是密码：不发聊天、不上 GitHub。

## 第 1 步：在 Telegram 建机器人（你本人操作，约 2 分钟）

1. 打开 Telegram，搜索官方机器人 **@BotFather**（带官方认证的那个）。
2. 发送 `/newbot`。
3. 名字填：`BAIZE Global Index`
4. 用户名试：`BaizeGlobalIndexBot`（被占用就换 `BaizeIndexBot` / `opcbaize_bot`，
   必须以 bot 结尾）。
5. BotFather 回一条带 Token 的消息，形如 `123456:ABC-DEF...`，复制保存好。
6. 可选美化：`/setdescription` 填「白泽全球资源索引：AI/Web3/全球商业/开发者/知识，
   授权提交+人工审核，推广标记 Sponsored」；`/setuserpic` 传白泽头像。

## 第 2 步：本地跑起来

```bash
git clone https://github.com/caiyuangungunlai/baize-tg-index
cd baize-tg-index
python3 baize_tg_index.py demo     # 先看全流程演示（无需 Token）
BOT_TOKEN=你的Token python3 baize_tg_index.py bot
```

看到 `BAIZE TG INDEX bot polling…` 就是在线了。去 Telegram 打开你的 Bot，
发 `/start`，应出现按钮菜单；发 `/search 外贸` 应返回已审核资源。

## 第 3 步：把自己设为管理员（审核 + 核验订单）

1. Bot 在线时，给它发 `/myid`，它回你的 TG 数字 ID。
2. 停掉 Bot（Ctrl+C），带上管理员 ID 重启：

```bash
BOT_TOKEN=你的Token ADMIN_IDS=你的数字ID python3 baize_tg_index.py bot
```

3. 发 `/admin`，应看到待审核资源和待核验订单。
   审核：`/admin approve 编号`；核验付款开通：`/admin confirm 订单号`。

## 第 4 步：网页版 + 后台（可选，同一台机器）

```bash
BAIZE_ADMIN_KEY=至少16位随机强口令 python3 baize_tg_index.py serve   # 默认只绑 127.0.0.1，公网走反代 HTTPS
```

- 用户页：搜索 / 免费提交 / 下单买推荐位 / 查订单。
- 后台：打开 `/admin` 输口令登录（口令不再放 URL），点按钮审核、核验开通；登录限流防爆破。公网部署见 docs/SECURITY.md。
- 对外公开前务必用 HTTPS 反向代理（Caddy/Nginx），不要裸奔 HTTP 后台。

## 第 5 步：收款核验流程（赚钱闭环）

1. 广告主在 Bot 发 `/order keyword-7 | 资源编号 | AI` 或网页下单，得到订单号 `BZAD-XXXXXX`。
2. 广告主到爱发电 https://afdian.com/a/opcbaize 按订单金额付款
   （自选金额/对应档位），**备注填写订单号**。
   - ¥99 认证档与爱发电 ¥99 档对齐；¥199/299/599/999 用自选金额付对应数。
   - 爱发电认证未通过不影响收款，只影响站内发现；先确认两档能付款再招募。
3. 广告主把付款截图 + 订单号私信你。
4. 你核对金额与订单号无误后，在 Bot 发 `/admin confirm BZAD-XXXXXX`
   （或网页后台点「核验开通」），推荐位立即生效并标记 Sponsored，到期自动失效。
5. 查账：`python3 baize_tg_index.py stats`，`revenue_confirmed_cny`
   只统计已核验订单——这才是真实收入，别把演示/未付款订单算进去。
6. 退款/下架：`/admin cancel 订单号` 会同时停掉推荐位；退款走爱发电原路，
   人工处理并留记录。

## 长期运行三选一

### A. 自己电脑（验证期够用）
电脑开着 Bot 就在线；关机即离线。先验证有人提交、有人付费，再上服务器。

### B. VPS + systemd（推荐，有首单后）
```bash
sudo cp deploy/baize-tg-index.service /etc/systemd/system/
# 编辑该文件：填 BOT_TOKEN、ADMIN_IDS、工作目录
sudo systemctl daemon-reload && sudo systemctl enable --now baize-tg-index
journalctl -u baize-tg-index -f
```

### C. Docker
```bash
docker build -t baize-tg-index .
docker run -d --restart=unless-stopped -e BOT_TOKEN=你的Token -e ADMIN_IDS=你的数字ID \
  -v baize-data:/data -e BAIZE_DB=/data/baize.db baize-tg-index
```

## 数据与备份

- 全部数据在一个 SQLite 文件 `baize_tg_index.db`（或 `BAIZE_DB` 指定路径）。
- 备份：复制该文件即可；建议每周复制一份到别处。
- 导出已收录资源：`python3 baize_tg_index.py export > resources.csv`

## 常见问题

- **Bot 没反应**：确认进程在跑、Token 没填错、同一 Token 没在别处重复运行
  （两个进程抢 getUpdates 会互相顶掉）。
- **/admin 说无权限**：先 `/myid`，把数字 ID 填进 `ADMIN_IDS` 后重启。
- **广告主付了钱没开通**：这是设计——必须你核验截图后手动 confirm，防假截图。
- **想改价格**：改 `baize_tg_index.py` 里 `PLANS` 的 price，重启生效；
  已下单未付款的按旧价核验，别中途涨价坑人。
