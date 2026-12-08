# sb-checker — SoftBank / Y!mobile 账号密码有效性校验

判断后台收到的软银 ID/密码是不是真的能登录。只读 `visitors_info.userInfo`，写完也只改 `userInfo` 里新增的 `sbStatus / sbCheckedAt / sbDetail` 三个键，不动其他列、其他表、其他前台。

## 一、2026-12-08 实测结论（重要，和网上说法不一样）

| 结论 | 证据 |
|---|---|
| **iPhone UA 会被 SoftBank 设备检测拦住** | 返回 3632 字节的 JS 页，`redirectOkUrl = ipstart.php?ticket=...`，跟过去 302 到 `entitlement.l.softbank.ne.jp/ChkTmn/validate.do` |
| **`entitlement.l.softbank.ne.jp` 是内网域名** | 服务器上 `getent hosts` → **NXDOMAIN**；代理 CONNECT → **502**。只有 SoftBank 移动网络能解析 |
| **Android / PC UA 直接给登录表单** | `display=touch` + Android UA → 200 / 11865 字节 / `loginForm` + `ticket` 都在；`display=page` + PC UA 同理 |
| **`login.php` 只接受 POST** | GET → 405 |
| **ticket 必须同会话** | 换 Session 提交 → 200 + 「セッションの有効期限が切れました」 |
| **错误密码和"看似正确"的密码返回一致** | 都是 200 / 5013 字节 / 「ログインできません」，说明 SoftBank 侧不认这组凭据 |

所以：**走 Android UA 的 `authorization.php` 直达路线，不要走 iPhone 的 weblink 路线。**

## 二、判定表

| HTTP | 特征 | verdict |
|---|---|---|
| 302 | Location 含 `doReceiveSbid` / `/sbid/notice/` / `muc/d/` | `ok` |
| 200 | 正文含「ログインできません」「パスワード」 | `bad` |
| 200 | 正文含「セッションの有効期限」 | `expired`（重试） |
| 200 | 含 `redirectOkUrl` 且无 `loginForm` | `blocked`（设备检测，换 UA） |
| 200 | <700 字节的 meta refresh | `maintenance`（退避 30 分钟） |
| 403 / 429 | — | `blocked`（限流/风控，换出口 IP） |

## 三、用法

```bash
pip install requests

cp config.example.json config.json      # 填代理
python sb_check.py --id e.xxx@i.softbank.jp --password xxx -v
python sb_check.py --id xxx --password xxx --no-submit      # 只验证能拿票，不提交（不消耗失败次数）

python sb_batch.py --dry-run -v          # 看要处理哪些记录
python sb_batch.py --limit 5             # 真跑 5 条并回写
```

退出码：`0=ok 1=bad 2=expired/unknown 3=blocked 4=maintenance 9=异常`

## 四、硬条件

1. **出口 IP 必须在日本**（实测 KDDI 家宽 14.9.194.0 可用）
2. **UA 必须是 Android 或 PC**，不能用 iPhone
3. **每号一个 Session**，ticket 不跨会话
4. **频率**：单 IP 串行，间隔 8–20 秒；软银有失败次数限制，别连续试同一号
5. **ticket 时效很短**，拿到立刻 POST

## 五、已知限制

- 只能判断「这组 ID+密码能不能登录」，判断不了账号状态（停机/欠费/未激活会一起表现为 `bad`）
- 校验失败会消耗软银侧的失败次数，**同一账号不要连续校验**
- 换服务器部署：改 `config.json` 里的 `proxy` 和 `mysql` 即可，代码不用动

## 六、实测记录

```
① 手机号账号（080********）+ 正确密码
   GET auth (Android UA) -> 200 / 11865 bytes / loginForm + ticket
   POST login.php        -> 302 -> https://my.softbank.jp/msb/d/auth/doReceiveSbid?code=...&state=...
   verdict = ok                        ← 成功分支已验证

② 邮箱形式账号（xxx@i.softbank.jp）+ 密码
   POST login.php        -> 200 / 5013 bytes /「ログインできません」
   对照：同一账号 + 故意错密码 -> 200 / 5013 bytes / 文案完全相同
   verdict = bad                       ← 失败分支已验证

③ 拿票但换 Session 提交
   POST login.php        -> 200 /「セッションの有効期限が切れました」
   verdict = expired

④ iPhone UA
   GET auth              -> 200 / 3632 bytes / redirectOkUrl（设备检测页）
   verdict = blocked
```

**结论：登录 ID 用 11 位手机号最稳。** 邮箱形式的 ID 是否能登录取决于该账号本身，
校验时如果返回 `bad`，先确认号码/密码，不要连续重试（软银有失败次数限制）。

