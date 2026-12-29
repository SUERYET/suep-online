# SUEP Online

[English](README.md) | 简体中文

面向上海电力大学（SUEP/SHIEP）学生的**个人一站式校内线上活动聚合平台**。

项目以 **WebUI 控制台**起步，采用 **Local-First（本地优先）** + **核心底座与业务模块解耦**架构，已封装为 **Electron 桌面客户端**（解锁内置隔离校园网浏览器）。

## 核心特性（已完成 Phase 0 – Phase 4 及选课/教务深度打磨）

- **单人个人工具与防滥用保护**：聚焦单个学生的使用体验（支持单账号下的多个选课轮次 `profileId`），不提供多账号批量代抢；桌面端启用**单实例锁**防止多开，首次启动展示 **GPL-3.0 免费开源与反倒卖声明**。
- **本地优先（Local-First）**：前后端均只绑定本机回环地址 `127.0.0.1`，请求从学生本机直连学校服务器。会话 Cookie 仅驻留内存；学号密码支持可选的 **Windows 原生 DPAPI 系统加密**保存于本机 `data/`（绝不明文落盘、绝不回传前端），并支持「一键连 VPN + 登教务」与启动自动连接。
- **网络彻底隔离（兼容 FlClash）**：内置调用 `SHIEP-Pipeline v3.1.0` 提供独立 SOCKS5 代理端口 `127.0.0.1:18080`，支持 Clash Fake-IP 自动检测，并与 FlClash 系统代理/TUN 模式共存。
- **智能选课控制台**：
  - **四大板块轮次自动发现**、53 位周次位掩码解析、课程池内冲突标黄与「隐藏冲突」过滤、支持按 ID 手动加入。
  - **双调度顺序 + 首轮顺序实时预览**：支持「严格按优先级」与「跨轮次交错（学长默认，同时抢体育+线上网课推荐）」，支持一键置顶。
  - **互斥备选组 + 冲突自动跳过**：同组内高优先级选上后自动跳过其余备选，且可自动跳过时间重叠课程。
  - **定时开抢 15 秒预热 + 双捡漏策略**：定时模式在开抢前 15 秒自动预激活轮次并保持 Keep-Alive 长连接；捡漏支持「余量监听秒抢（推荐）」与「直接轮询提交」，遇限流/抖动自动插回队列第 2 位重试，并保留 `≥1000ms` 安全间隔硬下限。
  - **战前一键体检 & 迷你周课表**：一键校验会话、时钟偏差、轮次激活和实时余量；内置周课表可视化心愿单时间分布与冲突格子。
- **教务查询中心**：
  - **学年-学期下拉选择**（不再手输 `26-1` / `404`）。
  - **成绩与 GPA**：对齐真实树维 EAMS 历年成绩表（含正考总评/最终成绩、补考通过紫色高亮、挂科标红、待出分「未发布」识别、CSV 导出）。
  - **培养方案学分**：层级可折叠大类卡片、学分进度条，默认隐藏已通过课程，单独归类「计划外已修课程」。
  - **期末考试安排**：过滤日历杂项，按日期时间排序展示已排考与待通知课程，支持 `.ics` 日历导出。
- **内置校园网浏览器（Electron 桌面端）**：
  - 自动从后端主进程安全同步登录态 Cookie，自动改写 CAS 跳转地址避免「应用未注册」，并固定白底渲染老式教务页面。
  - **自定义持久化书签**：内置教务首页、选课入口、成绩、培养计划、考试、教务处官网等，支持一键添加当前页/自定义网址（如电费充值）、管理删除与恢复默认。
- **健壮性保障**：本地 Mock 演练台（零风险全流程测试）、SQLite 运行历史与无损自动迁移、异常重启断点恢复、服务器时间校准、飞书/钉钉/Server酱 Webhook 通知。

## 专用本地端口

