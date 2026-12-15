param(
    [string]$Script = ""
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

# 0. 自动补充项目内 OpenSSL 3 DLL 到 PATH（联网脚本 TLS 握手需要）
$OpensslDir = Join-Path $Root "utils\openssl"
if ((Test-Path $OpensslDir) -and ($env:PATH -notlike "*$OpensslDir*")) {
    $env:PATH = "$OpensslDir;$env:PATH"
}

# 1. 自动补充 Node.js 到当前会话 PATH（若系统全局未配置）
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    $WeChatNodeDir = "C:\Program Files (x86)\Tencent\微信web开发者工具"
    if (Test-Path (Join-Path $WeChatNodeDir "node.exe")) {
        $env:Path = "$WeChatNodeDir;$env:Path"
        Write-Host "[环境] 已自动挂载 Node.js: $WeChatNodeDir" -ForegroundColor DarkGray
    } else {
        Write-Warning "未检测到 node.exe，需要签名(h5st)的脚本可能会报错。"
    }
}

# 2. 默认浏览器路径
if (-not $env:FARM_BROWSER) {
    $EdgePath = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    if (Test-Path $EdgePath) {
        $env:FARM_BROWSER = $EdgePath
    }
}

# 3. 加载 .env 文件中的环境变量
$EnvFile = Join-Path $Root ".env"
if (Test-Path $EnvFile) {
    Get-Content $EnvFile -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#")) { return }
        $idx = $line.IndexOf("=")
        if ($idx -gt 0) {
            $k = $line.Substring(0, $idx).Trim()
            $v = $line.Substring($idx + 1).Trim()
            if ($v) {
                [Environment]::SetEnvironmentVariable($k, $v, "Process")
            }
        }
    }
    Write-Host "[环境] 已加载 .env 配置" -ForegroundColor DarkGray
}

# 4. 选择要运行的脚本
if (-not $Script) {
    Write-Host ""
    Write-Host "=== JDOOK 本地调试启动器 ===" -ForegroundColor Cyan
    Write-Host "常用脚本示例："
    Write-Host "  1) jd_sytj.py            - 收益统计（本地统计，无需 Cookie）"
    Write-Host "  2) jd_beans_7days_new.py - 豆子7天统计（验证 Cookie 推荐）"
    Write-Host "  3) jd_yjwc.py            - 一键完成"
    Write-Host "  4) jd_mobileFarm.py      - 东东农场"
    Write-Host "  5) jd_zddd.py            - 种豆得豆"
    Write-Host ""
    $choice = Read-Host "请输入序号 (1-5) 或直接输入脚本文件名 (如 jd_beans_7days_new.py)"
    switch ($choice.Trim()) {
        "1" { $Script = "jd_sytj.py" }
        "2" { $Script = "jd_beans_7days_new.py" }
        "3" { $Script = "jd_yjwc.py" }
        "4" { $Script = "jd_mobileFarm.py" }
        "5" { $Script = "jd_zddd.py" }
        default { $Script = $choice.Trim() }
    }
}

if (-not $Script) {
    Write-Host "未选择脚本，已退出。" -ForegroundColor Yellow
    exit 0
}
if (-not $Script.EndsWith(".py")) {
    $Script = "$Script.py"
}
$ScriptPath = Join-Path $Root $Script
if (-not (Test-Path $ScriptPath)) {
    Write-Error "找不到脚本文件: $ScriptPath"
    exit 1
}

# 5. 对需要联网的脚本预检查 OpenSSL 3 与 JD_COOKIE
if ($Script -ne "jd_sytj.py") {
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $null = python -c "import _boot, ja4_client; ja4_client._openssl()" 2>$null
    $sslOk = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $prevPref
    if (-not $sslOk) {
        Write-Warning "当前本机缺少 OpenSSL 3 (libcrypto-3.dll / libssl-3.dll)，联网脚本无法建立 TLS 连接。"
        Write-Host "请先安装 Windows 版 OpenSSL 3（例如 Win64 OpenSSL v3.x），或告诉我由我协助你配置。" -ForegroundColor Yellow
    }
    if (-not $env:JD_COOKIE -and $Script -ne "jd_wyqdzx.py") {
        Write-Warning "未检测到环境变量 JD_COOKIE！请在 .env 文件中填入你的 JD_COOKIE。"
    }
}

Write-Host "`n>>> 正在启动: python -u $Script`n" -ForegroundColor Green
python -u $ScriptPath
exit $LASTEXITCODE
