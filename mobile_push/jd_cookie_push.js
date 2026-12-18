/**
 * JDOOK 手机端自动推送 Cookie 脚本
 * 兼容：Quantumult X / Surge / Loon / Shadowrocket
 *
 * 使用方法：
 * 1. 打开电脑面板 http://127.0.0.1:8765 -> 点击「更新 Cookie」-> 复制「手机自动推送地址」。
 * 2. 将下方 PUSH_URL 替换为你复制的地址（保留引号）。
 * 3. 在 Quantumult X / Surge / Loon 中配置请求头脚本监听 ^https:\/\/api\.m\.jd\.com\/
 *    平时在手机上顺手打开一次京东 App，检测到新的 pt_key 会自动推送到电脑面板并触发今日未跑任务。
 */

const PUSH_URL = "http://替换成你的电脑局域网IP:8765/api/push_cookie?token=替换成你的TOKEN&auto_run=1";

const isQX = typeof $task !== "undefined";
const isSurgeOrLoon = typeof $httpClient !== "undefined";

function readStore(key) {
  if (typeof $prefs !== "undefined") return $prefs.valueForKey(key) || "";
  if (typeof $persistentStore !== "undefined") return $persistentStore.read(key) || "";
  return "";
}

function writeStore(key, val) {
  if (typeof $prefs !== "undefined") return $prefs.setValueForKey(val, key);
  if (typeof $persistentStore !== "undefined") return $persistentStore.write(val, key);
}

function notify(title, subtitle, body) {
  if (typeof $notify !== "undefined") $notify(title, subtitle, body);
  else if (typeof $notification !== "undefined") $notification.post(title, subtitle, body);
}

function done() {
  if (typeof $done !== "undefined") $done({});
}

(function main() {
  try {
    if (typeof $request === "undefined" || !$request.headers) {
      return done();
    }
    const headers = $request.headers;
    const cookie = headers.Cookie || headers.cookie || "";
    if (!cookie || cookie.indexOf("pt_key=") === -1 || cookie.indexOf("pt_pin=") === -1) {
      return done();
    }
    const mKey = cookie.match(/pt_key=([^;\s]+)/);
    const mPin = cookie.match(/pt_pin=([^;\s]+)/);
    if (!mKey || !mPin) return done();

    const ptKey = mKey[1];
    const ptPin = mPin[1];
    const storeKey = "jdook_last_ptkey_" + ptPin;
    const lastKey = readStore(storeKey);

    // 同一天 / 同一个 pt_key 不重复推送
    if (lastKey === ptKey) {
      return done();
    }

    const body = JSON.stringify({
      pt_key: ptKey,
      pt_pin: ptPin,
      cookie: `pt_key=${ptKey};pt_pin=${ptPin};`,
    });

    if (isQX) {
      $task
        .fetch({
          url: PUSH_URL,
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body,
        })
        .then(
          (resp) => {
            try {
              const d = JSON.parse(resp.body || "{}");
              if (d.ok) {
                writeStore(storeKey, ptKey);
                if (d.changed) notify("JDOOK Cookie 已自动同步", ptPin, d.msg || "更新成功");
              }
            } catch (e) {}
            done();
          },
          () => done()
        );
    } else if (isSurgeOrLoon) {
      $httpClient.post(
        {
          url: PUSH_URL,
          headers: { "Content-Type": "application/json" },
          body,
          timeout: 8,
        },
        (err, resp, respBody) => {
          if (!err && resp && resp.status === 200) {
            try {
              const d = JSON.parse(respBody || "{}");
              if (d.ok) {
                writeStore(storeKey, ptKey);
                if (d.changed) notify("JDOOK Cookie 已自动同步", ptPin, d.msg || "更新成功");
              }
            } catch (e) {}
          }
          done();
        }
      );
    } else {
      done();
    }
  } catch (e) {
    done();
  }
})();
