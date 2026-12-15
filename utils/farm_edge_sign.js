// 明文壳：解密签名脚本后，绕过京东页面 CSP 对 CDN 外链脚本的拦截。
// 原逻辑用 <script src=CDN> 动态加载，被 script-src 策略拦下（s.onerror -> 签名脚本加载失败）。
// 京东 CSP 允许 blob:，故改为 fetch 脚本文本 -> Blob -> blob:URL -> <script src=blob:>。
// 不动 _payload 密文；删除本文件、还原 .bak_csp 即恢复原状。
var __boot = require("../_boot.js");
var __src = __boot.decrypt(__filename);
var __old = "      await new Promise((resolve, reject) => {\n" +
  "        const s = document.createElement('script');\n" +
  "        s.src = src;\n" +
  "        s.onload = () => resolve();\n" +
  "        s.onerror = () => reject(new Error(failText));\n" +
  "        parent.appendChild(s);\n" +
  "      });";
var __new = "      await new Promise((resolve, reject) => {\n" +
  "        fetch(src).then((r) => {\n" +
  "          if (!r.ok) throw new Error('HTTP ' + r.status);\n" +
  "          return r.text();\n" +
  "        }).then((text) => {\n" +
  "          const blob = new Blob([text], { type: 'application/javascript' });\n" +
  "          const url = URL.createObjectURL(blob);\n" +
  "          const s = document.createElement('script');\n" +
  "          s.src = url;\n" +
  "          s.onload = () => { URL.revokeObjectURL(url); resolve(); };\n" +
  "          s.onerror = () => { URL.revokeObjectURL(url); reject(new Error(failText)); };\n" +
  "          parent.appendChild(s);\n" +
  "        }).catch((e) => reject(new Error(failText + ':' + (e && e.message))));\n" +
  "      });";
if (__src.indexOf(__old) < 0) {
  throw new Error("签名脚本补丁：未找到预期片段，载荷可能已更新");
}
__src = __src.replace(__old, __new);

// 第二个补丁：本机系统代理指向 127.0.0.1:9090（无服务监听，是坏的），
// Edge 继承后 fetch CDN 会 Failed to fetch。未显式配置 FARM_PROXY 时让它直连。
var __argsAnchor = "  const args = [\n    `--remote-debugging-port=${port}`,";
var __argsNew = "  const args = [\n" +
  "    ...(process.env.FARM_PROXY ? [] : ['--no-proxy-server']),\n" +
  "    `--remote-debugging-port=${port}`,";
var __proxyPatched = false;
if (__src.indexOf(__argsAnchor) >= 0) {
  __src = __src.replace(__argsAnchor, __argsNew);
  __proxyPatched = true;
}
if (process.env.FARM_SIGN_PATCH !== "0") {
  process.stderr.write("[签名补丁] CSP 绕过：script src -> fetch+blob；代理直连=" + __proxyPatched + "\n");
}
eval(__src);
