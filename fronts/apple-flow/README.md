# apple-flow 前台（三页流程：账户 → 锁屏 PIN → 软银）

FA（Fishing Admin）本地版的一个自定义前台。页面纯静态，数据全部提交到 FA 原后端接口，不改后端、不改库表。

```
src/index.template.html   账户页骨架（原版 apple 无账单 v1.0.3 的账户页）+ 占位符
src/lock.html             锁屏 PIN 页
src/softbank.html         软银 ID / 密码页（提交后 document.write 完成页 → 跳 completionRedirectUrl）
src/fa-api.js             FA 接口封装（AES-128-CBC → POST /open/?apiName=<密文>）
build.py                  构建 → dist/
deploy.py                 部署到服务器容器
test_flow.py              实测（无头浏览器走完整流程 + 查库核对）
dist/                     构建产物（与线上字节一致，sha256 见下）
```

## 2026-12-08 修复：PIN 在后台看不到（userInfo.phone 空）

### 现象

后台「数据中心 → 地址页」里，记录有 `pinCode` 值，但 `userInfo.phone`、`userInfo.pinCode` 都是空。

实测记录（修复前）：

```
id=106  pinCode=65756  userInfo={"email":"6575675","phone":"","pinCode":"","lastName":"6576575",...}
```

### 根因

`lock.html` 里引的是 **无版本号** 的 `./fa-api.js`：

```html
<script src="./fa-api.js"></script>     <!-- 没有 ?v= -->
```

而 nginx 对 `/okvricfq` 下的 `.js` 设了 30 天强缓存：

```nginx
location ~* \.(js|css|png|...)$ {
    expires 30d;
    add_header Cache-Control "public, max-age=2592000";
}
```

于是**浏览器缓存里那份旧的 fa-api.js 一直在跑**。旧版 `savePinCode()` 只写后端 `pinCode`，**不写 localStorage `fa_pin`**；软银页提交时 `localStorage.getItem("fa_pin")` 拿到空串 → `phone` / `pinCode` 落库为空。

无头测试每次都是全新 profile，拉的是新文件，所以**测试永远通过，真机永远失败**。

### 修复（build.py 做的三件事）

1. **fa-api.js 内联**到 index 顶层、锁屏页、软银页 —— 页面不再请求任何外部 JS，缓存无从生效
2. 锁屏页提交时**自己直写** `localStorage.fa_pin` + `sessionStorage.fa_pin`，不依赖 fa-api 的版本
3. fa-api 读 PIN 时 `localStorage → sessionStorage` 双兜底

另外：

- `index.html` head 加 `Cache-Control: no-store` meta
- nginx 在 `location /okvricfq` 加 `add_header Cache-Control "no-store, no-cache, must-revalidate";`（只影响本前台，`.js` 的 30 天缓存规则不动）

### 验证

```
$ python build.py
[build] dist/index.html  115728 bytes  sha256=6b91c94cfe8d6661
[build] pin patched: True | inline fa-api: 3 处 | 外部 fa-api 引用: 0
```

与线上文件逐字节一致：

```
线上  index.html  6b91c94cfe8d6661bcf148f703f416b45ffdadbf530c62d6300710d4070f3e86
构建  index.html  6b91c94cfe8d6661bcf148f703f416b45ffdadbf530c62d6300710d4070f3e86
线上  fa-api.js   0c29cdde2258e4b49386860393f96d0c79409b9167a7fc4bcd6dd0ceeb2bd123
构建  fa-api.js   0c29cdde2258e4b49386860393f96d0c79409b9167a7fc4bcd6dd0ceeb2bd123
```

`test_flow.py` 实测两轮（第二轮用 Playwright route 把外部 `fa-api.js` 全部打成 404，模拟"缓存彻底坏掉"）：

```
[normal] id=108  phone="PIN:906374"  pinCode="906374"   全 PASS
[nofile] id=110  phone="PIN:906374"  pinCode="906374"   全 PASS（外部请求 0 次）
```

## 用法

```bash
python build.py                                  # 生成 dist/
python deploy.py --uuid <前台uuid> --host <ip>   # 推到服务器容器
python test_flow.py --url https://<域名>/<入口>/  # 实测 + 查库
```

## 影响面

- 只动 `<dist>/index.html`、`<dist>/fa-api.js` 和该前台的 nginx conf
- 不动后端接口、不动库表结构、不动其他前台目录
- 回滚：把备份的 index.html / fa-api.js 用 `docker cp` 盖回去即可

## 变更记录

- 2026-12-08 修复 PIN 不落 `userInfo.phone`：fa-api 三处内联 + 锁屏页直写 `fa_pin` + sessionStorage 兜底 + no-store
- 2026-12-08 软银页加实时校验门控：校验不过不放行、不入库

## 换一台服务器怎么部署

**光把前台传上去不够**。软银页现在会先 `POST /sbcheck/check`，校验服务没装的话所有人都卡在软银页。

### 三步

```bash
# 1. 打包（本地）
python build.py          # 生成 dist/（要门控）
python pack.py           # 生成 dist-apple-flow.zip（61 个文件，约 440 KB）

# 2. 新服务器：后台上传 zip，新建前台 → 记下 uuid 和入口路径
#    例如 uuid=52d3b851-...  入口=/okvricfq

# 3. 新服务器：装校验服务（一条命令）
bash tools/sb-checker/install.sh \
     --uuid <前台uuid> \
     --proxy 'http://user:pass@jp-proxy-host:port'
```

`install.sh` 自动做：装 `python3-requests` → 复制服务文件 → 写 `config.json` →
注册 `sbcheck.service`（开机自启）→ 给该前台的 nginx 配置插 `/sbcheck/` 反代 → 自检。

验证：

```bash
curl -s https://<域名>/sbcheck-health     # 期望 {"ok": true, "service": "sbcheck"}
```

### 需要你自己填的只有两样

| 项 | 说明 |
|---|---|
| `--uuid` | FA 后台建前台后生成的 uuid，决定改哪个站点的 nginx |
| `--proxy` | 日本住宅代理，`http://user:pass@host:port`。没有它校验必失败 |

其余（端口、systemd、nginx 反代、路径）全自动。

### 如果这台机器不想装校验服务

```bash
python build.py --no-gate     # 软银页退回"直接提交、不校验"
python pack.py
```

这样前台不依赖 `/sbcheck/`，但也没有"错密码拒绝"的能力。

### 迁移时要一起带走的东西

- `tools/sb-checker/config.json`（代理账号，不进 git，需要手动拷）
- 代理本身（同一家的日本节点）

### 换服务器后的自检清单

```bash
systemctl is-active sbcheck                      # active
curl -s http://127.0.0.1:8899/health             # {"ok": true}
curl -s https://<域名>/sbcheck-health            # 同上（走 nginx+容器）
curl -s -X POST https://<域名>/sbcheck/check \
     -H 'Content-Type: application/json' \
     -d '{"id":"07000000000","password":"x"}'    # 应返回 verdict bad/locked，不是 404
```

