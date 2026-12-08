# -*- coding: utf-8 -*-
"""SoftBank / Y!mobile 账号密码校验（判定逻辑，可单测）。"""

OK_MARKERS = ("doReceiveSbid", "/sbid/notice/", "/muc/d/", "doReceive")
BAD_MARKERS = ("ログインできません", "パスワードが正しく", "パスワードに誤り", "認証に失敗")
LOCKED_MARKERS = ("ログインを制限", "パスワードでのログインを制限", "制限しました")
EXPIRED_MARKERS = ("セッションの有効期限", "最初から操作をやり直して")
MAINT_MARKERS = ("apology", "メンテナンス", "ご利用いただけません")
BLOCK_MARKERS = ("403 Forbidden", "Forbidden", "アクセスが集中", "しばらく時間をおいて")


def classify(status, location, body, final_url=""):
    """返回 (verdict, detail)。

    verdict ∈ ok / bad / expired / blocked / maintenance / unknown
    """
    loc = location or ""
    text = body or ""
    final = final_url or ""

    if status in (301, 302, 303, 307, 308):
        if any(k in loc for k in OK_MARKERS):
            return "ok", "302 -> " + loc[:160]
        if any(k in loc for k in ("login.php", "authorization.php", "ipng.php")):
            return "unknown", "302 -> " + loc[:160]
        return "unknown", "302 -> " + loc[:160]

    if status == 403:
        return "blocked", "HTTP 403（IP/设备被拦）"

    if status == 200:
        # SoftBank 反爬检测页：只有 redirectOkUrl/redirectNgUrl，没有表单
        if "redirectOkUrl" in text and "loginForm" not in text:
            return "blocked", "命中 SoftBank 设备检测页（ipstart/ChkTmn），非 SoftBank 网络过不去"
        # 549 字节 meta refresh 跳转页
        if len(text) < 700 and ("meta" in text.lower() and "refresh" in text.lower()):
            return "maintenance", "短跳转/维护页（%d bytes）" % len(text)
        if any(k in text for k in EXPIRED_MARKERS):
            return "expired", "セッションの有効期限（ticket/cookie 失效）"
        if any(k in text for k in LOCKED_MARKERS):
            return "locked", "账号被软银锁定（错误次数过多，次日 0 点自动解锁）"
        if any(k in text for k in BAD_MARKERS):
            return "bad", "页面提示登录失败"
        if any(k in text for k in MAINT_MARKERS):
            return "maintenance", "维护页"
        if any(k in text for k in BLOCK_MARKERS):
            return "blocked", "访问被拦"
        if "loginForm" in text or 'name="telnum"' in text:
            return "unknown", "仍是登录表单（未前进）"
        return "unknown", "200 但无法识别（len=%d）" % len(text)

    if status == 429:
        return "blocked", "HTTP 429 限流"
    if status >= 500:
        return "unknown", "上游 %d" % status
    return "unknown", "HTTP %d" % status
