# SUEP Online 架构设计文档

> 本文档定义 **SUEP Online** 的系统架构、FlClash 网络隔离规范、树维 EAMS 协议基准、REST/SSE API 契约、数据存储规划与 Electron 演进方案。

---

## 1. 总体架构图

```text
┌────────────────────────────────────────────────────────────────────┐
│  前端展示层（React + TypeScript + Vite + Tailwind CSS v4）           │
│  · Phase 0-3 (WebUI)：浏览器访问 http://127.0.0.1:15173 (或 18000)   │
│  · Phase 4 (Electron)：桌面壳 + 内置校园网浏览器标签页               │
└───────────────────┬────────────────────────────┬───────────────────┘
                    │ REST API + SSE 日志流       │ (Phase 4 Electron)
                    ▼                            │ session.setProxy()
┌────────────────────────────────────────┐       │ 仅作用于校内浏览器标签
│  本地后端服务（Python + FastAPI）       │       │
│  127.0.0.1:18000                       │       │
│  ├── core/config.py   (配置与路径)      │       │
│  ├── core/vpn.py      (Sidecar 托管) ──┼───┐   │
│  ├── core/network.py  (三态探针)        │   │   │
│  ├── core/auth.py     (Playwright/Cookie│   │   │
│  ├── core/db.py       (SQLite)         │   │   │
│  ├── core/events.py   (SSE 事件总线)    │   │   │
│  └── modules/course_selector/          │   │   │
│       ├── eams_client.py               │   │   │
│       ├── engine.py                    │   │   │
│       ├── mock_eams.py                 │   │   │
│       └── router.py                    │   │   │
└───────────────────┬────────────────────┘   ▼   ▼
                    │ trust_env=False     ┌──────────────────────────┐
                    │ 按需 socks5h://     │ SHIEP-Pipeline.exe       │
                    └────────────────────►│ 127.0.0.1:18080 (SOCKS5) │
                                          │ 校内走 VPN / 校外直连     │
                                          └──────────────────────────┘
```

---

## 2. FlClash 网络隔离规范（4 条硬规则）

主力机通常同时运行 FlClash 代理软件。为确保两个网络工具互不串流、互不抢占，所有组件必须遵守以下 4 条规则：

1. **独立回环端口**：所有监听服务强制绑定 `127.0.0.1` 并避开常见代理端口（`7890`、`7891`、`1080` 等）：
   * 后端 FastAPI：`127.0.0.1:18000`
   * 前端 Vite 开发服：`127.0.0.1:15173`
   * VPN SOCKS5 监听器：`127.0.0.1:18080`（后续支持端口占用自动递增回退）
2. **清理 VPN 子进程代理环境变量**：
   * `SHIEP-Pipeline` 使用 Rust `reqwest` 访问网关登录接口，默认可能读取系统代理环境变量。
   * `core/vpn.py` 启动 `SHIEP-Pipeline.exe` 时，必须主动移除 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY`（大小写均清除），并注入 `NO_PROXY=*` 与 `no_proxy=*`，确保直连 `https://vpn.shiep.edu.cn`。
3. **Python HTTP 客户端禁用环境代理**：
   * 所有 `aiohttp.ClientSession` 与 `httpx.AsyncClient` 统一显式设置 `trust_env=False`。
   * 启用 VPN 通道时通过 `aiohttp-socks` 显式指向 `socks5h://127.0.0.1:18080`（使用 `socks5h` 确保域名交给 Pipeline 解析，从而正确命中分流规则）；直连/Mock 模式不设任何代理。
4. **内置浏览器显式代理配置**：
   * Playwright 启动 BrowserContext 时显式传 `proxy={"server": "socks5://127.0.0.1:18080"}`（或无代理直连），不继承系统代理。
   * 未来 Electron 阶段同理，为校内会话单独配置 `session.setProxy({ proxyRules: 'socks5://127.0.0.1:18080' })`。

