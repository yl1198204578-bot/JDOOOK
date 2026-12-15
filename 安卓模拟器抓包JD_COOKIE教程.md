# 安卓模拟器抓包 JD_COOKIE 操作清单

目标：在 Windows 上用安卓模拟器抓真实京东 App 的 `api.m.jd.com` 请求，拿到项目脚本需要的 `JD_COOKIE`。
方案：雷电模拟器 9（root）+ Fiddler Classic + objection（破京东证书锁定）。

> 为什么用这套：iPhone 未越狱 + 京东 SSL Pinning 抓不到明文（实测 -9806）。安卓模拟器可开 root，用 objection 一条命令关掉证书校验，拿到的是真实 App 设备指纹，不存在"真登录态配假指纹"的风控破绽。

---

## 阶段一：装模拟器并开 root

1. 官网下载雷电模拟器 9：`https://www.ldmnq.com/`（选 Android 9 版本，64 位）。
2. 安装并启动，首次会创建一个默认模拟器实例。
3. 打开模拟器的「设置」→「其他设置 / 系统设置」→ 找到 **root 权限**，选择 **开启**，重启模拟器。
4. 确认 adb 可用：雷电安装目录里有 `adb.exe`（通常在 `leidian\LDPlayer9\adb.exe`）。记住这个路径，下面要用。
5. 模拟器里装好**京东 App**并登录你的账号（应用商店搜不到就用浏览器下载京东 apk 安装）。

## 阶段二：装 Python 工具（objection + frida）

在你 Windows 的 PowerShell 里执行（用项目正在用的 Python 3.7 或另装 3.10 都可以，建议新装 3.10 到用户目录）：

```powershell
python -m pip install objection frida-tools
```

objection 会自动带上匹配版本的 frida。装完验证：

```powershell
objection --version
```

## 阶段三：在模拟器里跑 frida-server

1. 下载 frida-server：到 `https://github.com/frida/frida/releases` 找与本机 `frida --version` **版本号完全一致**的 `frida-server-XX.X.X-android-x86_64.xz`（雷电是 x86_64 架构）。
2. 解压得到 `frida-server` 文件（无扩展名）。
3. 用 adb 推到模拟器并后台运行（把 `<雷电路径>` 换成你的实际路径）：

```powershell
& "<雷电路径>\adb.exe" devices
& "<雷电路径>\adb.exe" push frida-server /data/local/tmp/frida-server
& "<雷电路径>\adb.exe" shell "chmod 755 /data/local/tmp/frida-server"
& "<雷电路径>\adb.exe" shell "/data/local/tmp/frida-server &"
```

4. 验证 frida 能看到进程：

```powershell
frida-ps -U | findstr jd
```

（京东进程名一般是 `com.jingdong.app.mall`，能看到就对了。）

## 阶段四：用 objection 关掉证书锁定（关键）

1. 模拟器里**先打开京东 App**，停在首页。
2. PowerShell 执行（attach 到京东进程）：

```powershell
objection -g com.jingdong.app.mall explore
```

3. 进入 objection 交互界面后输入：

```
android sslpinning disable
```

4. 看到一堆 `Hooking ...` 输出、最后提示成功，就说明证书锁定已绕过。**保持 objection 窗口不要关**。

> 如果 `android sslpinning disable` 报脚本找不到或失败，改用备用命令：
> `android hooking watch class_method javax.net.ssl.SSLContext.init`
> 或在 objection 里执行 `android sslpinning disable --quiet`。个别新版京东可能要换 `frida-multiple-unpinning` 脚本，卡住把报错发我。

## 阶段五：装 Fiddler 证书并抓包

1. 下载安装 Fiddler Classic（免费）：`https://www.telerik.com/fiddler/fiddler-classic`。
2. Fiddler → Tools → Options → HTTPS → 勾 **Decrypt HTTPS traffic**，弹窗点 Yes 安装根证书。
3. 同页 Connections 标签：记下监听端口（默认 **8888**），勾 **Allow remote computers to connect**，重启 Fiddler。
4. 查电脑局域网 IP：`ipconfig` 看 IPv4，比如 `192.168.1.10`。
5. 模拟器里：设置 → WLAN → 长按已连接的 WiFi → 修改网络 → 显示高级选项 → 代理选**手动** → 主机名填电脑 IP、端口填 8888 → 保存。
6. 模拟器浏览器打开 `http://电脑IP:8888`，点页面里的 **FiddlerRoot certificate** 下载并安装证书（设个锁屏密码，命名为 Fiddler）。
7. **重启京东 App**（后台划掉重开），点几下页面触发请求。

## 阶段六：导出 cURL 发我

1. Fiddler 左侧列表找 `api.m.jd.com` 的请求，点中带 `functionId=` 的那条（请求体/URL 里有 functionId）。
2. 确认右侧 Raw 请求头里有 `Cookie`，含 `pt_key=` 和 `pt_pin=`，还有 `User-Agent: jdapp;android;...`、`uuid`、`x-api-eid-token`。
3. 导出 cURL 的两种方式：
   - 装插件：Tools → Options → Extensions，或直接在会话上右键 → Copy → 选 cURL（部分版本需装 "Copy as cURL" 插件）。
   - 没有插件就直接把右侧 **Raw 请求头 + 请求体** 全选复制发我，我来拼。
4. 整段发给我。`pt_key` 的值可以打码，但字段名和 `pt_pin`、`User-Agent`、`uuid`、`x-api-eid-token` 等保留。

---

## 拿到后我做的事

1. 解析 cURL/HAR/原始报文，提取 pt_key、pt_pin、User-Agent、uuid、eid_token、d_brand、d_model、osVersion、build、clientVersion。
2. 拼成 `.env` 里的 `JD_COOKIE=...`，写入。
3. 跑 `jd_beans_7days_new.py` 验证登录态有效。
4. 确认后帮你把要跑的活动脚本串成一键启动，并按低频设置（JD_REQUEST_GAP 调大）。

## 常见问题

- **frida-ps 看不到京东进程**：模拟器 root 没开，或 frida-server 没跑起来；重做阶段三。
- **objection attach 失败**：frida-server 版本和本机 frida 不一致；版本必须完全相同。
- **Fiddler 里京东请求是 CONNECT 隧道但没明文**：证书没装到模拟器，或 objection 的 sslpinning disable 没生效；回到阶段四、五核对。
- **京东提示网络异常**：证书被京东识别；确认 objection 窗口还在、disable 命令成功。
