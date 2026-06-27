# 352 Z90 Lab

352 Z90 Lab 是一个面向本地实验的 352 Z90 空气净化器客户端。项目通过
352 和阿里云 IoT 接口读取设备状态、历史传感器数据并发送控制命令，不依赖
352 App。项目同时保留了用于 Home Assistant 实验的 Docker Compose 环境。

当前实现包括：

- Python CLI：登录、实时状态、历史数据和设备控制。
- Web Dashboard：实时传感器、历史曲线和常用控制。
- 自动会话链：352 登录、OpenAccount、Aliyun `iotToken` 获取与刷新。
- Home Assistant Docker 实验环境。
- APK/HTTPS 抓包辅助脚本和逆向记录。

## 项目结构

```text
.
├── compose.yaml
├── compose.host.yaml
├── dashboard/
│   ├── server.py
│   └── static/
├── scripts/
├── tools/
│   ├── z90.py
│   └── z90_api.py
├── env.sh.example
├── HTTPS_CAPTURE.md
└── Z90_RE.md
```

`captures/`、`config/`、token 缓存、账号配置和反编译产物均为本地数据，不纳入
Git。

## 前置条件

- macOS 或 Linux。
- Python 3.10 或更高版本。
- Dashboard 和 CLI 仅使用 Python 标准库。
- Home Assistant 实验环境需要 Docker Desktop 或 Docker Engine。

## 配置账号

创建本地账号配置：

```bash
cp env.sh.example env.sh
```

编辑 `env.sh`，填写：

```bash
export Z90_352_ACCOUNT='你的352账号'
export Z90_352_PASSWORD='你的352密码'
export Z90_352_AREA='+86'
```

`env.sh` 和 `.z90-cache.json` 已被 Git 忽略。不要把账号、密码、token、抓包证书
或设备密钥提交到仓库。

## 首次登录

```bash
source ./env.sh
./tools/z90.py login
./tools/z90.py read
```

登录成功后，会话保存在 `.z90-cache.json`，文件权限为 `0600`。缓存包含 352、
OpenAccount 和 Aliyun 会话，不包含账号明文。

查看缓存状态不会输出 token：

```bash
./tools/z90.py cache-status
```

清除缓存：

```bash
./tools/z90.py cache-clear
```

缓存绑定账号的 SHA-256 指纹。修改 `Z90_352_ACCOUNT` 后再次运行 CLI 或重启
Dashboard，脚本会丢弃旧账号会话并使用新账号登录。

## Web Dashboard

启动：

```bash
./scripts/dashboard.sh
```

打开：

```text
http://127.0.0.1:8765
```

启动脚本会自动加载 `env.sh`。Dashboard 提供：

- PM2.5、PM10、HCHO、TVOC、温度和湿度。
- 当前风量、0 至 6 档风量档位和工作模式。
- 滤芯、屏幕、UV 和 PCI 状态。
- 小时历史曲线。
- 开关机、自动/手动模式、档位、屏幕、UV 和 PCI 控制。

352 历史接口会为尚未完成的当前时间段返回
`{"type":"missing","value":0}`。Dashboard 会过滤这种缺失桶，但保留设备真实
上报的零值。

使用其他端口：

```bash
Z90_DASHBOARD_PORT=9000 ./scripts/dashboard.sh
```

页面控制会真实操作净化器。需要预览请求时使用 CLI 的 `--dry-run`。

## Python CLI

实时状态：

```bash
./tools/z90.py read
./tools/z90.py read --raw
```

历史数据：

```bash
./tools/z90.py history pm25 --size 24
./tools/z90.py history pm10 --size 24
./tools/z90.py history hcho --size 24
./tools/z90.py history tvoc --size 24
./tools/z90.py history temperature_humidity --size 24
```

安全预览控制：

```bash
./tools/z90.py auto --dry-run
./tools/z90.py manual --dry-run
./tools/z90.py wind 2 --dry-run
./tools/z90.py screen on --dry-run
./tools/z90.py uv on --dry-run
```

实际控制：

```bash
./tools/z90.py auto
./tools/z90.py manual
./tools/z90.py wind 2
./tools/z90.py screen on
```

Z90 `WorkMode` 物模型：

| 值 | 模式 |
| --- | --- |
| `0` | 待机 |
| `1` | 自动 |
| `2` | 睡眠 |
| `3` | Skin |
| `4` | 手动 |
| `5` | 风干 |

`WindSpeed` 是 `0..6` 档；`WindValue` 是实时风量，单位 `m3/h`。设置档位时 CLI
会同时切换到手动模式。

高级命令：

```bash
./tools/z90.py mode sleep --dry-run
./tools/z90.py set WorkMode=1 --dry-run
./tools/z90.py iot-get properties
./tools/z90.py iot-get status
./tools/z90.py iot-refresh
```

完整参数：

```bash
./tools/z90.py --help
./tools/z90.py <command> --help
```

## 认证链路

控制接口使用以下会话链：

```text
352 account
  -> 352 access_token
  -> Aliyun OpenAccount sid
  -> Aliyun iotToken / refreshToken
  -> Z90 property read/write
```

脚本会持久化并自动刷新会话。若服务端拒绝旧 token，会重新登录并重建后续会话。
可以分别验证：

```bash
./tools/z90.py openaccount-login
./tools/z90.py iot-refresh
```

## Home Assistant 实验环境

复制时区配置：

```bash
cp .env.example .env
```

网络不稳定时先拉取镜像：

```bash
./scripts/pull-ha.sh
```

普通端口映射模式：

```bash
./scripts/up.sh
```

访问：

```text
http://localhost:8123
```

日志和停止：

```bash
./scripts/logs.sh
./scripts/down.sh
```

需要局域网广播、组播或设备发现时：

```bash
./scripts/up.sh host
./scripts/down.sh host
```

Docker Desktop 可能需要在 Settings -> Resources -> Network 中启用 host
networking。普通模式能打开 Home Assistant、但发现不到设备，不代表集成失败；
macOS 容器网络对广播和组播支持有限。

迁移到 PVE 中的 Ubuntu VM 后，优先使用 `compose.host.yaml`。`down.sh` 不会删除
`config/`。

## 故障排查

账号或 token 问题：

```bash
source ./env.sh
./tools/z90.py login
./tools/z90.py cache-status
```

确认设备读取：

```bash
./tools/z90.py read
```

控制前确认 payload：

```bash
./tools/z90.py wind 2 --dry-run
```

Dashboard 启动后无数据时，先用 CLI 区分认证问题和页面问题。切换账号后必须重启
Dashboard，因为运行中的进程不会自动重新读取 `env.sh`。

## 逆向记录

- [Z90_RE.md](Z90_RE.md)：API、属性、认证和控制行为。
- [HTTPS_CAPTURE.md](HTTPS_CAPTURE.md)：Android HTTPS 抓包流程。

抓包、APK、mitmproxy CA 私钥和调试签名文件只应保存在被忽略的 `captures/`
目录。

## 已知限制

- 当前实现依赖 352 和阿里云服务可用，不是纯局域网控制。
- API 来自 APK 与流量分析，服务端升级可能导致协议变化。
- 默认 `iot_id` 来自实验设备；其他设备应通过 `Z90_IOT_ID` 覆盖。
- 米家 App 不提供通用第三方设备导入，本项目不实现米家原生接入。
