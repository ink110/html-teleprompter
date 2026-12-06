# 实战踩坑与经验沉淀

> 本文件用于持续记录在真实演示与多轮测试中踩过的坑和对应解法，便于自己复盘及开源仓库排障。

---

## 坑 1：HTML 注入监听脚本后，页面顶部正常但正文一片空白

- **现象**：打开 `http://127.0.0.1:8765/` 后，只显示顶部标题栏，幻灯片主体和底部按钮全空白。
- **根因**：部分单文件 HTML 演示稿内部自带「演讲者窗口模板」，会在 `<script>` 的 JS 模板字符串里包含一段 `</body></html>`。如果用 `raw_html.replace("</body>", ..., 1)`，会把 `<script>` 注入进第一处 `</body>`（JS 字符串中间），导致外层 `<script>` 被提前闭合、整套运行时报语法错误。
- **解法**：注入时**必须用 `raw_html.rfind("</body>")`**，只插入在文档最末尾真正的 `</body>` 之前。

---

## 坑 2：Cloudflare 隧道连上了，但手机在公网上死活收不到翻页同步

- **现象**：`/phone?token=...` 页面能打开，但电脑切页后，公网经过 Cloudflare 的 SSE（`/api/events`）收不到推送（`curl -N` 长时间 `0 bytes received`）。
- **根因**：`trycloudflare.com` 边缘代理会对小体积或分块流式 SSE 响应做缓冲。
- **解法**：采用 **SSE + 长轮询（`/api/poll`）双通道自动降级**。手机端连上 `/api/events` 后，若 2.2 秒内未收到首条事件流，自动无缝切换到 `/api/poll`（带 `threading.Condition` 挂起等待，电脑一翻页立即唤醒返回带 `Content-Length` 的标准 JSON）。实测公网穿透下翻页延迟约 **0.3–0.7 秒**。

---

## 坑 3：Cloudflare Quick Tunnel 频繁重启触发 `429` 限流

- **现象**：短时间内重启服务 2–3 次后，`cloudflared` 报 `quick tunnel provisioning failed with status 429`。另外如果电脑开了本地 HTTP 代理（`HTTPS_PROXY`），共享出口 IP 更容易撞上 429，且 VPN TUN 网卡（如 `10.251.1.1`）会误导 UDP 探测拿错局域网 IP。
- **解法**：
  1. 启动 `cloudflared` 子进程时**剥离 `HTTPS_PROXY / HTTP_PROXY / ALL_PROXY` 环境变量**；
  2. 检测本机局域网 IP 时在 macOS 优先用 `ipconfig getifaddr en0 / en1`，避开虚拟 TUN 网卡；
  3. `--network public` 模式下，**Cloudflare 一旦返回 `429` 或失败，自动秒切系统自带的 `ssh`（`localhost.run`）HTTPS 隧道**，不让用户干等。

---

## 坑 4：macOS `launchd` 后台启动报 `Operation not permitted`；对话后台任务重启会掉

- **现象**：
  - 由 AI 会话的后台任务机制拉起的服务，一旦用户取消或应用重启就会被连带杀掉，导致浏览器打不开 `127.0.0.1:8765/`；
  - 若改用 `launchctl bootstrap` 托管跑在 `~/Documents/` 下的脚本，macOS TCC 隐私保护会拒绝 `launchd` 下的 `/usr/bin/python3` 读取文稿目录（`Errno 1: Operation not permitted`）。
- **解法**：
  - 由用户直接双击我们生成的 **`.command` 文件**（在用户自己的 Terminal 会话里跑），或由具备权限的终端用独立进程组（`start_new_session=True`）脱离托管进程运行，同时提示用户演示期间保持该终端窗口开启即可。

---

## 坑 5：HTML 里如果用了旧版浏览器的默认缓存，重开服务后界面异常

- **现象**：前一次出过错或换过端口/口令后，浏览器可能缓存旧页或旧 `token`。
- **解法**：服务端所有响应强制带 `Cache-Control: no-store`；若用户此前遇到过空白页缓存，提示按 `Cmd + Shift + R`（Windows `Ctrl + F5`）强刷一次。

---

## 坑 6：修改 `.md` 口播稿后手机端没有同步更新

