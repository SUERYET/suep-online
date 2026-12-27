# SUEP Online 项目规划与架构简报

> 本文档是 **SUEP Online** 的统一上下文与架构基线，由原始规划整理并合入 Phase 0 阶段敲定的全部关键决策，后续开发与迭代均以本目录三份文档（`PROJECT_BRIEF.md`、`PRD.md`、`ARCHITECTURE.md`）为准。

---

## 1. 项目定位与已敲定决策

* **项目名称**：SUEP Online
* **项目愿景**：面向上海电力大学学生的**个人一站式校内线上活动聚合平台**，一期聚焦**自动选课系统**与**内置 VPN 校园网接入底座**，后续逐步整合课表、成绩/GPA、培养方案、考试安排、教务通知、电费查询等高频校内场景。
* **已确认的关键决策**：
  1. **单人个人工具**：仅面向单个学生账号使用（支持同一账号下的多个选课轮次 `profileId`），不开发多账号批量代抢功能。
  2. **先 WebUI，后 Electron**：一期以本地 WebUI 控制台形式开发调试，架构预留平滑演进路径，Phase 4 封装为 Electron 桌面客户端并内置校园网浏览器标签页。
  3. **内置 `SHIEP-Pipeline` VPN（Sidecar 模式）**：后端以伴生子进程方式托管 `SHIEP-Pipeline.exe`，学生无需手动敲命令行或安装官方 EasyConnect，也不修改系统全局代理。
  4. **与主力机 FlClash 代理彻底隔离**：采用独立高位回环端口、清除子进程代理环境变量、`trust_env=False` 以及显式浏览器代理绑定，确保双代理互不冲突。
  5. **内置完整浏览器内核**：WebUI 阶段采用 **Playwright Chromium** 完成统一身份认证（同时保留手动粘贴 Cookie 作为兜底方案）；进入 Electron 阶段后替换为客户端自带 Chromium。
  6. **前端技术栈**：React + TypeScript + Vite + Tailwind CSS v4（预留 `@/` 路径别名便于按需引入 shadcn/ui 组件）。

---

## 2. 校园网络与身份认证约束

* **统一身份认证（IDS）**：`https://ids.shiep.edu.cn/authserver/login`，使用学号与密码登录，跳转获取教务系统 `JSESSIONID` / `SERVERNAME` Cookie。
* **日常校内访问**：需处于校园网内网，或通过 `SHIEP-Pipeline` 连接 `https://vpn.shiep.edu.cn`（与统一身份认证共用学号和密码）虚拟接入校园网。
* **选课期间特例**：选课期间教务系统可能直接对公网开放，或启用独立域名/备用端口/直登入口，因此底座禁止写死单一 URL，支持通道切换（Endpoint Profile）。
* **网络隔离要求**：开发者与用户的日常主力机可能同时运行 FlClash 等代理软件，所有本项目的后端流量、VPN 子进程流量及内置浏览器流量必须与系统代理完全解耦。

---

## 3. 核心架构与技术栈

| 层级 | 最终选型 | 说明 |
| :--- | :--- | :--- |
| **后端** | **Python 3.13 + `uv` + FastAPI** | 与学长脚本生态一致，`asyncio` 驱动异步任务与长耗时轮询 |
| **HTTP 客户端** | **aiohttp / aiohttp-socks + httpx** | 强制 `trust_env=False`，按需走 `socks5h://127.0.0.1:18080` 或直连 |
| **VPN 内核** | **SHIEP-Pipeline.exe (Sidecar)** | 纯 Rust CLI，零权限、无 TUN、自动分流校内外流量（AGPL-3.0，外部调用） |
| **浏览器内核** | **Playwright Chromium → Electron** | WebUI 阶段负责稳定登录；Electron 阶段升级为内置校园网浏览器 |
| **通信协议** | **REST API + SSE** | REST 负责控制与查询；SSE 负责实时单向推送 VPN 日志与选课日志 |
| **前端** | **React + TypeScript + Vite + Tailwind v4** | 单页控制台（Dashboard）风格，支持亮/暗主题，后续接入 shadcn/ui |
| **本地存储** | **SQLite**（SQLModel） | Phase 1 起引入，存储配置、课程缓存、心愿单、任务状态与运行日志 |
| **运行与打包** | **Vite 代理 → 静态挂载 → Electron** | 开发期 `15173` 代理至 `18000`；成熟期 FastAPI 托管 `dist/`；后期套壳 Electron |

---

## 4. 专用端口与隔离速览

| 组件 | 地址 |
| :--- | :--- |
| 前端开发服务（Vite） | `http://127.0.0.1:15173` |
| 后端 API 服务（FastAPI） | `http://127.0.0.1:18000` |
| VPN SOCKS5 代理（SHIEP-Pipeline） | `socks5h://127.0.0.1:18080` |

详细隔离规则见 [ARCHITECTURE.md](ARCHITECTURE.md)。

---

## 5. 分阶段开发里程碑

| 阶段 | 核心目标 | 关键产出 |
| :--- | :--- | :--- |
| **Phase 0（当前）** | 代码摸底、仓库初始化与最小骨架 | Git 初始化、三份工程文档、`backend/` 健康检查、`frontend/` 控制台预览、首次提交 |
| **Phase 1（底座 + VPN）** | 可用的本地校园网与认证底座 | `core/vpn.py` Sidecar 托管、三态网络探针、Endpoint Profile、Playwright 登录 + 手动 Cookie 兜底 |
| **Phase 2（Mock + 选课闭环）** | 零风险完整跑通自动选课 | 本地 Mock EAMS 服务、课程检索与缓存、心愿单与时间冲突预检、定时/捡漏双模式引擎、SSE 日志终端 |
| **Phase 3（健壮性与单命令启动）** | 稳定可日用的 WebUI | Cookie 过期暂停与恢复、SQLite 断点续跑、声音/浏览器通知、静态构建挂载至 FastAPI |
| **Phase 4（扩展模块与桌面化）** | 验证底座复用性与桌面体验 | 接入成绩/培养方案/考试安排模块；新增 `desktop/` Electron 客户端与内置校园网浏览器标签页 |

---

## 6. 参考项目沉淀

* `SHIEP-Pipeline`：纯 Rust EasyConnect 客户端，提供分流 SOCKS5 代理及 `SHIEP_PIPELINE_PASSWORD` 环境变量传参机制。
* `SHIEP-Course-Selection-Script`：树维 EAMS 选课核心流程（顺序激活、非标准 JSON 修复、关键字判定、频率限制分析）。
* `SHIEP-PreSelection-Script`：Playwright 统一身份认证登录、成绩/培养方案/考试安排接口与学期 ID 规律。