| 服务 | 绑定地址 | 说明 |
| :--- | :--- | :--- |
| 单命令正式/日常模式 | `http://127.0.0.1:18000` | FastAPI 同时提供 API 与打包后的前端 WebUI |
| 前端开发服务器（Vite） | `http://127.0.0.1:15173` | 仅开发模式使用，`/api` 自动代理到 `18000` |
| 内置 VPN（SHIEP-Pipeline） | `socks5h://127.0.0.1:18080` | 校园网分流隧道（Sidecar 子进程） |

## 测试上手指南（Windows 首次部署）

### 1. 准备基础环境

请确保电脑已安装：
- **Git**（拉取代码）
- **uv**（Python 环境与依赖管理）：
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
- **Node.js 20+ LTS** 与 **pnpm**：
  ```powershell
  npm install -g pnpm
  ```

> 若 PowerShell 提示「无法加载脚本 / 禁止运行脚本」，先执行一次：
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
> ```

### 2. 克隆仓库并一键初始化

```powershell
git clone https://github.com/SUERYET/suep-online.git
cd suep-online
.\setup.ps1
```

`setup.ps1` 会自动完成：
1. `backend/` Python 依赖同步（`uv sync`）
2. Playwright Chromium 浏览器内核安装（自动走国内镜像 `npmmirror`）
3. `frontend/` 依赖安装与静态打包（`pnpm install && pnpm run build`）
4. `desktop/` Electron 桌面端安装（自动走国内镜像）
5. 自动在桌面创建 **SUEP Online** 快捷方式（含专属图标）
6. 检查 `backend/bin/SHIEP-Pipeline.exe` 是否已就位

常用可选参数：
- `.\setup.ps1 -SkipDesktop`：仅使用 WebUI 时跳过 Electron 安装
- `.\setup.ps1 -SkipPlaywright`：已安装过 Chromium 时跳过下载
- `.\setup.ps1 -SkipShortcut`：不创建桌面快捷方式

### 3. 放置 VPN 内核（如需访问校园内网）

将官方 **`SHIEP-Pipeline`（推荐 `v3.1.0+`）** Windows 可执行文件重命名为 `SHIEP-Pipeline.exe`，放到 `backend/bin/SHIEP-Pipeline.exe`，详见 [backend/bin/README.md](backend/bin/README.md)。

> 暂未放置 VPN 内核也可以直接启动软件，在「选课控制台 → 切换到本地 Mock 演练」零风险体验全套功能。

### 4. FlClash / Clash TUN 模式共存配置（重要）

如果你平时开着 FlClash 的 **TUN（虚拟网卡）+ Fake-IP 模式**，直接连校园网 VPN 可能会把 `vpn.shiep.edu.cn` 解析成 `198.18.x.x` 导致超时。请在 FlClash「覆写 / Override」中添加以下配置（学校仅使用 `shiep.edu.cn` 域名）：

```yaml
dns:
  fake-ip-filter:
    - "+.shiep.edu.cn"

prepend-rules:
  - PROCESS-NAME,SHIEP-Pipeline.exe,DIRECT
  - DOMAIN-SUFFIX,shiep.edu.cn,DIRECT
```

配置后重启 FlClash，在 PowerShell 执行 `Resolve-DnsName vpn.shiep.edu.cn`，确认返回真实公网 IP（非 `198.18.x.x`）即可正常共存。

## 启动与开发命令

### 1. 启动 Electron 桌面客户端（推荐，含内置校园网浏览器）

```powershell
.\desktop.ps1
```

会自动拉起并托管本地后端，打开独立桌面窗口并解锁「校园网浏览器」标签页（仅将校内浏览流量路由至 `127.0.0.1:18080`）。若更新代码后需要重新构建前端，可加 `-Rebuild`：`.\desktop.ps1 -Rebuild`。

### 2. 仅启动 WebUI（日常浏览器访问）

```powershell
.\start.ps1
```

启动 `http://127.0.0.1:18000` 并自动打开浏览器，按 `Ctrl+C` 优雅停止后端与 VPN 子进程。常用参数：`-Rebuild`、`-NoBrowser`。