> **关于 FlClash TUN 模式的补充提示**：如果主力机在 FlClash 中开启了 TUN 虚拟网卡，处于“规则模式（Rule）”时 `.edu.cn` 域名通常默认走 `DIRECT` 直连，与本项目兼容；若处于“全局模式（Global）”，建议用户为 `shiep.edu.cn` 添加一条 `DIRECT` 规则。

---

## 3. 树维 EAMS 教务协议基准（来自学长项目沉淀）

### 3.1 统一身份认证（Phase 1）
* 登录入口：`https://ids.shiep.edu.cn/authserver/login?service={target_url}`
* 目标跳转：`https://jw.shiep.edu.cn/eams/stdElectCourse!batchOperator.action?profileId={pid}`
* 关键 Cookie：`JSESSIONID`、`SERVERNAME`
* 验证码检测：页面存在可见 `#captchaResponse` 时判定为需要验证码，暂停并提示人工介入。

### 3.2 强制有状态会话激活序列
教务系统（EAMS）为有状态架构，调用查询或选课接口前必须按顺序预热：
1. `GET /eams/stdElectCourse.action`（同时用于校验 Cookie：`200` 有效，`302` 过期）
2. `GET /eams/stdElectCourse!defaultPage.action?electionProfile.id={profileId}`

若任一步返回非 `200` 或正文包含 `"过快"`，立即判定激活失败并停止后续动作。

### 3.3 一期选课核心接口

| 用途 | 方法与路径 | 关键参数 / 请求头 | 典型响应特征 |
| :--- | :--- | :--- | :--- |
| Cookie 校验 / 入口激活 | `GET /eams/stdElectCourse.action` | Cookie: `JSESSIONID`, `SERVERNAME` | `200` 正常；`302` Cookie 过期 |
| 选课上下文激活 | `GET /eams/stdElectCourse!defaultPage.action` | `?electionProfile.id={profileId}` | `200` 正常；含 `"过快"` 表示限流 |
| 获取可选课程列表 | `GET /eams/stdElectCourse!data.action` | `?profileId={profileId}` | 正文内嵌 **非标准 JSON 数组**（键名无引号/单引号） |
| 查询实时选课人数 | `GET /eams/stdElectCourse!queryStdCount.action` | query 参数见学期/轮次配置 | 正文内嵌 **非标准 JSON 对象** `{id: {sc, lc}}` |
| 提交选课请求 | `POST /eams/stdElectCourse!batchOperator.action` | `?profileId={profileId}`；Form: `optype=true&operator0={course_id}:true:0`；Header: `X-Requested-With: XMLHttpRequest`, `Origin`, `Referer` | 详见下方响应分类 |

### 3.4 非标准 JSON 修复与响应分类规则
* **非标准 JSON**：参考 `SHIEP-Course-Selection-Script/inquire_course_info.py` 的字符状态机 `fix_nonstandard_json()`，区分字符串内部与结构位置，仅给裸键名补引号并统一双引号，不破坏课程名中的标点。
* **选课提交响应分类**：
  * `success`：HTTP `200` 且包含 `"已经选过"`，或不含以下任何失败/错误关键字。
  * `failed`（业务终态/可捡漏重试）：包含 `["上限", "已满", "已达", "已经达到", "冲突"]`。
  * `rate_limited`（必须退避降速）：包含 `"过快"` / `"过快点击"` 或 HTTP `503`。
  * `cookie_expired`：HTTP `302`（需立即暂停任务并引导重新登录）。
  * `error`：超时、网络异常或包含 `["失败", "错误", "fail", "error"]`。

### 3.5 Phase 4 扩展模块接口预留
* 成绩查询：`GET /eams/teach/grade/course/person!search.action?all=1`（或 `?semesterId={sid}`）
* 培养方案完成度：`GET /eams/myPlanCompl.action`
* 考试安排：`GET /eams/stdExamTable!examTable.action`（或 `?semester.id={sid}`）
* **学期 ID 换算规律**：`2026-1`（2026 上半学期）= `404`，`2026-2` = `424`，即每半年 `+20`、每整年 `+40`。

---

## 4. REST + SSE API 契约规划

