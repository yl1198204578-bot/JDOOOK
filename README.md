## 自用京东脚本,ai修改,侵权删,不上传ck只拿点助力,拿多少都写清楚了,介意的话请勿运行

## 账号必填

每个账号必须有自己的真实抓包，缺一项就打印缺什么并跳过。不能拿别的号或脚本里的值顶上。信息保存在 `cache/accounts/<pt_pin>.json`。

优先用 iPhone 抓的 Cookie。用 Stream 抓 `api.m.jd.com`，点右上角复制 cURL，整段贴进 `JD_COOKIE`。安卓环境抓的没测过，可能会有问题。

| 必填 | 抓包里的名字 | 要求 |
| --- | --- | --- |
| `pt_key`、`pt_pin` | Cookie | 登录态 |
| `user_agent` | `User-Agent` | 以 `jdapp;` 开头，并且能看出系统版本；`ep` 就在里面，整段别裁 |
| `uuid` | `uuid` | 32 到 40 位十六进制 |
| `eid_token` | `x-api-eid-token` | `jdd` 开头，长度 100–400 |
| `d_brand`、`d_model` | `d_brand`、`d_model` | 明文机型，密文丢掉 |
| `os_version` | `osVersion` | 如 `18.5` |
| `build` | `build` | 5 到 8 位数字；没抓到时自动从 UA 的 `appBuild` 取 |
| `client_version` | `clientVersion` | App 版本；没抓到时自动从 `jdapp` UA 取 |

**按脚本才需要**：`wg_token`（抓包名 `wg-sdk-token`，`jdd01` 开头、长度至少 100）。
只有 `task_wegame`（weGame）、`jd_ttgjd`（天天刮京豆）、`task_ap`（ap 活动）、
`jd_yyy`（摇一摇）、`task_finance` / `task_fish`（金融、捕鱼）这几条线会发这个字段。
没有它的账号照样能跑其它脚本，跑到这几条线时会打印「缺少 wg-sdk-token」并跳过该账号。

**守护豆田还要定位**：`area`、`longitude`、`latitude`。解析 curl 或 HAR 时写入账号缓存。请求表单里有 `area`、`lng`、`lat` 就用这三项。没有时从 Referer，或请求体 `fullUrl` 里的 `tttparams` 取：那段是带前缀的 base64 JSON，结尾被干扰码弄坏时丢掉最后一个字段再解。`gps_area`（没有就用 `un_area`、`lbsArea`）写入 `area`，`lng`、`lat` 写入经纬度。`posLng`、`gLng` 是收货地址，不取。缺任何一个，守护豆田打印并跳过该账号，其它脚本不读这三项。

**快递小哥还要微信 unionId**（抓包正文里的 `unionId`，不是 `shareUnionId`）。同一份 HAR 里只有一个 `pt_pin` 时写入这个账号。分号配置可以写 `unionId=`。也可以用环境变量 `KDXG_UNIONID`，格式 `pt_pin=unionId`，用 `&` 或换行分隔。缺了打印并跳过该账号，其它脚本不读。

`screen`、`openudid` 可以不写。没有 `openudid` 时用 `uuid`。`h5st` 每次请求现签，不写进缓存。

系统版本只认这些：iOS 13、14–15、16–17、18–19、26–27，Android 10–16。iOS 27 先用 iOS 26 的 ClientHello。

`JD_COOKIE` 可以是 HAR、curl，或用分号把上面的字段串起来。`User-Agent` 里面的分号不用转义，下一段以字段名加等号开头。多账号用 `&`、换行，或下一段直接以 `;pt_key=` 接上。只填 `pt_key` 和 `pt_pin` 时，用这个账号已有的缓存，没有或不全就跳过。设备信息写入缓存后，对应的 `JD_COOKIE` 会改成 `pt_key=...;pt_pin=...;`，下次不再重复写入。没写全的账号保持原样。

```text
pt_key=xxx;pt_pin=jd_xxx;User-Agent=jdapp;iPhone;16.1.50;;;M/5.0;appBuild/171135;uuid=0123456789abcdef0123456789abcdef01234567;x-api-eid-token=jdd...;wg-sdk-token=jdd01...;d_brand=iPhone;d_model=iPhone17,2;osVersion=18.5;build=171135;clientVersion=16.1.50
```

