// Pad bridge client: injected into the Windows viewer page by proxy.py.
// Reads the controller with the Gamepad API (~120 Hz) and sends a 15-byte frame
// to /pad on the same origin. Written for an Xbox Series X|S controller paired
// over Bluetooth to Android Chrome ("standard" mapping), with a fallback for
// controllers that report a raw, non-standard layout.
(function () {
  "use strict";

  var MAGIC = 0x50;
  var POLL_MS = 8;          // ~120 polls per second
  var HEARTBEAT_MS = 250;   // resend unchanged state so the receiver knows we're alive

  // W3C standard indices we forward (0..16). 17+ (e.g. the Series X|S Share
  // button) has no XInput equivalent and is ignored.
  var STD_BUTTONS = 17;

  function clamp(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }
  function axis16(v) { return Math.round(clamp(+v || 0, -1, 1) * 32767); }
  function btn(b) { return !!b && (b.pressed || b.value > 0.5); }
  function bval(b) { return b ? (typeof b.value === "number" ? b.value : (b.pressed ? 1 : 0)) : 0; }

  // Trigger axes on raw layouts rest at -1 (range -1..1) on some stacks and at
  // 0 (range 0..1) on others; learn which from the lowest value ever seen.
  function trigFromAxis(v, key, mem) {
    if (typeof v !== "number") return 0;
    if (mem[key] === undefined || v < mem[key]) mem[key] = v;
    return mem[key] < -0.5 ? clamp((v + 1) / 2, 0, 1) : clamp(v, 0, 1);
  }

  // DirectInput-style hat on one axis: -1 = up, then clockwise in steps of 2/7;
  // anything above ~1 is "centred".
  function hatToDpad(v) {
    var d = { up: false, down: false, left: false, right: false };
    if (typeof v !== "number" || v > 1.05 || v < -1.05) return d;
    var pos = Math.round((v + 1) * 3.5); // 0..7
    if (pos > 7) return d;
    d.up = pos === 7 || pos === 0 || pos === 1;
    d.right = pos >= 1 && pos <= 3;
    d.down = pos >= 3 && pos <= 5;
    d.left = pos >= 5 && pos <= 7;
    return d;
  }

  // Returns {buttons(bitmask of standard indices), lt, rt (0..255), lx, ly, rx, ry}.
  function normalize(pad, mem, forceLayout) {
    var b = pad.buttons || [], a = pad.axes || [];
    var mask = 0, lt = 0, rt = 0, i;
    var layout = forceLayout || (pad.mapping === "standard" ? "standard" : "raw");

    if (layout === "standard") {
      for (i = 0; i < STD_BUTTONS && i < b.length; i++) if (btn(b[i])) mask |= (1 << i);
      lt = bval(b[6]); rt = bval(b[7]);
      return { layout: layout, buttons: mask >>> 0, lt: Math.round(clamp(lt, 0, 1) * 255),
               rt: Math.round(clamp(rt, 0, 1) * 255),
               lx: axis16(a[0]), ly: axis16(a[1]), rx: axis16(a[2]), ry: axis16(a[3]) };
    }

    // Raw fallback: Xbox-style order used by Linux/Android xpad-like drivers.
    // buttons: 0 A, 1 B, 2 X, 3 Y, 4 LB, 5 RB, 6 View, 7 Menu, 8 Xbox, 9 LS, 10 RS
    // axes:    0 LX, 1 LY, 2 LT, 3 RX, 4 RY, 5 RT, 6 dpad X, 7 dpad Y (or hat on 9)
    var map = { 0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 8, 7: 9, 8: 16, 9: 10, 10: 11 };
    for (var k in map) if (btn(b[k])) mask |= (1 << map[k]);
    // Some raw layouts also expose the triggers as buttons 6/7 *and* shift the rest;
    // only the axis form is trusted here.
    if (a.length >= 6) {
      lt = trigFromAxis(a[2], "lt", mem); rt = trigFromAxis(a[5], "rt", mem);
    }
    var up = false, down = false, left = false, right = false;
    if (a.length >= 8 && (Math.abs(a[6]) > 0.5 || Math.abs(a[7]) > 0.5)) {
      left = a[6] < -0.5; right = a[6] > 0.5; up = a[7] < -0.5; down = a[7] > 0.5;
    } else if (a.length >= 10) {
      var h = hatToDpad(a[9]); up = h.up; down = h.down; left = h.left; right = h.right;
    }
    // Dpad as buttons 11..14 on drivers that do that (only if more than 11 buttons).
    if (b.length >= 15 && !forceLayout) {
      up = up || btn(b[11]); down = down || btn(b[12]); left = left || btn(b[13]); right = right || btn(b[14]);
    }
    if (up) mask |= 1 << 12; if (down) mask |= 1 << 13; if (left) mask |= 1 << 14; if (right) mask |= 1 << 15;
    if (lt > 0.5) mask |= 1 << 6; if (rt > 0.5) mask |= 1 << 7;
    return { layout: layout, buttons: mask >>> 0, lt: Math.round(lt * 255), rt: Math.round(rt * 255),
             lx: axis16(a[0]), ly: axis16(a[1]), rx: axis16(a[3]), ry: axis16(a[4]) };
  }

  function pack(s) {
    var buf = new ArrayBuffer(15), v = new DataView(buf);
    v.setUint8(0, MAGIC); v.setUint32(1, s.buttons >>> 0, true);
    v.setUint8(5, s.lt); v.setUint8(6, s.rt);
    v.setInt16(7, s.lx, true); v.setInt16(9, s.ly, true);
    v.setInt16(11, s.rx, true); v.setInt16(13, s.ry, true);
    return buf;
  }

  // Export for tests under Node; stop here when there is no browser.
  if (typeof module !== "undefined" && module.exports) {
    module.exports = { normalize: normalize, pack: pack, hatToDpad: hatToDpad };
  }
  if (typeof window === "undefined" || typeof navigator === "undefined" || !navigator.getGamepads) return;

  var params = new URLSearchParams(location.search);
  var forceLayout = params.get("padlayout"); // "standard" or "raw" to override detection
  var mem = {};
  var ws = null, wsOpen = false, vmLinked = false;
  var lastKey = "", lastSent = 0, padName = "", layoutUsed = "";

  // ---- badge ----
  var badge = document.createElement("div");
  badge.id = "padbridge-badge";
  badge.style.cssText = "position:fixed;top:6px;right:6px;z-index:2147483647;" +
    "font:12px/1.3 system-ui,sans-serif;color:#fff;background:rgba(0,0,0,.65);" +
    "padding:4px 8px;border-radius:12px;pointer-events:auto;user-select:none;" +
    "transition:opacity .4s";
  badge.title = "Tap to hide";
  badge.addEventListener("click", function () { badge.style.opacity = badge.style.opacity === "0.15" ? "1" : "0.15"; });
  function setBadge(dot, text) { badge.innerHTML = '<span style="color:' + dot + '">\u25CF</span> ' + text; }
  function updateBadge() {
    if (!padName) setBadge("#f5a623", "Controller: press any button");
    else if (!wsOpen) setBadge("#f5a623", "Controller: connected \u2013 reconnecting\u2026");
    else if (!vmLinked) setBadge("#f5a623", "Controller: connected \u2013 waiting for Windows");
    else setBadge("#3ddc84", "Controller: connected" + (layoutUsed === "raw" ? " (fallback layout)" : ""));
  }
  function mountBadge() { if (document.body && !badge.parentNode) document.body.appendChild(badge); }
  if (document.body) mountBadge(); else document.addEventListener("DOMContentLoaded", mountBadge);

  // ---- socket ----
  function connect() {
    var url = (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/pad";
    ws = new WebSocket(url);
    ws.binaryType = "arraybuffer";
    ws.onopen = function () { wsOpen = true; lastKey = ""; updateBadge(); };
    ws.onmessage = function (e) {
      if (typeof e.data === "string") { try { vmLinked = !!JSON.parse(e.data).vm; } catch (_) {} updateBadge(); }
    };
    ws.onclose = function () { wsOpen = false; vmLinked = false; updateBadge(); setTimeout(connect, 1000); };
    ws.onerror = function () { try { ws.close(); } catch (_) {} };
  }
  connect();

  function pickPad() {
    var pads = navigator.getGamepads ? navigator.getGamepads() : [];
    var best = null;
    for (var i = 0; i < pads.length; i++) {
      var p = pads[i];
      if (!p || !p.connected) continue;
      if (!best || (p.mapping === "standard" && best.mapping !== "standard")) best = p;
    }
    return best;
  }

  var NEUTRAL = { buttons: 0, lt: 0, rt: 0, lx: 0, ly: 0, rx: 0, ry: 0 };
  function tick() {
    var pad = pickPad();
    var s;
    if (pad) {
      if (padName !== pad.id) { padName = pad.id; updateBadge(); }
      s = normalize(pad, mem, forceLayout);
      if (layoutUsed !== s.layout) { layoutUsed = s.layout; updateBadge(); }
    } else {
      if (padName) { padName = ""; updateBadge(); }
      s = NEUTRAL;
    }
    if (!wsOpen || ws.readyState !== 1) return;
    var key = [s.buttons, s.lt, s.rt, s.lx, s.ly, s.rx, s.ry].join(",");
    var now = Date.now();
    if (key !== lastKey || now - lastSent > HEARTBEAT_MS) {
      if (ws.bufferedAmount < 2048) { ws.send(pack(s)); lastKey = key; lastSent = now; }
    }
  }
  setInterval(tick, POLL_MS);
  window.addEventListener("gamepadconnected", function () { tick(); updateBadge(); });
  window.addEventListener("gamepaddisconnected", function () { tick(); updateBadge(); });
  // Release everything if the tab is hidden (Chrome stops giving pad data then).
  document.addEventListener("visibilitychange", function () {
    if (document.hidden && wsOpen && ws.readyState === 1) { ws.send(pack(NEUTRAL)); lastKey = ""; }
  });
  updateBadge();
})();