| 阶段 | 方法 | 路径 | 说明 |
| :--- | :--- | :--- | :--- |
| **Phase 0** | `GET` | `/api/health` | 健康检查，返回版本、阶段、端口、VPN 二进制存在状态 |
| Phase 1 | `GET` | `/api/vpn/status` | 查询 `SHIEP-Pipeline` 子进程状态、绑定端口、运行时长 |
| Phase 1 | `POST` | `/api/vpn/start` | 传入学号密码（不落盘），拉起 Sidecar 子进程 |
| Phase 1 | `POST` | `/api/vpn/stop` | 优雅终止 Sidecar 子进程并确认端口释放 |
| Phase 1 | `POST` | `/api/network/probe` | 三态网络探测（内网/VPN、公网选课通道、不可达） |
| Phase 1 | `GET` | `/api/profiles` | 获取/切换 Endpoint Profile |
| Phase 1 | `POST` | `/api/auth/login` | 启动 Playwright 登录并提取 Cookie（返回是否需要人工验证码） |
| Phase 1 | `POST` | `/api/auth/cookie` | 手动导入 Cookie 字符串作为兜底 |
| Phase 1 | `GET` | `/api/auth/status` | 校验当前会话 Cookie 是否有效 |
| Phase 1 | `POST` | `/api/auth/logout` | 清空内存凭证与当前会话 |
| Phase 2 | `POST` | `/api/courses/sync` | 激活会话并拉取课程列表缓存到 SQLite |
| Phase 2 | `GET` | `/api/courses` | 检索本地缓存课程（关键词/类型/余量筛选） |
| Phase 2 | `GET/POST/PUT/DELETE` | `/api/selector/wishlist` | 维护心愿单队列、优先级排序与时间冲突检测 |
| Phase 2 | `POST` | `/api/selector/start` | 启动选课任务（定时 / 捡漏模式 + 间隔 ≥ 1000ms） |
| Phase 2 | `POST` | `/api/selector/stop` | 安全停止当前选课任务 |
| Phase 2 | `GET` | `/api/selector/status` | 获取状态机状态与各课程进度 |
| Phase 1/2 | `GET` | `/api/events/stream` | SSE 事件流（统一推送 `vpn_log`、`selector_log`、`state_change`） |

---

## 5. SQLite 数据表规划（Phase 1 起启用）

数据文件默认存于 `data/suep_online.db`（已被 `.gitignore` 忽略），仅存非高敏业务数据：

* `endpoint_profiles`：通道名称、教务 Base URL、IDS URL、默认 `profileId`、是否启用 VPN、是否为 Mock。
* `app_settings`：主题、轮询间隔下限、通知开关、Webhook 地址等非敏感偏好。
* `course_cache`：按 `profile_id` 缓存的课程信息（`course_id`, `course_no`, `name`, `credits`, `course_type`, `teacher`, `schedule_raw`, `std_count`, `limit_count`, `updated_at`）。
* `wishlist_items`：心愿单队列（`profile_id`, `course_id`, `priority`, `status`, `last_message`, `updated_at`）。
* `selection_runs` / `selection_logs`：任务执行记录与日志回溯。

---

## 6. WebUI → Electron 平滑迁移策略

* **开发与前期使用（Phase 0–3）**：前后端完全通过相对路径 `/api/...` 通信；开发期由 Vite Proxy 转发到 `127.0.0.1:18000`，构建期由 FastAPI 直接托管 `frontend/dist`。
* **桌面封装期（Phase 4）**：新增根目录 `desktop/`（Electron），职责仅三件：
  1. 启动/监控本地 FastAPI 后端，退出时清理后端与 VPN 子进程；
  2. 将主窗口指向本地 `http://127.0.0.1:18000`（复用 100% 既有 React 前端代码）；
  3. 为“校园网浏览器”独立 `partition` 会话调用 `session.setProxy({ proxyRules: 'socks5://127.0.0.1:18080' })`，使学生在应用内直接打开 `jw.shiep.edu.cn` 等任意校内站点，且完全不影响系统其他软件网络。