| 脚本                    | 活动       |
| --------------------- | -------- |
| jd_aizb.py            | AI装备     |
| jd_beans_7days_new.py | 豆子7天统计   |
| jd_byzl.py            | 捕鱼助力     |
| jd_cjyhl.py           | 抽奖赢好礼    |
| jd_cply.py            | 测评乐园     |
| jd_fzms.py            | 服装美饰     |
| jd_cjmx.py            | 超级明星     |
| jd_gjbt.py            | 国家补贴     |
| jd_hdyx.py            | 互动游戏     |
| jd_hlxyj.py           | 好礼许愿机    |
| jd_jdjx.py            | 京东惊喜     |
| jd_jdms.py            | 京东秒杀     |
| jd_jdfw.py            | 京东服务     |
| jd_jdpm.py            | 京豆拍卖     |
| jd_jdtj.py            | 京东特价     |
| jd_jdtjnc.py          | 京东特价农场   |
| jd_jdtjzd.py          | 京东特价种豆   |
| jd_jdts.py            | 京东图书     |
| jd_jdxy.py            | 京东校园     |
| jd_jdzjb.py           | 家电赚金币    |
| jd_jjg.py             | 家居馆      |
| jd_joyyj.py           | JOY游记    |
| jd_jrby.py            | 京融捕鱼     |
| jd_jrdl.py            | 金融集电量    |
| jd_jrld.py            | 金融领豆     |
| jd_jrzd.py            | 金融赚京豆    |
| jd_jyzs.py            | 交易指数     |
| jd_kbmy.py            | 看病买药     |
| jd_kdxg.py            | 快递小哥     |
| jd_lgjsh.py           | 流感季守护   |
| jd_lqzx.py            | 领券中心     |
| jd_lsxd.py            | 零散小豆     |
| jd_mobileFarm.py      | 东东农场     |
| jd_nczp.py            | 东东农场转盘   |
| jd_nygf.py            | 能源工坊     |
| jd_ppes.py            | 拍拍二手自营   |
| jd_qqg.py             | 全球购      |
| jd_qyzxld.py          | 权益中心领豆   |
| jd_qzqd.py            | 圈子签到     |
| jd_rankVote.py        | 排行榜做任务   |
| jd_sjg.py             | 手机馆      |
| jd_sytj.py            | 收益统计     |
| jd_sjq.py             | 手机圈      |
| jd_shdt.py            | 守护豆田     |
| jd_ttgjd.py           | 天天挂京豆    |
| jd_wmjq.py            | 外卖抢金券    |
| jd_wyqdzx.py          | 网页签到中心   |
| jd_yhfg.py            | 月黑风高     |
| jd_yjwc.py            | 一键完成     |
| jd_xqmh.py            | 新奇盲盒     |
| jd_zbcj.py            | 直播抽奖     |
| jd_zddd.py            | 种豆得豆     |
| jd_zhf.py             | 赚话费      |
| jd_zjd.py             | 9.9包邮砸金蛋 |

## outdate

| 脚本 | 活动 |
| --- | --- |
| outdate/jd_jdg.py | JDG抽奖 |
| outdate/jd_klhb.py | 快乐红包 |
| outdate/jd_mdll.py | 美的浏览 |
| outdate/jd_sjds.py | 晒家大赛 |
| outdate/jd_yyy.py | 摇一摇得京豆 |

各活动脚本跑完一个账号后，把这次领到的京豆和红包加进 `cache/earnings/<pt_pin>.json`。东东农场和东东农场转盘同时记领到的水滴。种豆得豆和守护豆田同时记收进成长值的收获值，统计里显示为 `🟢xN`。一个账号一个文件，同一天多次运行会累加，只保留最近三天。`jd_sytj.py` 按脚本打印这些记录，并删掉三天前的日期。

## 环境变量

