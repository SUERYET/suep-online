# VPN 内核放置说明（`backend/bin/`）

本目录用于存放外部 VPN 可执行文件 **`SHIEP-Pipeline.exe`**（Linux/macOS 为 `SHIEP-Pipeline`）。

## 版权与开源协议说明

- **上游项目**：[Yan233th/SHIEP-Pipeline](https://github.com/Yan233th/SHIEP-Pipeline)
- **开源协议**：GNU Affero General Public License v3.0（**AGPL-3.0**）
- **集成方式**：SUEP Online 仅将其作为**外部未修改的独立可执行文件（Sidecar）**按需启动，不将其源码并入本仓库，也不将二进制文件提交至 Git（已在根目录 `.gitignore` 中排除）。

## 获取方式

1. 前往 [SHIEP-Pipeline Releases](https://github.com/Yan233th/SHIEP-Pipeline/releases) 下载对应平台的可执行文件（**推荐 `v3.1.0+`**，已修复隧道收包卡死问题并支持 `SHIEP_PIPELINE_PASSWORD` 环境变量传参）。
2. 将 Windows 版可执行文件重命名为 `SHIEP-Pipeline.exe` 并放入本目录：
   ```text
   backend/bin/SHIEP-Pipeline.exe
   ```
3. 重启后端后，访问 `GET /api/health`，若返回 `"vpn_binary_found": true` 即表示识别成功。