- **现象**：用户在演讲中途或开演前编辑保存了 `*-口播稿.md`，但手机上看到的还是旧文本。
- **根因**：第一版服务端只在启动时解析一次 `.md` 并把 JSON 写死在初次生成的手机端 HTML 里，既不监听文件 `mtime` 变化，也没有向手机端通知版本号变化。
- **解法**：
  1. 服务端增加后台 `mtime` 监听（每秒检测一次）与 `POST /api/reload` 手动热重载接口，版本 `notesVersion` 自增后通过 SSE + 长轮询通知手机；
  2. 手机端一旦收到新版 `notesVersion`，自动请求 `/api/slides` 并原地刷新文字（不换手机链接、不断开计时器、不刷新页面）。

---

## 坑 7：双击启动文件重复点击端口冲突、缺少地址提示与关停方式

- **现象**：服务已在运行时再次双击 `.command` 会直接端口占用报错退出；首次双击终端里信息太碎，看不到清晰的「电脑端 / 手机端打开地址」，想更新或关停服务也不知道怎么操作。
- **解法**：双击启动器默认带 `--console` 参数，启动时检测端口 `8765` 是否已有运行中服务：
  - 若已有服务：直接展示当前电脑端地址、手机端地址，并弹出菜单 `[1] 更新口播稿 / [2] 打开电脑页 / [3] 关闭服务 / [4] 重启生成新链接`；
  - 若首次启动：等待隧道就绪后打印大字地址框，并常驻交互菜单可随时按 `1` 更新口播或按 `4` 关闭服务。

---

## 坑 8：长滚动网页型 HTML（非翻页 PPT）的章节识别与滚动同步

- **现象**：部分报告/展示型 HTML 不是 `.slide` 翻页结构，而是 `<header class="hero">` 加多个 `<section>` 纵向滚动（靠鼠标滚轮或左侧锚点目录跳转）。旧版脚本只认 `.slide` 和 `.is-active`，会漏掉首屏 `<header.hero>` 且滚动页面时手机端不会跟着切节。
- **解法**：
  1. `export_notes_md.py` 走通用 `<section>` 分支时，自动把开头的 `header.hero` 纳入第 01 节，并为无 `<h1>/<h2>` 的章节兜底读取 `.ch b` 标题；
  2. `teleprompter_sync.py` 注入脚本对纵向滚动页面自动挂接节流 `scroll` 监听，按视口 `42%` 基线判定当前所在章节并实时同步手机端。

---

## 坑 9：电脑开着 VPN / TUN 模式时，同 Wi-Fi 下手机访问局域网 IP 无响应

- **现象**：电脑与手机明明连在同一个 Wi-Fi，macOS 系统防火墙也已关闭，电脑本地也能打开页面，但手机访问 `http://192.168.x.x:8765/phone?...` 一直转圈无响应。
- **根因**：电脑开启 VPN 或代理工具的 **TUN 虚拟网卡模式**（如出现 `10.x.x.x` 虚拟网卡）时，如果未开启「允许局域网连接」或存在非对称路由，虚拟网卡或系统转发表会拦截/错发来自局域网设备的入站 TCP 回包。
- **解法**：
  - **最快解法（推荐）**：直接切用 `--network public`（公网隧道是由电脑主动向外发起出站连接，不受电脑 VPN 拦截局域网入站的影响）；
  - **坚持走同 Wi-Fi**：临时关闭电脑 VPN，或在代理软件中开启「允许局域网连接 / Allow LAN」并排除内网网段。

---

## 坑 10：中国大陆无 VPN 手机打开 `app.lhr.life`（SSH 备用隧道）超时，但 `trycloudflare.com` 可用

- **现象**：同一台电脑开着 VPN、手机用国内 4G/5G 流量时，此前用 `trycloudflare.com`（Cloudflare）正常联动；但某次重启因 `cloudflared` 触发 `429` 自动切到了 `app.lhr.life`（`localhost.run`），手机打开一直「网站暂无响应」。
- **根因**：`*.app.lhr.life` 解析至海外 AWS 美东 IP（如 `3.208.46.244`），国内无 VPN 手机直连极易被阻断/丢包；而 Cloudflare Anycast 节点在国内移动网络下相对可达（此前电脑测试能通 `app.lhr.life` 是因为走了电脑自身 VPN 代理）。
- **解法**：
  1. 国内跨网使用优先保证走 **Cloudflare（`trycloudflare.com`）**；遇到 `429` 限流冷却时等待 1–2 分钟重拉 Cloudflare，避免把 `app.lhr.life` 当成无痛平替；
  2. 若手机也开启 **Tailscale**，可走 `http://<Tailscale-IP>:8765/phone?token=...`。

---

*（后续多轮测试发现的新现象与技巧，继续按「现象 → 根因 → 解法」格式追加在本文件末尾。）*
