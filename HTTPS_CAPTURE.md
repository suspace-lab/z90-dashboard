# Android HTTPS 抓包

本文记录使用 Mac、Android 和 mitmproxy 分析 352 App HTTPS 流量的实验流程。
抓包仅用于自己的设备和账号。

## 准备工具

安装 mitmproxy 和 Android platform-tools：

```bash
brew install mitmproxy android-platform-tools
```

检查 ADB：

```bash
./scripts/android-check.sh
```

脚本优先使用 `$ADB`，其次使用 `$ANDROID_HOME/platform-tools/adb`，最后从
`PATH` 查找。

## 启动代理

```bash
./scripts/mitm-start.sh
```

默认端口：

- 手机 HTTP/HTTPS 代理：Mac 局域网地址的 `8080`
- mitmproxy Web UI：`http://127.0.0.1:8081`
- 本地证书和配置：`captures/mitmproxy/`

脚本会尝试打印 Mac 当前的 Wi-Fi 地址。也可以使用：

```bash
ipconfig getifaddr en0
```

## 配置 Android

在手机当前 Wi-Fi 中设置手动代理：

```text
主机：Mac 的局域网 IP
端口：8080
```

手机打开：

```text
http://mitm.it
```

按照页面提示安装 Android CA 证书。

然后打开 352 App，登录并进入 Z90 页面，在 mitmproxy Web UI 中观察：

```text
app.352air.com
api.link.aliyun.com
/uc/listBindingByAccount
/thing/properties/get
/living/thing/properties/set
```

抓包可能包含账号标识、token、设备密钥和家庭网络信息，不要提交或分享原始流量。

## 证书固定

如果 App 显示网络异常，或者 mitmproxy 只有失败的 `CONNECT`，常见日志为：

```text
Client TLS handshake failed
```

这通常表示 App 不信任用户 CA 或使用证书固定。可以仅对本地测试 APK 使用
`apk-mitm`：

```bash
cd tools-node
npm install
cd ..
./scripts/apk-mitm-patch.sh /path/to/352life.apk
```

如果 apk-mitm 无法自动找到 apktool，可以指定 jar：

```bash
APKTOOL_JAR=/path/to/apktool.jar \
  ./scripts/apk-mitm-patch.sh /path/to/352life.apk
```

输出写入被 Git 忽略的 `captures/patched-apk/`。不要分发修改后的 APK、调试签名
文件或 mitmproxy CA 私钥。

## 已完成结论

当前项目已经实现登录、OpenAccount、Aliyun 会话、属性读取、历史查询和控制。
除非服务端协议发生变化，一般不需要再次抓包。已确认的协议结论见
[Z90_RE.md](Z90_RE.md)。