| 名称 | 作用 |
| --- | --- |
| `JD_COOKIE` | 必填。写法见上面的「账号必填」。手机端脚本用，网页签到中心不读这个。 |
| `KDXG_UNIONID` | 可选，只给快递小哥用。`pt_pin=微信unionId`，用 `&` 或换行分隔。不填则用账号缓存里的 unionId。写上后记进这个号的缓存。 |
| `WEBJD_COOKIE` | 只给网页签到中心用。www.jd.com 登录后的 Cookie，里面要有 `thor`。账号名用 `pin`，没有就用 `_pst`。多账号用 `&` 或换行。不认手机端 `pt_key`。 |
| `JD_ASSIST_PIN` | 可选，所有有助力 pin 的脚本共用。被助力的 `pt_pin`，按顺序写，用 `&` 或逗号分隔。某个脚本没填自己的 `*_ASSIST_PRIORITY` 时用这个名单。填了自己的优先 pin 就只用自己的。 |
| `FARM_ASSIST_TIMES` | 可选，只给东东农场用。每个号最多被助力的次数。不填则 35 次。农场每个账号只能助力一次。作者、优先 pin 和指定助力码被助力到这个数后，后面的账号改帮下一个。 |
| `FARM_ASSIST_PRIORITY` | 可选，只给东东农场用。优先被助力的 `pt_pin`，按顺序写，用 `&` 或逗号分隔。不填则用 `JD_ASSIST_PIN`。这些号先跑，做任务时把助力码写入 `cache/farm_invite.json`，已有的不覆盖。不在开头集中获取。每个号助力成功一次即停，原来顺序里的前 2 个号先助力作者，然后按这个名单，再按 `FARM_ASSIST_CODE`，它们都被助力满 `FARM_ASSIST_TIMES` 次后再随机帮其他号。 |
| `FARM_ASSIST_CODE` | 可选，只给东东农场用。直接指定被助力的邀请码，按顺序写，用 `&` 或逗号分隔。也可以贴带 `inviteCode` 的分享链接。排在优先 pin 之后、随机互助力之前。和自己缓存里的邀请码相同则跳过。 |
| `FARM_WATER_SECONDS` | 可选，东东农场和京东特价农场用。成功浇水之间的间隔秒数。不填则 3 秒。 |
| `TJNC_ASSIST_PRIORITY` | 可选，只给京东特价农场用。被助力的 `pt_pin`，按顺序写，用 `&` 或逗号分隔。不填则用 `JD_ASSIST_PIN`。前两个号先助力作者，其他号先助力第一个号，再按这个名单。邀请码缓存在 `cache/jdtjnc_invite.json`，已有的不覆盖。 |
| `TJNC_ASSIST_CODE` | 可选，只给京东特价农场用。直接指定被助力的邀请码，按顺序写，用 `&` 或逗号分隔。也可以贴带 `inviteCode` 的分享链接。排在优先 pin 之后。和自己缓存里的邀请码相同则跳过。 |
| `TJNC_ASSIST_TIMES` | 可选，只给京东特价农场用。每个助力码最多被助力成功的次数。不填则 35 次。每个账号只能助力一次。作者、第一个号、优先 pin 和指定助力码被助力到这个数后，后面的账号不再助力它。 |
| `FISH_ASSIST_PRIORITY` | 可选，只给捕鱼助力用。被助力的 `pt_pin`，按顺序写，用 `&` 或逗号分隔。不填则用 `JD_ASSIST_PIN`。第一个号先助力作者，其余号按这个名单助力。邀请码缓存在 `cache/fish_invite.json`，取到时打印出来。 |
| `FISH_ASSIST_CODE` | 可选，只给捕鱼助力用。直接指定被助力的邀请码，按顺序写，用 `&` 或逗号分隔。也可以贴带 `inviteCode` 的分享链接。排在优先 pin 之后。和自己缓存里的邀请码相同则跳过。 |
| `FISH_ASSIST_TIMES` | 可选，只给捕鱼助力用。每个邀请码最多被助力成功的次数。不填则 10 次。作者、优先 pin 和指定邀请码被助力到这个数后，后面的账号不再助力它。 |
| `QQG_ASSIST_PRIORITY` | 可选，只给全球购用。指定被助力的 `pt_pin`，按顺序写，用 `&` 或逗号分隔。不填则用 `JD_ASSIST_PIN`。第一个号先助力作者，后面的号先助力第一个号，再按这个名单。邀请码缓存在 `cache/qqg_invite.json`，已有的不覆盖。 |
| `QQG_ASSIST_CODE` | 可选，只给全球购用。直接指定被助力的助力码，按顺序写，用 `&` 或逗号分隔。也可以贴带 `inviter` 的分享链接。排在优先 pin 之后。和自己缓存里的助力码相同则跳过。 |
| `QQG_ASSIST_TIMES` | 可选，只给全球购用。每个助力码最多被助力成功的次数。不填则 10 次。作者、第一个号、优先 pin 和指定助力码被助力到这个数后，后面的账号不再助力它。 |
| `NYGF_ASSIST_PRIORITY` | 可选，只给能源工坊用。指定被助力的 `pt_pin`，按顺序写，用 `&` 或逗号分隔。不填则用 `JD_ASSIST_PIN`。第一个号先助力作者，后面的号先助力第一个号，再按这个名单。助力码缓存在 `cache/nygf_invite.json`，已有的不覆盖。 |
| `NYGF_ASSIST_CODE` | 可选，只给能源工坊用。直接指定被助力的 openId，按顺序写，用 `&` 或逗号分隔。也可以贴带 `openId` 的分享链接。排在优先 pin 之后。和自己缓存里的助力码相同则跳过。 |
| `NYGF_ASSIST_TIMES` | 可选，只给能源工坊用。每个助力码最多被助力成功的次数。不填则 10 次。作者、第一个号、优先 pin 和指定助力码被助力到这个数后，后面的账号不再助力它。 |
| `SJG_ASSIST_PRIORITY` | 可选，只给手机馆用。指定被助力的 `pt_pin`，按顺序写，用 `&` 或逗号分隔。不填则用 `JD_ASSIST_PIN`。第一个号先助力作者，其他号先助力第一个号，再按这个名单。助力码缓存在 `cache/sjg_invite.json`，已有的不覆盖。 |
| `SJG_ASSIST_CODE` | 可选，只给手机馆用。直接指定被助力的助力码，按顺序写，用 `&` 或逗号分隔。也可以贴带 `sign_share_id` 的分享链接。排在优先 pin 之后。和自己缓存里的助力码相同则跳过。 |
| `SJG_ASSIST_TIMES` | 可选，只给手机馆用。每个助力码最多被助力成功的次数。不填则 100 次。作者、第一个号、优先 pin 和指定助力码被助力到这个数后，后面的账号不再助力它。 |
| `PLANT_ASSIST_PRIORITY` | 可选，只给种豆得豆用。被助力的 `pt_pin`，按顺序写，用 `&` 或逗号分隔。不填则用 `JD_ASSIST_PIN`。第一个号先助力作者，再按这个名单。邀请码缓存在 `cache/plant_invite.json`，已有的不覆盖。 |
| `PLANT_ASSIST_CODE` | 可选，只给种豆得豆用。直接指定被助力的助力码，按顺序写，用 `&` 或逗号分隔。也可以贴带 `inviter` 的分享链接。排在优先 pin 之后。和自己缓存里的助力码相同则跳过。 |
| `PLANT_ASSIST_TIMES` | 可选，只给种豆得豆用。每个助力码最多被助力成功的次数。不填则 17 次。作者、优先 pin 和指定助力码被助力到这个数后，后面的账号不再助力它。 |
| `AUCTION_ASSIST_PRIORITY` | 可选，只给京豆拍卖用。指定被助力的 `pt_pin`，按顺序写，用 `&` 或逗号分隔。不填则用 `JD_ASSIST_PIN`。第一个号先助力作者，后面的号先助力第一个号，再按这个名单。助力码缓存在 `cache/auction_invite.json`，已有的不覆盖。 |
| `AUCTION_ASSIST_CODE` | 可选，只给京豆拍卖用。直接指定被助力的助力码，按顺序写，用 `&` 或逗号分隔。也可以贴带 `inviteCode` 的分享链接。排在优先 pin 之后。和自己缓存里的助力码相同则跳过。 |
| `AUCTION_ASSIST_TIMES` | 可选，只给京豆拍卖用。每个助力码最多被助力成功的次数。不填则 10 次。每个账号只能助力一次。作者、第一个号、优先 pin 和指定助力码被助力到这个数后，后面的账号不再助力它。 |
| `AUCTION_GUESS_RANDOM` | 可选，只给京豆拍卖用。设为 1 时，题目里没有正确答案就从选项里随便猜。不设就只在题目带了正确答案时才猜。 |
| `KDXG_UNIONID` | 可选，只给快递小哥用。`pt_pin=微信unionId`，用 `&` 或换行分隔。不填则用账号缓存里的 unionId。写上后记进这个号的缓存。 |
| `LIVE_LOTTERY_URL` | 可选，只给直播抽奖用。直播间链接，可多行。一行里可以夹别的文字，有几个链接就认几个，可以是 u.jd.com 短链。不是直播间地址的内容跳过。 |
| `FARM_BROWSER` | 可选。Chrome / Chromium / Edge 的可执行文件路径。不填就自动找。 |
| `JD_REQUEST_GAP` | 可选，所有脚本共用。每次请求成功后的额外等待秒数。不填则 3 秒。 |
| `JD_PROXY_API` | 可选。代理提取接口的完整地址，返回一行 `ip:port`。每个账号开始时取一次。取失败只提示当前 IP 是不是不在白名单，然后不加代理直接运行。活动火爆或代理失效会重新取。连续火爆 3 次跳过当前账号。不填则直连。 |

