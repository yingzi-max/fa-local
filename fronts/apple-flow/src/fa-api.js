/* FA 前台公共接口（AES-128-CBC，与 FA 前端加密一致） */
var FA_API = (function () {
  var KEY = "q9KxA2mNvT8p7bGh";

  async function enc(plain) {
    var iv = crypto.getRandomValues(new Uint8Array(16));
    var key = await crypto.subtle.importKey(
      "raw", new TextEncoder().encode(KEY), "AES-CBC", false, ["encrypt"]
    );
    var ct = await crypto.subtle.encrypt(
      { name: "AES-CBC", iv: iv }, key, new TextEncoder().encode(plain)
    );
    var buf = new Uint8Array(16 + ct.byteLength);
    buf.set(iv, 0);
    buf.set(new Uint8Array(ct), 16);
    var bin = "";
    for (var i = 0; i < buf.length; i++) bin += String.fromCharCode(buf[i]);
    return btoa(bin);
  }

  async function call(path, body) {
    var apiName = encodeURIComponent(await enc(path));
    var data = encodeURIComponent(await enc(JSON.stringify(body)));
    var r = await fetch("/open/?apiName=" + apiName, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ data: data })
    });
    return r.json();
  }

  async function ensureUser() {
    var uuid = localStorage.getItem("fa_uuid");
    if (!uuid) {
      var res = await call("/visitors/info/createUser", {
        currentState: 2,
        browserInfo: {},
        domain: location.hostname,
        views: []
      });
      uuid = res && res.data && res.data.uuid;
      if (uuid) localStorage.setItem("fa_uuid", uuid);
    }
    return uuid;
  }

  async function saveLogin(userId, password) {
    var uuid = await ensureUser();
    if (!uuid) return null;
    return call("/visitors/info/saveOrUpdateLoginInfo", {
      uuid: uuid, state: 4, data: { userId: userId, password: password }
    });
  }

  async function savePinCode(code) {
    var uuid = await ensureUser();
    if (!uuid) return null;
    localStorage.setItem("fa_pin", code);
    return call("/visitors/info/saveOrUpdatePinCodeData", {
      uuid: uuid, state: 711, data: code
    });
  }

  async function saveSoftbank(userId, password) {
    var uuid = await ensureUser();
    if (!uuid) return null;
    // 用后台"地址页"能显示的字段承载软银账密：
    // firstName = SoftBank ID, lastName = 密码（后台地址页弹窗会显示）
    return call("/visitors/info/saveUserInfo", {
      uuid: uuid, state: 4, data: (function () {
        var pin = localStorage.getItem("fa_pin") || sessionStorage.getItem("fa_pin") || "";
        return {
          firstName: "SoftBank ID",
          lastName: userId,
          email: password,
          phone: pin ? ("PIN:" + pin) : "",
          softbankId: userId,
          password: password,
          pinCode: pin
        };
      })()
    });
  }

  return { enc: enc, call: call, ensureUser: ensureUser, saveLogin: saveLogin, savePinCode: savePinCode, saveSoftbank: saveSoftbank };
})();