### 3. 开发者热重载模式

```powershell
.\dev.ps1
```

### 4. 运行测试与代码检查

```powershell
# 后端代码检查与单元测试
cd backend
uv run ruff check .
uv run pytest

# 前端类型检查与构建
cd frontend
pnpm run build

# 桌面端语法检查
cd desktop
node --check main.js
node --check preload.js
```

## 开源协议（License）

本项目源代码基于 **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** 协议开源。

核心条款简要说明（以英文原版 [LICENSE](LICENSE) 为准）：

- **自由使用与修改**：你可以自由使用、学习、复制和修改本项目源代码。
- **同协议开源（Copyleft）**：任何基于本项目的衍生作品或二次分发版本，**必须同样以 GPL-3.0 协议开源并公开对应源代码**。
- **保留版权与修改说明**：分发或修改时需保留原作者版权声明、许可证文本，并明确标注所作修改。
- **无担保条款**：本软件按「现状（AS IS）」提供，不附带任何明示或暗示的担保。

## 第三方组件与开源致谢

- **[SHIEP-Pipeline](https://github.com/Yan233th/SHIEP-Pipeline)**（作者：Yan233th，协议：**GNU AGPL-3.0**）：纯 Rust 实现的 EasyConnect CLI 客户端。本项目仓库不包含其源代码，仅在运行时将其作为**外部未修改的独立可执行文件（Sidecar）**按需调用。若后续制作并分发包含 `SHIEP-Pipeline.exe` 的发行压缩包/安装包，须随包保留其原始 AGPL-3.0 许可证声明及上游仓库地址。
- **[SHIEP-Course-Selection-Script](https://github.com/TEraby-E/SHIEP-Course-Selection-Script)**：树维 EAMS 选课状态激活序列、跨轮次交错与错误重试队列、非标准 JS 对象字面量解析与响应分类参考。
- **[SHIEP-PreSelection-Script](https://github.com/TEraby-E/SHIEP-PreSelection-Script)**：Playwright 统一身份认证登录、成绩/培养方案/考试安排接口与学期 ID 规律参考。
- 本项目同时基于 FastAPI、SQLModel、aiohttp、Playwright、React、Vite、Tailwind CSS、Electron 等优秀开源项目构建，各依赖组件分别遵循其各自的开源许可证。

## 免责声明与合规使用条款

1. **非官方声明**：本项目为学生个人发起的开源学习与研究项目，**与上海电力大学官方、教务处、信息化办公室或任何第三方机构无任何隶属、合作或授权关系**。
2. **合规用途**：本项目仅限于个人学习交流、软件工程实践及日常校园信息查询/选课辅助使用。**严禁**用于任何形式的商业售卖、多账号批量代抢牟利、高频压测或干扰学校网络与教务系统正常运行。软件内已设置请求间隔硬下限（`≥1000ms`），请勿自行移除或规避限速保护。
3. **隐私与本机安全**：本项目遵循 Local-First（本地优先）原则，**不包含任何遥测、统计或向开发者服务器上传账号/Cookie/教务数据的行为**。若用户主动勾选「记住账号密码」，凭据仅通过当前 Windows 用户的 DPAPI 密钥加密存储在本地 `data/credentials.dpapi.json`（不进入 Git 仓库）；请勿将 `data/` 目录分享给他人，并妥善保管本机账户安全。
4. **责任限制**：因网络波动、学校教务系统改版或限流、误操作、违规使用或软件自身缺陷导致的选课结果未达预期、数据解析偏差、账号受限或其他任何直接/间接损失，项目作者与贡献者均不承担任何责任，使用本项目即视为知晓并自行承担相应风险。
5. **沟通与下架**：若上海电力大学相关部门或任何权利方认为本项目的部分功能、内容或接口引用存在不妥之处，请通过仓库 Issues 或联系维护者告知，我们将在确认后第一时间配合修改或下架。