## 账号过期通知

登录校验确认 Cookie 失效，并且这个账号已被禁用，脚本结束时才推送。没有过期账号不推。任务成功或失败不推。只在呆呆面板里跑任务时才会发，渠道建在「通知渠道」，类型选 PushPlus 或 Bark，推送范围选绑定推送。名称以 `admin` 开头的都是主渠道，例如 `admin`、`admin@bark`，都会收到合并的那一条。面板不允许两个渠道同名。同一个号再挂一种推送时，名称写成 `pt_pin@bark`，`@` 后面的类型不参与对应。

| 渠道名称 | Token | 推什么 |
| --- | --- | --- |
| 以 `admin` 开头 | 主 Token | 这次过期的账号合并成一条 |
| 一个 `pt_pin` | 这个号自己的 Token | 这个号过期时，除主渠道外再推一条 |
| 多个 `pt_pin`，用 `&` 或逗号连起来 | 这几个号共用的 Token | 这几个号里过期的合并成一条，除主渠道外再推 |

名称不是以 `admin` 开头、也没有写上这个 `pt_pin` 的账号，只进主渠道那一条。

收益统计跑完后走同一套渠道。最近三天或最近六个月有记录的账号合并成一条推给名称以 `admin` 开头的渠道，渠道名称对上的号再额外推一条。先列这三天有收益的脚本和每天合计，下面用分割线隔开最近六个月。没有记录不推。PushPlus 的收益表按 markdown 代码块发。Bark 只发各账号最近三天和有记录的月份合计，正文停在 4KB 以内。发出去才打印 `已推送Push++:admin,jd_xxxx` 或 `已推送Bark:admin@bark,jd_xxxx`。

