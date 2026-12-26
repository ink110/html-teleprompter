---
name: html-teleprompter
description: 让电脑共享屏幕演示 HTML 幻灯片时，手机端同步随动显示当前页的纯口播提词（不暴露讲稿在共享屏幕、不要求重写 PPT）。支持从 HTML 抽出口播为 Markdown 文档、无口播时基于 HTML 结构生成口播草稿供确认、按用户选择的联网方式（同 Wi-Fi 默认 / 公网穿透 / Tailscale）启动服务，并生成本地双击可运行的启动文件。当用户说「用手机看HTML口播」「演讲提词同步」「把HTML演示和手机口播联动」「没有口播想生成提词稿」时使用。
---

# html-teleprompter · HTML 演示随动手机提词

## 运行前自动检查

以本技能所在文件夹为工作目录，调用工具前先执行 `python3 -B scripts/skill_check.py`。
只看本次需要的分支。缺必需项就说明缺什么、还能做什么，暂停受影响的步骤。登录、联网和权限另验。
若无法运行命令或找不到检查器，标明环境未验证，只做可核实的文字工作。不要自动安装、上传或切换外部服务。

**定位**：电脑全屏共享演示 HTML，手机只做跟随翻页的纯口播提词屏（防误触、零修改原 HTML 磁盘文件）。

> **渐进披露**：本文件只管主流程与决策路由；细节按需读取 `references/`，不一次全塞进上下文。

| 模块 | 何时读取 | 路径 |
|---|---|---|
| 口播抽取与 MD 规范 | HTML 无内置口播、或要改写/导出 `.md` 时 | [references/notes-extraction.md](references/notes-extraction.md) |
| 联网方式与选型话术 | 准备启动环境、向用户确认联网方式前 | [references/networking.md](references/networking.md) |
| 实战踩坑与经验沉淀 | 遇到环境报错、或测试发现新经验需追加时 | [references/pitfalls.md](references/pitfalls.md) |

---

## 第一步：确认 HTML 与 `.md` 口播稿

1. 运行探测脚本读取 HTML 结构与内置备注：
   ```bash
   python3 scripts/export_notes_md.py --html "<HTML路径>" --inspect
   ```
2. 按探测结果分两条路（详见 [references/notes-extraction.md](references/notes-extraction.md)）：
   - **HTML 自带口播备注**：直接导出成同目录 `<文件名>-口播稿.md`（只含每页标题 + 口播内容），提示用户可直接编辑该 `.md`。
   - **HTML 没有口播备注**：用 `--inspect-json` 读取每页标题与画面文字，**先生成只含「每页标题 + 口播内容」的 `.md` 初稿**，**暂停等用户确认并修改**后再进下一步。

启动前运行 `python3 scripts/teleprompter_sync.py --html 演示.html --notes 讲稿.md --check`。有漏页、重复页码、超出页数或占位符时，先列出问题再核对。此模式不启动服务。

## 第二步：先问联网方式（禁止替用户默认选死）

读取 [references/networking.md](references/networking.md)，向用户列出可选方案并**推荐默认走第 1 项**，等用户确认后再启动：

1. **同一个 Wi-Fi / 手机开热点给电脑连（默认推荐）**：零外网依赖、延迟最低（**前提：电脑和手机都不能开 VPN / TUN 代理**，否则会拦截局域网访问；参数 `--network wifi`）。
2. **不在同一个 Wi-Fi / 电脑需要开 VPN（手机用 4G/5G 流量 + 电脑连 Wi-Fi）**：走带随机口令保护的公网 HTTPS 隧道（优先 Cloudflare `trycloudflare.com`，参数 `--network public`）。
3. **Tailscale 私有组网**：手机和电脑都开 Tailscale 时使用（参数 `--network tailscale`）。

> **打不开兜底规则**：如果用户选了 `1`（同 Wi-Fi）但手机依然转圈打不开，不要继续死磕局域网，**先说明共享范围并获得用户授权后才可改用方案 `2`（手机流量 + 电脑 Wi-Fi 的公网模式），或提示用户改用「手机开热点给电脑连」（电脑关 VPN）**。

## 第三步：生成双击启动器并启动验证

1. 生成与演示目录同级的**双击启动文件**（macOS `.command` / Windows `.bat`，内含交互菜单：清晰展示电脑端/手机端打开地址、手动更新口播稿、打开电脑页、关闭服务），且服务运行时保存 `.md` 口播稿会自动热更新到手机：
   ```bash
   python3 scripts/teleprompter_sync.py \
     --html "<HTML路径>" --notes "<口播稿.md路径>" \
     --network <wifi|public|tailscale> --make-launcher
   ```
2. 启动服务并交接给用户：
   - **电脑演示地址**（仅本机可用）：`http://127.0.0.1:8765/`
   - **手机提词地址**（按用户所选网络输出局域网 / 公网 / Tailscale 地址，均带随机 `token`）
3. 若用户在测试中遇到问题或总结出新经验，及时补充进 [references/pitfalls.md](references/pitfalls.md)。

---

## 交付前自检

- [ ] 原 HTML 文件未被改写（仅通过服务内存注入监听脚本）
- [ ] 口播已落地为独立 `.md` 文件，无口播时已让用户确认过生成稿
- [ ] 联网方式已由用户明确确认（未替用户暗中选死公网/内网）
- [ ] 已在 HTML 同目录生成双击可运行的 `.command` / `.bat` 启动器
- [ ] 验证：公网/非本机访问 `/` 返回 `403`；带 `token` 打开 `/phone` 显示「已联动」；电脑切页后手机同步切页
