# BAIZE TG INDEX 安全加固（防黑客攻击）

零依赖标准库实现，攻击用例在 `tests/test_security.py` 实测（14 项）。

## 已落地防护

| 攻击面 | 防护 |
|---|---|
| SQL 注入 | 全参数化查询；订单号格式白名单；搜索在内存匹配不拼 SQL |
| XSS | 全部用户内容 `html.escape` 输出；CSP `default-src 'self'`；`X-Content-Type-Options: nosniff` |
| CSRF | 后台会话 Cookie `SameSite=Strict + HttpOnly`，所有后台操作带 HMAC CSRF 令牌校验 |
| SSRF | 服务器从不抓取用户 URL；提交链接只许公网 https，拦内网/回环/云元数据地址（169.254.169.254）、localhost、URL 内嵌账号、非 443 端口 |
| 后台爆破 | 口令只走环境变量且 ≥16 位；登录限流 5 次/5 分钟/IP + 失败延迟；口令常数时间比较；旧版 `/admin?key=` URL 口令已废除（不进浏览器历史/日志） |
| 会话劫持 | HMAC 签名会话（8 小时过期），篡改即失效；HTTPS 反代下自动加 `Secure` + HSTS |
| 限流/刷量 | 全站 300/分、API 60/分、提交 10/时、查单 20/分（IP 维度）；Bot 30/分/用户；同 IP 点击 60 秒去重 |
| DoS | 请求体上限 16KB（413）；慢连接 15 秒超时；只收表单 Content-Type（415）；搜索结果限 50 条 |
| 订单枚举 | 订单号 8 位随机十六进制 + 查单限流 |
| 路径穿越 | 不提供静态文件服务，`/../` 一律 404；非 GET/POST 方法 405 |
| 响应头注入 | 输入去控制字符（含 CRLF）；跳转目标复验公网 https |
| CSV 注入 | 导出时 `= + - @` 开头单元格加前缀 |
| 密钥泄露 | Token/口令只走环境变量，日志自动脱敏；数据库文件权限 600；`.env`/`*.db` 在 .gitignore |
| 审计 | 提交/审核/订单开通取消/后台登录成败/CSRF 失败全部记 `audit_log`，后台可查 |
| 指纹泄露 | Server 头不暴露 Python 版本；点击/搜索统计只存哈希 |
| 部署 | Docker 非 root 运行；systemd 沙箱（ProtectSystem/NoNewPrivileges/PrivateTmp），密钥走 EnvironmentFile 不写进 unit |

## 上线必做（运营侧）

1. `BAIZE_ADMIN_KEY` 用 20 位以上随机口令，只放环境变量/EnvironmentFile，绝不发聊天、不上 GitHub。
2. 网页默认只绑 `127.0.0.1`；公网访问走 Caddy/Nginx 反代 HTTPS，并设 `BAIZE_TRUST_PROXY=1`（否则限流按反代 IP 算）。
3. Bot Token 泄露立即去 @BotFather `/revoke` 换新。
4. 数据库定期备份；服务器只开 443/SSH，SSH 禁密码登录。
5. 流量起来后在反代/CDN 层再加一层限流与 WAF（Cloudflare 免费档即可）。

## 诚实边界

这是单文件标准库产品的应用层加固，能挡常见自动化攻击与脚本小子；
不能替代专业渗透测试，也挡不住大流量 DDoS（靠 CDN/云厂商）。
不承诺"绝对安全"，发现漏洞请私下联系维护者，不要公开利用。
