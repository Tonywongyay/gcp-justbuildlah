/* Invisible bridge injected into proxied 2005 webpages for IE6/Firefox shell sync */
(function () {
  if (window.__RETRO_BRIDGE_INSTALLED__) return;
  window.__RETRO_BRIDGE_INSTALLED__ = true;

  var meta = window.__RETRO_2005__ || {};
  var isSubframe = !!meta.subframe;

  function post(type, payload) {
    try {
      if (window.parent && window.parent !== window) {
        window.parent.postMessage(
          Object.assign({ __retro2005: true, type: type }, payload || {}),
          "*"
        );
      }
    } catch (e) {}
  }

  // Report page metadata immediately (only for main viewport document)
  if (!isSubframe) {
    post("page_loaded", {
      url: meta.url || "",
      ts: meta.ts || "",
      requestedTs: meta.requestedTs || "",
      dateLabel: meta.dateLabel || "",
      strict: meta.strict !== false,
      title: document.title || meta.title || meta.url || "",
      sizeKb: meta.sizeKb || 0,
      isGoogle: !!meta.isGoogle
    });
  }

  // Catch legacy 2005 JS errors gracefully (classic IE6 yellow warning icon!)
  window.onerror = function (msg) {
    if (!isSubframe) {
      post("js_error", { message: String(msg || "Script error") });
    }
    return true;
  };

  // Intercept window.open so popups respect our 2005 browser & Pop-up Blocker!
  var origOpen = window.open;
  window.open = function (url, name) {
    if (url && typeof url === "string") {
      post("popup_request", { url: url, name: name || "" });
    }
    return null;
  };

  // Hover status bar preview (shows clean original 2005 URL!)
  document.addEventListener(
    "mouseover",
    function (e) {
      var el = e.target;
      while (el && el.tagName !== "A" && el.tagName !== "AREA") {
        el = el.parentElement;
      }
      if (el) {
        var realUrl = el.getAttribute("data-retro-url") || el.getAttribute("href") || "";
        if (realUrl && !realUrl.startsWith("javascript:")) {
          post("hover", { url: realUrl });
        }
      }
    },
    true
  );

  document.addEventListener(
    "mouseout",
    function (e) {
      var el = e.target;
      while (el && el.tagName !== "A" && el.tagName !== "AREA") {
        el = el.parentElement;
      }
      if (el) {
        post("hover", { url: "" });
      }
    },
    true
  );

  // Intercept clicks for navigation indicator + Ctrl/Middle-click/target="_blank" new tab!
  document.addEventListener(
    "click",
    function (e) {
      var el = e.target;
      while (el && el.tagName !== "A" && el.tagName !== "AREA") {
        el = el.parentElement;
      }
      if (!el) return;
      var href = el.getAttribute("href") || "";
      var realUrl = el.getAttribute("data-retro-url") || "";
      if (!href || href.startsWith("#") || href.startsWith("javascript:")) return;

      if (e.ctrlKey || e.metaKey || e.button === 1 || el.getAttribute("data-retro-newtab") === "1") {
        e.preventDefault();
        post("open_tab", { url: realUrl || href, proxyHref: href });
        return;
      }
      if (!isSubframe) {
        post("nav_start", { url: realUrl || href });
      }
    },
    true
  );

  // Intercept form submissions on 2005 sites so GET searches & forms route cleanly through our proxy!
  document.addEventListener(
    "submit",
    function (e) {
      var form = e.target;
      if (!form || form.tagName !== "FORM") return;
      var retroAction = form.getAttribute("data-retro-action");
      var actionAttr = form.getAttribute("action") || "";

      // Let native local /google* forms submit directly after notifying shell
      if (actionAttr.startsWith("/google")) {
        if (!isSubframe) {
          post("nav_start", { url: "http://www.google.com/search" });
        }
        return;
      }

      if (retroAction) {
        e.preventDefault();
        var fd = new FormData(form);
        var params = new URLSearchParams();
        fd.forEach(function (v, k) {
          if (typeof v === "string") params.append(k, v);
        });
        var qs = params.toString();
        var targetUrl = retroAction;
        if (qs) {
          targetUrl += (targetUrl.indexOf("?") === -1 ? "?" : "&") + qs;
        }
        var ts = meta.requestedTs || meta.ts || "20050615";
        var strict = meta.strict !== false ? "1" : "0";
        post("nav_start", { url: targetUrl });
        window.location.href =
          "/browse?url=" +
          encodeURIComponent(targetUrl) +
          "&ts=" +
          encodeURIComponent(ts) +
          "&strict=" +
          strict;
      }
    },
    true
  );

  // On DOMContentLoaded: finalize title & replace broken Flash objects with authentic 2005 Flash placeholders
  document.addEventListener("DOMContentLoaded", function () {
    if (!isSubframe && document.title) {
      post("title_update", { title: document.title });
    }

    var swfs = document.querySelectorAll("[data-retro-swf]");
    for (var i = 0; i < swfs.length; i++) {
      var el = swfs[i];
      var swfUrl = el.getAttribute("data-retro-swf") || "movie.swf";
      var fname = swfUrl.split("/").pop().split("?")[0] || "flash.swf";
      var w = el.getAttribute("width") || el.offsetWidth || 300;
      var h = el.getAttribute("height") || el.offsetHeight || 120;
      if (Number(w) < 60 && String(w).indexOf("%") === -1) w = 180;
      if (Number(h) < 40 && String(h).indexOf("%") === -1) h = 80;
      var box = document.createElement("div");
      box.style.cssText =
        "display:inline-flex;flex-direction:column;align-items:center;justify-content:center;" +
        "width:" + (String(w).indexOf("%") !== -1 ? w : w + "px") + ";" +
        "height:" + (String(h).indexOf("%") !== -1 ? h : h + "px") + ";" +
        "background:#f0efe6;border:1px solid #808080;box-shadow:inset 1px 1px 0 #fff;" +
        "font-family:Tahoma,Arial,sans-serif;font-size:11px;color:#333;text-align:center;" +
        "padding:6px;box-sizing:border-box;overflow:hidden;vertical-align:middle;";
      box.innerHTML =
        '<div style="width:26px;height:26px;background:#cc0000;color:#fff;font-family:Georgia,serif;font-weight:bold;font-style:italic;font-size:19px;line-height:26px;border-radius:3px;margin-bottom:4px;box-shadow:1px 1px 0 #600;">f</div>' +
        '<div style="font-weight:bold;color:#000;">Macromedia Flash Player 7</div>' +
        '<div style="font-size:10px;color:#555;max-width:95%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' +
        fname.replace(/</g, "&lt;") +
        "</div>";
      if (el.parentNode) {
        el.parentNode.replaceChild(box, el);
      }
    }
  });
})();