## 环境依赖

整套脚本一起装这些就够：Python 3、`requests`、`prettytable`、Node、Chromium、Xvfb、字体、OpenSSL。

登录校验、Cookie 拆分和多账号重试在 `account_common.py`。服务器点名的活动在 `author_tasks.py`。报文加密在 `author_box.py`。这三个都不是定时任务。加密后只在密文里，入口脚本由启动器加载。

签名走浏览器调试端口，不需要 `chromium-chromedriver`。排行榜领豆这一段页面关了加固，直接请求。青龙容器没有桌面，不装虚拟显示和字体时接口容易返回 405。浏览器路径可以用环境变量 `FARM_BROWSER` 指定。

在宿主机上手动安装。`容器名称` 换成自己的青龙容器，常见是 `qinglong`。仓库目录换成面板里拉下来的文件夹，一般在 `/ql/data/scripts/` 下面。

```shell
docker exec -it 容器名称 bash
```

进容器后进入仓库目录，再执行：

```shell
cd /ql/data/scripts/仓库目录
apk add --no-cache python3 py3-requests nodejs chromium xvfb ttf-freefont font-noto libssl3
python3 -m pip install --break-system-packages prettytable
```

`apk` 会装上 Python、Node、Chromium、Xvfb、字体、OpenSSL 和 `requests`。`libssl3` 提供登录校验要用的 `libcrypto` 和 `libssl`。`prettytable` 给豆子统计用，要在仓库目录里装。旧版 pip 不认识 `--break-system-packages` 时，去掉这个参数再装一次。也可以改成执行 `sh 安装依赖.sh`。

| 包 | 作用 |
| --- | --- |
| `chromium` | 浏览器 |
| `xvfb` | 虚拟显示 |
| `ttf-freefont`、`font-noto` | 字体 |
| `libssl3` | OpenSSL，登录校验用 |

拉库只给仓库根目录下 `jd_` 开头的 `.py` 加定时任务。依赖写在第 4 个参数，会拉下来，但不加定时。黑名单里的普通文字会把匹配的路径排除，文件不再落盘。`utils` 和 `_payload` 写进黑名单后，这两个目录里的文件和 bin 都不会落盘。`outdate` 放黑名单，旧脚本不拉。

```shell
ql repo https://github.com/addasx233/JDOOOK.git "^jd_[^/]+\.py$" "outdate" "_payload|_boot|_aes|_key|proxy_pool|utils" "main" "py|js|bin"
```