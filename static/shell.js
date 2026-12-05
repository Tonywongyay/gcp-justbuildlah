/* 2005 Windows Me Classic + Internet Explorer / Firefox 1.0 Browser Controller */
(function () {
  "use strict";

  var HISTORICAL_DATES = [
    ["20050115", "Jan 15, 2005", "Macworld: Mac mini & iPod shuffle"],
    ["20050214", "Feb 14, 2005", "YouTube domain registered"],
    ["20050425", "Apr 25, 2005", "First YouTube video uploaded"],
    ["20050519", "May 19, 2005", "Star Wars: Revenge of the Sith"],
    ["20050615", "Jun 15, 2005", "Summer 2005 Classic Web (Default)"],
    ["20050716", "Jul 16, 2005", "Harry Potter: Half-Blood Prince"],
    ["20050915", "Sep 15, 2005", "iPod nano & Autumn 2005"],
    ["20051122", "Nov 22, 2005", "Xbox 360 Launch Day"],
    ["20051215", "Dec 15, 2005", "YouTube Official Public Launch"]
  ];

  var DEFAULT_FAVORITES = {
    "2005 Essentials": [
      { title: "Google (2005)", url: "http://www.google.com/" },
      { title: "Yahoo!", url: "http://www.yahoo.com/" },
      { title: "Wikipedia (2005)", url: "http://en.wikipedia.org/wiki/Main_Page" },
      { title: "YouTube (2005 Beta)", url: "http://www.youtube.com/" },
      { title: "MySpace", url: "http://www.myspace.com/" },
      { title: "Apple (iPod Era)", url: "http://www.apple.com/" }
    ],
    "News & Tech": [
      { title: "BBC News", url: "http://news.bbc.co.uk/" },
      { title: "CNN.com", url: "http://www.cnn.com/" },
      { title: "Slashdot", url: "http://slashdot.org/" },
      { title: "Digg", url: "http://digg.com/" },
      { title: "Wired News", url: "http://www.wired.com/" },
      { title: "Engadget", url: "http://www.engadget.com/" },
      { title: "Mozilla Firefox 1.0", url: "http://www.mozilla.org/" }
    ],
    "Gaming & Flash": [
      { title: "IGN.com", url: "http://www.ign.com/" },
      { title: "GameFAQs", url: "http://www.gamefaqs.com/" },
      { title: "Nintendo.com", url: "http://www.nintendo.com/" },
      { title: "Xbox.com (Halo 2 / 360)", url: "http://www.xbox.com/" },
      { title: "World of Warcraft", url: "http://www.worldofwarcraft.com/" },
      { title: "RuneScape", url: "http://www.runescape.com/" },
      { title: "Neopets", url: "http://www.neopets.com/" },
      { title: "Newgrounds", url: "http://www.newgrounds.com/" },
      { title: "Homestar Runner", url: "http://www.homestarrunner.com/" }
    ],
    "Culture & Shopping": [
      { title: "IMDb", url: "http://www.imdb.com/" },
      { title: "StarWars.com (Ep III)", url: "http://www.starwars.com/" },
      { title: "Amazon.com", url: "http://www.amazon.com/" },
      { title: "eBay", url: "http://www.ebay.com/" },
      { title: "Newegg.com", url: "http://www.newegg.com/" },
      { title: "Netflix (DVDs by Mail)", url: "http://www.netflix.com/" },
      { title: "Flickr", url: "http://www.flickr.com/" },
      { title: "ESPN.com", url: "http://espn.go.com/" },
      { title: "NASA.gov", url: "http://www.nasa.gov/" }
    ]
  };

  var state = {
    ts: localStorage.getItem("retro05_ts") || "20050615",
    strict: localStorage.getItem("retro05_strict") !== "0",
    skin: localStorage.getItem("retro05_skin") || "ie6",
    speed: localStorage.getItem("retro05_speed") || "broadband",
    crt: localStorage.getItem("retro05_crt") === "1",
    sound: localStorage.getItem("retro05_sound") === "1",
    showGoogleToolbar: true,
    popupBlocker: true,
    popupsBlocked: 0,
    lastPopupUrl: "",
    sidebarMode: null,
    tabs: [],
    activeTabId: null,
    nextTabId: 1,
    historyLog: JSON.parse(localStorage.getItem("retro05_history") || "[]"),
    userFavorites: JSON.parse(localStorage.getItem("retro05_favs") || "[]"),
    progressTimer: null,
    audioCtx: null
  };

  function formatDateHuman(ts) {
    if (!ts || ts.length < 8) return "Jun 15, 2005";
    var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    var y = ts.slice(0, 4);
    var m = parseInt(ts.slice(4, 6), 10);
    var d = parseInt(ts.slice(6, 8), 10);
    return (months[m - 1] || "Jun") + " " + d + ", " + y;
  }

  function formatDateFull(ts) {
    if (!ts || ts.length < 8) return "Wednesday, June 15, 2005";
    var dt = new Date(parseInt(ts.slice(0, 4), 10), parseInt(ts.slice(4, 6), 10) - 1, parseInt(ts.slice(6, 8), 10));
    return dt.toLocaleDateString("en-US", { weekday: "long", year: "numeric", month: "long", day: "numeric" });
  }

  function playClickSound() {
    if (!state.sound) return;
    try {
      if (!state.audioCtx) state.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      var ctx = state.audioCtx;
      var osc = ctx.createOscillator();
      var gain = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(1150, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(360, ctx.currentTime + 0.032);
      gain.gain.setValueAtTime(0.08, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.035);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.04);
    } catch (e) {}
  }

  function playModemChirp() {
    if (!state.sound) return;
    try {
      if (!state.audioCtx) state.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      var ctx = state.audioCtx;
      var notes = [1200, 2100, 1650, 980, 2400];
      notes.forEach(function (freq, i) {
        var osc = ctx.createOscillator();
        var gain = ctx.createGain();
        osc.type = "square";
        osc.frequency.value = freq;
        gain.gain.value = 0.035;
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(ctx.currentTime + i * 0.09);
        osc.stop(ctx.currentTime + i * 0.09 + 0.075);
      });
    } catch (e) {}
  }

  function estimatePR(url) {
    var u = (url || "").toLowerCase();
    if (u.indexOf("google.com") !== -1 || u.indexOf("yahoo.com") !== -1 || u.indexOf("apple.com") !== -1 || u.indexOf("microsoft.com") !== -1 || u.indexOf("amazon.com") !== -1 || u.indexOf("ebay.com") !== -1) return 10;
    if (u.indexOf("wikipedia.org") !== -1 || u.indexOf("bbc.co.uk") !== -1 || u.indexOf("cnn.com") !== -1 || u.indexOf("slashdot.org") !== -1 || u.indexOf("ign.com") !== -1 || u.indexOf("myspace.com") !== -1 || u.indexOf("imdb.com") !== -1 || u.indexOf("nasa.gov") !== -1) return 9;
    if (u.indexOf("youtube.com") !== -1 || u.indexOf("newgrounds.com") !== -1 || u.indexOf("neopets.com") !== -1 || u.indexOf("mozilla.org") !== -1 || u.indexOf(".edu") !== -1 || u.indexOf(".gov") !== -1) return 8;
    if (u.indexOf(".org") !== -1) return 7;
    return 6;
  }

  function buildProxyUrl(inputUrl) {
    var raw = (inputUrl || "").trim();
    var st = state.strict ? "1" : "0";
    if (!raw || raw === "http://www.google.com/" || raw === "http://google.com/" || raw === "about:home") {
      return "/google?ts=" + encodeURIComponent(state.ts) + "&strict=" + st;
    }
    if (raw.startsWith("/google") || raw.startsWith("/browse")) {
      return raw;
    }
    // Detect search query vs URL
    var looksLikeUrl = /^(https?:\/\/)?[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(\/.*)?$/i.test(raw);
    if (!looksLikeUrl) {
      return "/google/search?q=" + encodeURIComponent(raw) + "&ts=" + encodeURIComponent(state.ts) + "&strict=" + st;
    }
    var clean = raw;
    if (!/^https?:\/\//i.test(clean)) clean = "http://" + clean;
    if (/^https?:\/\/(www\.)?google\.com\/?$/i.test(clean)) {
      return "/google?ts=" + encodeURIComponent(state.ts) + "&strict=" + st;
    }
    return "/browse?url=" + encodeURIComponent(clean) + "&ts=" + encodeURIComponent(state.ts) + "&strict=" + st;
  }

  function getActiveTab() {
    for (var i = 0; i < state.tabs.length; i++) {
      if (state.tabs[i].id === state.activeTabId) return state.tabs[i];
    }
    return state.tabs[0] || null;
  }

  function updateBrowserChrome() {
    var tab = getActiveTab();
    if (!tab) return;
    var suffix = state.skin === "firefox" ? " - Mozilla Firefox" : " - Microsoft Internet Explorer";
    var fullTitle = (tab.title || "Google") + suffix;
    document.title = fullTitle;
    document.getElementById("win-title").textContent = fullTitle;
    document.getElementById("task-browser-title").textContent = fullTitle;
    document.getElementById("address-input").value = tab.url || "http://www.google.com/";
    document.getElementById("btn-back").disabled = tab.historyIdx <= 0;
    document.getElementById("btn-fwd").disabled = tab.historyIdx >= tab.history.length - 1;

    // Update PageRank
    var pr = estimatePR(tab.url);
    document.getElementById("pr-fill").style.width = pr * 10 + "%";
    document.getElementById("pr-num").textContent = pr + "/10";

    // Update snapshot status label
    document.getElementById("sb-snap-label").textContent = "Snapshot: " + (tab.dateLabel || formatDateHuman(state.ts));

    // Update date pill & lock badge
    document.getElementById("gt-date-label").textContent = formatDateHuman(state.ts);
    var lb = document.getElementById("gt-lock-badge");
    lb.textContent = state.strict ? "2005 Lock" : "Free Era";
    lb.className = "lock-badge" + (state.strict ? "" : " unlocked");

    // Skin class
    document.body.className = state.skin === "firefox" ? "skin-firefox" : "skin-ie6";
    document.getElementById("skin-btn-label").textContent = state.skin === "firefox" ? "IE 6.0" : "Firefox 1.0";

    // Tab bar visibility
    var tabBar = document.getElementById("tab-bar");
    if (state.tabs.length > 1 || state.skin === "firefox") {
      tabBar.classList.remove("hidden");
    } else {
      tabBar.classList.add("hidden");
    }
    renderTabs();
  }

  function renderTabs() {
    var list = document.getElementById("tabs-list");
    list.innerHTML = "";
    state.tabs.forEach(function (t) {
      var el = document.createElement("div");
      el.className = "retro-tab" + (t.id === state.activeTabId ? " active" : "");
      el.onclick = function () { RetroShell.switchTab(t.id); };

      var sp = document.createElement("span");
      sp.className = "tab-title";
      sp.textContent = t.title || "Loading...";
      el.appendChild(sp);

      if (state.tabs.length > 1) {
        var btn = document.createElement("button");
        btn.className = "tab-x";
        btn.innerHTML = "&#10005;";
        btn.onclick = function (e) {
          e.stopPropagation();
          RetroShell.closeTab(t.id);
        };
        el.appendChild(btn);
      }
      list.appendChild(el);
    });
  }

  function startLoadingUI(displayUrl) {
    document.getElementById("ie-throbber").classList.add("loading");
    document.getElementById("tray-net").classList.add("active");
    document.getElementById("sb-icon").className = "sb-icon";
    document.getElementById("sb-text").textContent = "Opening page " + (displayUrl || "...") + "...";

    var track = document.getElementById("ie-progress-track");
    var bar = document.getElementById("ie-progress-bar");
    track.classList.remove("hidden");
    bar.style.width = "18%";
    clearInterval(state.progressTimer);
    var pct = 18;
    state.progressTimer = setInterval(function () {
      pct = Math.min(88, pct + (88 - pct) * 0.18);
      bar.style.width = pct + "%";
    }, 240);

    if (state.speed === "dialup") {
      var db = document.getElementById("dialup-banner");
      db.classList.remove("hidden");
      document.getElementById("dialup-msg").textContent = "Downloading " + (displayUrl || "page") + " at 50.6 Kbps...";
      document.getElementById("dialup-progress").style.width = "40%";
    }
  }

  function finishLoadingUI(hadJsError) {
    clearInterval(state.progressTimer);
    document.getElementById("ie-throbber").classList.remove("loading");
    document.getElementById("tray-net").classList.remove("active");
    var bar = document.getElementById("ie-progress-bar");
    bar.style.width = "100%";
    setTimeout(function () {
      document.getElementById("ie-progress-track").classList.add("hidden");
      bar.style.width = "0%";
      document.getElementById("dialup-banner").classList.add("hidden");
    }, 260);
    if (hadJsError) {
      document.getElementById("sb-icon").className = "sb-icon err";
      document.getElementById("sb-text").textContent = "Done, but with errors on page.";
    } else {
      document.getElementById("sb-icon").className = "sb-icon";
      document.getElementById("sb-text").textContent = "Done";
    }
  }

  function recordHistory(url, title) {
    if (!url) return;
    var entry = { url: url, title: title || url, time: new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }), date: formatDateHuman(state.ts) };
    state.historyLog = [entry].concat(state.historyLog.filter(function (h) { return h.url !== url; })).slice(0, 60);
    try { localStorage.setItem("retro05_history", JSON.stringify(state.historyLog)); } catch (e) {}
    if (state.sidebarMode === "history") renderSidebar();
  }

  function loadIntoTab(tab, proxySrc, displayHint, pushHist) {
    playClickSound();
    tab.hadJsError = false;
    tab.loading = true;
    if (tab.id === state.activeTabId) {
      startLoadingUI(displayHint || proxySrc);
    }
    var doLoad = function () {
      tab.iframe.src = proxySrc;
    };
    if (state.speed === "dialup" && !proxySrc.startsWith("/google?")) {
      setTimeout(doLoad, 850);
    } else {
      doLoad();
    }
    if (pushHist) {
      tab.history = tab.history.slice(0, tab.historyIdx + 1);
      tab.history.push({ proxySrc: proxySrc, url: displayHint || proxySrc });
      tab.historyIdx = tab.history.length - 1;
      updateBrowserChrome();
    }
  }

  function renderSidebar() {
    var content = document.getElementById("sidebar-content");
    var actions = document.getElementById("sidebar-actions");
    var title = document.getElementById("sidebar-title");
    content.innerHTML = "";
    actions.innerHTML = "";

    if (state.sidebarMode === "favorites") {
      title.textContent = "Favorites";
      var addBtn = document.createElement("button");
      addBtn.className = "me-btn";
      addBtn.textContent = "+ Add Current Page";
      addBtn.onclick = function () { RetroShell.addCurrentFavorite(); };
      actions.appendChild(addBtn);

      if (state.userFavorites.length > 0) {
        renderFavFolder(content, "My Saved 2005 Bookmarks", state.userFavorites, true);
      }
      Object.keys(DEFAULT_FAVORITES).forEach(function (folder) {
        renderFavFolder(content, folder, DEFAULT_FAVORITES[folder], false);
      });
    } else if (state.sidebarMode === "history") {
      title.textContent = "History (" + formatDateHuman(state.ts) + ")";
      var clrBtn = document.createElement("button");
      clrBtn.className = "me-btn";
      clrBtn.textContent = "Clear History";
      clrBtn.onclick = function () {
        state.historyLog = [];
        localStorage.removeItem("retro05_history");
        renderSidebar();
      };
      actions.appendChild(clrBtn);

      if (!state.historyLog.length) {
        content.innerHTML = '<div style="color:#666;padding:8px;">No pages visited yet today.</div>';
        return;
      }
      state.historyLog.forEach(function (item) {
        var a = document.createElement("div");
        a.className = "fav-item";
        a.title = item.url;
        a.textContent = item.time + " - " + item.title;
        a.onclick = function () { RetroShell.navigate(item.url); };
        content.appendChild(a);
      });
    }
  }

  function renderFavFolder(container, folderName, items, removable) {
    var wrap = document.createElement("div");
    wrap.className = "fav-folder";
    var hdr = document.createElement("div");
    hdr.className = "fav-folder-hdr";
    hdr.textContent = "\uD83D\uDCC1 " + folderName;
    wrap.appendChild(hdr);

    items.forEach(function (item, idx) {
      var row = document.createElement("div");
      row.className = "fav-item";
      row.title = item.url;
      var lbl = document.createElement("span");
      lbl.textContent = "\u25B8 " + item.title;
      lbl.style.overflow = "hidden";
      lbl.style.textOverflow = "ellipsis";
      row.appendChild(lbl);
      row.onclick = function () { RetroShell.navigate(item.url); };

      if (removable) {
        var del = document.createElement("span");
        del.textContent = "\u2715";
        del.style.marginLeft = "6px";
        del.onclick = function (e) {
          e.stopPropagation();
          state.userFavorites.splice(idx, 1);
          localStorage.setItem("retro05_favs", JSON.stringify(state.userFavorites));
          renderSidebar();
        };
        row.appendChild(del);
      }
      wrap.appendChild(row);
    });
    container.appendChild(wrap);
  }

  // Listen for postMessage events from our proxied 2005 pages (bridge.js)
  window.addEventListener("message", function (ev) {
    var data = ev.data;
    if (!data || !data.__retro2005) return;

    // Identify which tab sent this message
    var senderTab = null;
    for (var i = 0; i < state.tabs.length; i++) {
      if (state.tabs[i].iframe.contentWindow === ev.source) {
        senderTab = state.tabs[i];
        break;
      }
    }
    if (!senderTab) senderTab = getActiveTab();
    if (!senderTab) return;

    if (data.type === "hover") {
      if (senderTab.id === state.activeTabId) {
        document.getElementById("sb-text").textContent = data.url || (senderTab.hadJsError ? "Done, but with errors on page." : "Done");
      }
    } else if (data.type === "nav_start") {
      senderTab.loading = true;
      if (senderTab.id === state.activeTabId) {
        startLoadingUI(data.url);
      }
    } else if (data.type === "page_loaded") {
      senderTab.loading = false;
      senderTab.url = data.url || senderTab.url;
      senderTab.title = data.title || senderTab.url;
      senderTab.resolvedTs = data.ts || state.ts;
      senderTab.dateLabel = data.dateLabel || formatDateHuman(state.ts);
      // Push to tab history if navigated via internal link click
      var curProxy = "";
      try { curProxy = senderTab.iframe.contentWindow.location.pathname + senderTab.iframe.contentWindow.location.search; } catch (e) {}
      var topEntry = senderTab.history[senderTab.historyIdx];
      if (curProxy && (!topEntry || topEntry.proxySrc !== curProxy)) {
        senderTab.history = senderTab.history.slice(0, senderTab.historyIdx + 1);
        senderTab.history.push({ proxySrc: curProxy, url: senderTab.url });
        senderTab.historyIdx = senderTab.history.length - 1;
      }
      recordHistory(senderTab.url, senderTab.title);
      if (senderTab.id === state.activeTabId) {
        finishLoadingUI(senderTab.hadJsError);
        updateBrowserChrome();
      } else {
        renderTabs();
      }
    } else if (data.type === "title_update") {
      if (data.title) {
        senderTab.title = data.title;
        if (senderTab.id === state.activeTabId) updateBrowserChrome();
        else renderTabs();
      }
    } else if (data.type === "js_error") {
      senderTab.hadJsError = true;
      if (senderTab.id === state.activeTabId && !senderTab.loading) {
        document.getElementById("sb-icon").className = "sb-icon err";
        document.getElementById("sb-text").textContent = "Done, but with errors on page.";
      }
    } else if (data.type === "open_tab") {
      RetroShell.createTab(data.url || data.proxyHref, data.proxyHref);
    } else if (data.type === "popup_request") {
      if (state.popupBlocker) {
        state.popupsBlocked += 1;
        state.lastPopupUrl = data.url;
        document.getElementById("popup-count").textContent = state.popupsBlocked + " blocked";
        document.getElementById("ie-infobar-text").textContent =
          "Pop-up blocked (" + data.url.slice(0, 55) + "). To open this pop-up click here...";
        document.getElementById("ie-infobar").classList.remove("hidden");
      } else {
        RetroShell.createTab(data.url);
      }
    }
  });

  // Classic Windows Me Menu Bar Definitions
  function getMenuItems(menuName) {
    if (menuName === "file") {
      return [
        { label: "New Tab", key: "Ctrl+T", fn: function () { RetroShell.createTab("http://www.google.com/"); } },
        { label: "Open 2005 Google...", fn: function () { RetroShell.goHome(); } },
        { label: "Open 2005 Web Directory", fn: function () { RetroShell.openDirectory(); } },
        { sep: true },
        { label: "Print Page...", key: "Ctrl+P", fn: function () {
          var t = getActiveTab();
          try { t.iframe.contentWindow.print(); } catch (e) {}
        } },
        { sep: true },
        { label: "Minimize to Windows Me Desktop", fn: function () { RetroShell.minimizeBrowser(); } }
      ];
    }
    if (menuName === "edit") {
      return [
        { label: "Focus Address Bar", key: "Alt+D", fn: function () {
          var el = document.getElementById("address-input");
          el.focus(); el.select();
        } },
        { label: "Focus Google Toolbar", key: "Ctrl+K", fn: function () {
          var el = document.getElementById("gt-input");
          el.focus(); el.select();
        } },
        { sep: true },
        { label: "Copy Current 2005 URL", fn: function () {
          var t = getActiveTab();
          if (t && navigator.clipboard) navigator.clipboard.writeText(t.url);
        } }
      ];
    }
    if (menuName === "view") {
      return [
        { label: "Google Toolbar", chk: state.showGoogleToolbar, fn: function () {
          state.showGoogleToolbar = !state.showGoogleToolbar;
          document.getElementById("google-toolbar").classList.toggle("hidden", !state.showGoogleToolbar);
        } },
        { label: "Favorites Explorer Bar", chk: state.sidebarMode === "favorites", fn: function () { RetroShell.toggleSidebar("favorites"); } },
        { label: "History Explorer Bar", chk: state.sidebarMode === "history", fn: function () { RetroShell.toggleSidebar("history"); } },
        { sep: true },
        { label: "Internet Explorer Classic Skin", chk: state.skin === "ie6", fn: function () { RetroShell.setSkin("ie6"); } },
        { label: "Mozilla Firefox 1.0 (2005) Skin", chk: state.skin === "firefox", fn: function () { RetroShell.setSkin("firefox"); } },
        { sep: true },
        { label: "CRT Monitor Scanlines", chk: state.crt, fn: function () { RetroShell.toggleCRT(); } },
        { sep: true },
        { label: "Refresh", key: "F5", fn: function () { RetroShell.refresh(); } },
        { label: "Source (Open in Notepad)", fn: function () { RetroShell.viewSource(); } }
      ];
    }
    if (menuName === "favorites") {
      var list = [
        { label: "Add to Favorites...", fn: function () { RetroShell.addCurrentFavorite(); } },
        { label: "Open Favorites Sidebar", fn: function () { RetroShell.toggleSidebar("favorites"); } },
        { sep: true },
        { hdr: "Iconic 2005 Sites" }
      ];
      DEFAULT_FAVORITES["2005 Essentials"].concat(DEFAULT_FAVORITES["Gaming & Flash"].slice(0, 4)).forEach(function (f) {
        list.push({ label: f.title, fn: function () { RetroShell.navigate(f.url); } });
      });
      return list;
    }
    if (menuName === "tools") {
      return [
        { label: "2005 Time Machine & Date Picker...", fn: function () { RetroShell.openTimeMachine(); } },
        { label: "View 2005 Snapshots of This Page...", fn: function () { RetroShell.openCachedPicker(); } },
        { sep: true },
        { label: "Strict 2005 Temporal Lock", chk: state.strict, fn: function () {
          state.strict = !state.strict;
          localStorage.setItem("retro05_strict", state.strict ? "1" : "0");
          updateBrowserChrome();
        } },
        { label: "56k Dial-Up Speed Mode", chk: state.speed === "dialup", fn: function () {
          state.speed = state.speed === "dialup" ? "broadband" : "dialup";
          localStorage.setItem("retro05_speed", state.speed);
          if (state.speed === "dialup") playModemChirp();
        } },
        { label: "Pop-up Blocker", chk: state.popupBlocker, fn: function () { RetroShell.togglePopupBlocker(); } },
        { sep: true },
        { label: "Clear Wayback Disk Cache...", fn: function () { RetroShell.clearCache(); } }
      ];
    }
    if (menuName === "help") {
      return [
        { label: "2005 Web Directory (Browse Sites)", fn: function () { RetroShell.openDirectory(); } },
        { label: "About Windows Me (2005)...", fn: function () { RetroShell.openSystemDialog(); } }
      ];
    }
    return [];
  }

  function setupMenuBar() {
    var triggers = document.querySelectorAll(".menu-trigger");
    var dd = document.getElementById("menu-dropdown");

    function openMenu(trigger) {
      triggers.forEach(function (t) { t.classList.remove("open"); });
      trigger.classList.add("open");
      var items = getMenuItems(trigger.getAttribute("data-menu"));
      dd.innerHTML = "";
      items.forEach(function (it) {
        if (it.sep) {
          var sep = document.createElement("div");
          sep.className = "dd-sep";
          dd.appendChild(sep);
          return;
        }
        if (it.hdr) {
          var h = document.createElement("div");
          h.className = "dd-hdr";
          h.textContent = it.hdr;
          dd.appendChild(h);
          return;
        }
        var row = document.createElement("div");
        row.className = "dd-item";
        if (it.chk) {
          var c = document.createElement("span");
          c.className = "dd-chk";
          c.textContent = "\u2713";
          row.appendChild(c);
        }
        var l = document.createElement("span");
        l.textContent = it.label;
        row.appendChild(l);
        if (it.key) {
          var k = document.createElement("span");
          k.className = "dd-key";
          k.textContent = it.key;
          row.appendChild(k);
        }
        row.onclick = function () {
          closeMenus();
          if (it.fn) it.fn();
        };
        dd.appendChild(row);
      });
      var r = trigger.getBoundingClientRect();
      dd.style.left = r.left + "px";
      dd.style.top = r.bottom + "px";
      dd.classList.remove("hidden");
    }

    function closeMenus() {
      dd.classList.add("hidden");
      triggers.forEach(function (t) { t.classList.remove("open"); });
    }

    triggers.forEach(function (tr) {
      tr.addEventListener("click", function (e) {
        e.stopPropagation();
        if (tr.classList.contains("open")) closeMenus();
        else openMenu(tr);
      });
      tr.addEventListener("mouseenter", function () {
        if (!dd.classList.contains("hidden")) openMenu(tr);
      });
    });

    document.addEventListener("click", function () {
      closeMenus();
      RetroShell.closeStartMenu();
    });
  }

  function updateClock() {
    var now = new Date();
    var clock = document.getElementById("tray-clock");
    clock.textContent = now.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
    clock.title = formatDateFull(state.ts);
  }

  // Public API
  window.RetroShell = {
    createTab: function (initialUrl, directProxyHref) {
      var id = state.nextTabId++;
      var iframe = document.createElement("iframe");
      iframe.className = "tab-iframe";
      iframe.setAttribute("sandbox", "allow-forms allow-scripts allow-same-origin allow-popups");
      document.getElementById("tab-frames").appendChild(iframe);

      var tab = {
        id: id,
        iframe: iframe,
        url: initialUrl || "http://www.google.com/",
        title: "Google",
        resolvedTs: state.ts,
        dateLabel: formatDateHuman(state.ts),
        history: [],
        historyIdx: -1,
        loading: false,
        hadJsError: false
      };

      iframe.addEventListener("load", function () {
        // Fallback finish in case page had no bridge script (e.g., plain text/image)
        if (tab.loading) {
          tab.loading = false;
          if (tab.id === state.activeTabId) finishLoadingUI(tab.hadJsError);
        }
      });

      state.tabs.push(tab);
      this.switchTab(id);
      var src = directProxyHref || buildProxyUrl(initialUrl || "http://www.google.com/");
      loadIntoTab(tab, src, tab.url, true);
    },

    switchTab: function (tabId) {
      state.activeTabId = tabId;
      state.tabs.forEach(function (t) {
        t.iframe.classList.toggle("hidden-tab", t.id !== tabId);
      });
      updateBrowserChrome();
    },

    closeTab: function (tabId) {
      if (state.tabs.length <= 1) return;
      var idx = -1;
      for (var i = 0; i < state.tabs.length; i++) {
        if (state.tabs[i].id === tabId) { idx = i; break; }
      }
      if (idx === -1) return;
      var removed = state.tabs.splice(idx, 1)[0];
      if (removed.iframe && removed.iframe.parentNode) {
        removed.iframe.parentNode.removeChild(removed.iframe);
      }
      if (state.activeTabId === tabId) {
        var next = state.tabs[Math.max(0, idx - 1)];
        this.switchTab(next.id);
      } else {
        updateBrowserChrome();
      }
    },

    navigate: function (urlOrQuery) {
      var tab = getActiveTab();
      if (!tab) return;
      var src = buildProxyUrl(urlOrQuery);
      loadIntoTab(tab, src, urlOrQuery, true);
    },

    submitAddress: function (e) {
      e.preventDefault();
      var val = document.getElementById("address-input").value.trim();
      if (val) this.navigate(val);
    },

    submitToolbarSearch: function (e) {
      e.preventDefault();
      var q = document.getElementById("gt-input").value.trim();
      var st = state.strict ? "1" : "0";
      if (!q) { this.goHome(); return; }
      var src = "/google/search?q=" + encodeURIComponent(q) + "&ts=" + encodeURIComponent(state.ts) + "&strict=" + st;
      loadIntoTab(getActiveTab(), src, "http://www.google.com/search?q=" + encodeURIComponent(q), true);
    },

    goHome: function () {
      var st = state.strict ? "1" : "0";
      loadIntoTab(getActiveTab(), "/google?ts=" + encodeURIComponent(state.ts) + "&strict=" + st, "http://www.google.com/", true);
    },

    openDirectory: function () {
      var st = state.strict ? "1" : "0";
      loadIntoTab(getActiveTab(), "/google/directory?ts=" + encodeURIComponent(state.ts) + "&strict=" + st, "http://directory.google.com/", true);
    },

    openCachedPicker: function () {
      var tab = getActiveTab();
      if (!tab || !tab.url) return;
      var st = state.strict ? "1" : "0";
      var src = "/google/cached?url=" + encodeURIComponent(tab.url) + "&ts=" + encodeURIComponent(state.ts) + "&strict=" + st;
      loadIntoTab(tab, src, "Google Cache: " + tab.url, true);
    },

    goBack: function () {
      var tab = getActiveTab();
      if (!tab || tab.historyIdx <= 0) return;
      tab.historyIdx -= 1;
      var item = tab.history[tab.historyIdx];
      loadIntoTab(tab, item.proxySrc, item.url, false);
      updateBrowserChrome();
    },

    goForward: function () {
      var tab = getActiveTab();
      if (!tab || tab.historyIdx >= tab.history.length - 1) return;
      tab.historyIdx += 1;
      var item = tab.history[tab.historyIdx];
      loadIntoTab(tab, item.proxySrc, item.url, false);
      updateBrowserChrome();
    },

    refresh: function () {
      var tab = getActiveTab();
      if (!tab) return;
      var cur = tab.history[tab.historyIdx];
      if (cur) loadIntoTab(tab, cur.proxySrc, cur.url, false);
      else this.goHome();
    },

    stopLoading: function () {
      var tab = getActiveTab();
      if (!tab) return;
      try { tab.iframe.contentWindow.stop(); } catch (e) {}
      tab.loading = false;
      finishLoadingUI(false);
    },

    toggleSidebar: function (mode) {
      var sb = document.getElementById("explorer-sidebar");
      if (state.sidebarMode === mode) {
        state.sidebarMode = null;
        sb.classList.add("hidden");
      } else {
        state.sidebarMode = mode;
        sb.classList.remove("hidden");
        renderSidebar();
      }
      document.getElementById("btn-favorites").classList.toggle("active", state.sidebarMode === "favorites");
      document.getElementById("btn-history").classList.toggle("active", state.sidebarMode === "history");
    },

    closeSidebar: function () {
      state.sidebarMode = null;
      document.getElementById("explorer-sidebar").classList.add("hidden");
      document.getElementById("btn-favorites").classList.remove("active");
      document.getElementById("btn-history").classList.remove("active");
    },

    addCurrentFavorite: function () {
      var tab = getActiveTab();
      if (!tab || !tab.url) return;
      if (!state.userFavorites.some(function (f) { return f.url === tab.url; })) {
        state.userFavorites.unshift({ title: tab.title || tab.url, url: tab.url });
        localStorage.setItem("retro05_favs", JSON.stringify(state.userFavorites));
      }
      if (state.sidebarMode !== "favorites") this.toggleSidebar("favorites");
      else renderSidebar();
    },

    toggleSkin: function () {
      this.setSkin(state.skin === "ie6" ? "firefox" : "ie6");
    },

    setSkin: function (skinName) {
      state.skin = skinName;
      localStorage.setItem("retro05_skin", skinName);
      updateBrowserChrome();
    },

    toggleCRT: function () {
      state.crt = !state.crt;
      localStorage.setItem("retro05_crt", state.crt ? "1" : "0");
      document.getElementById("crt-overlay").classList.toggle("hidden", !state.crt);
    },

    toggleSound: function () {
      state.sound = !state.sound;
      localStorage.setItem("retro05_sound", state.sound ? "1" : "0");
      document.getElementById("tray-sound").innerHTML = state.sound ? "&#128266;" : "&#128264;";
      if (state.sound) playClickSound();
    },

    togglePopupBlocker: function () {
      state.popupBlocker = !state.popupBlocker;
      document.getElementById("popup-count").textContent = state.popupBlocker
        ? state.popupsBlocked + " blocked"
        : "Blocker OFF";
    },

    allowLastPopup: function () {
      if (state.lastPopupUrl) this.createTab(state.lastPopupUrl);
      this.hideInfoBar();
    },

    hideInfoBar: function () {
      document.getElementById("ie-infobar").classList.add("hidden");
    },

    // Desktop & Window Controls
    minimizeBrowser: function () {
      document.getElementById("browser-window").classList.add("hidden");
      document.getElementById("task-browser-btn").classList.remove("active");
    },

    restoreBrowser: function () {
      document.getElementById("browser-window").classList.remove("hidden");
      document.getElementById("task-browser-btn").classList.add("active");
    },

    toggleTaskWindow: function () {
      var win = document.getElementById("browser-window");
      if (win.classList.contains("hidden")) this.restoreBrowser();
      else this.minimizeBrowser();
    },

    toggleMaximize: function () {
      document.getElementById("browser-window").classList.toggle("maximized");
    },

    selectDesktopIcon: function (el) {
      document.querySelectorAll(".desktop-icon").forEach(function (d) { d.classList.remove("selected"); });
      el.classList.add("selected");
    },

    toggleStartMenu: function (e) {
      if (e) e.stopPropagation();
      var sm = document.getElementById("me-startmenu");
      sm.classList.toggle("hidden");
      document.getElementById("me-start-btn").classList.toggle("pressed", !sm.classList.contains("hidden"));
    },

    closeStartMenu: function () {
      document.getElementById("me-startmenu").classList.add("hidden");
      document.getElementById("me-start-btn").classList.remove("pressed");
    },

    // Dialogs
    closeDialogs: function () {
      document.querySelectorAll(".me-dialog").forEach(function (d) { d.classList.add("hidden"); });
    },

    openTimeMachine: function () {
      this.closeDialogs();
      var iso = state.ts.slice(0, 4) + "-" + state.ts.slice(4, 6) + "-" + state.ts.slice(6, 8);
      document.getElementById("tm-date-input").value = iso;
      document.getElementById("tm-strict-chk").checked = state.strict;
      document.getElementById("tm-crt-chk").checked = state.crt;
      document.getElementById("tm-sound-chk").checked = state.sound;
      document.querySelectorAll('input[name="conn-speed"]').forEach(function (r) {
        r.checked = r.value === state.speed;
      });

      var plist = document.getElementById("tm-preset-list");
      plist.innerHTML = "";
      HISTORICAL_DATES.forEach(function (item) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "preset-btn" + (state.ts === item[0] ? " selected" : "");
        b.innerHTML = "<b>" + item[1] + "</b><br>" + item[2];
        b.onclick = function () {
          document.getElementById("tm-date-input").value =
            item[0].slice(0, 4) + "-" + item[0].slice(4, 6) + "-" + item[0].slice(6, 8);
          plist.querySelectorAll(".preset-btn").forEach(function (x) { x.classList.remove("selected"); });
          b.classList.add("selected");
        };
        plist.appendChild(b);
      });
      document.getElementById("modal-timemachine").classList.remove("hidden");
    },

    applyTimeMachine: function () {
      var dval = document.getElementById("tm-date-input").value.replace(/-/g, "");
      if (dval && dval.length === 8 && dval.startsWith("2005")) {
        state.ts = dval;
        localStorage.setItem("retro05_ts", state.ts);
      }
      state.strict = document.getElementById("tm-strict-chk").checked;
      localStorage.setItem("retro05_strict", state.strict ? "1" : "0");

      state.crt = document.getElementById("tm-crt-chk").checked;
      localStorage.setItem("retro05_crt", state.crt ? "1" : "0");
      document.getElementById("crt-overlay").classList.toggle("hidden", !state.crt);

      state.sound = document.getElementById("tm-sound-chk").checked;
      localStorage.setItem("retro05_sound", state.sound ? "1" : "0");
      document.getElementById("tray-sound").innerHTML = state.sound ? "&#128266;" : "&#128264;";

      var sp = document.querySelector('input[name="conn-speed"]:checked');
      if (sp) {
        var prev = state.speed;
        state.speed = sp.value;
        localStorage.setItem("retro05_speed", state.speed);
        if (state.speed === "dialup" && prev !== "dialup") playModemChirp();
      }

      this.closeDialogs();
      updateBrowserChrome();
      updateClock();
      // Reload current page at the newly selected 2005 date!
      var tab = getActiveTab();
      if (tab && tab.url) this.navigate(tab.url);
    },

    viewSource: function () {
      var tab = getActiveTab();
      if (!tab) return;
      this.closeDialogs();
      document.getElementById("notepad-title").textContent = (tab.url || "page").slice(0, 48) + " - Notepad";
      var ta = document.getElementById("notepad-content");
      ta.value = "Fetching original 2005 HTML source...";
      document.getElementById("modal-notepad").classList.remove("hidden");
      fetch("/api/source?url=" + encodeURIComponent(tab.url || "") + "&ts=" + encodeURIComponent(tab.resolvedTs || state.ts))
        .then(function (r) { return r.text(); })
        .then(function (txt) { ta.value = txt; })
        .catch(function (err) { ta.value = "Unable to retrieve source: " + err; });
    },

    openSystemDialog: function () {
      this.closeDialogs();
      document.getElementById("modal-system").classList.remove("hidden");
      var statsEl = document.getElementById("sys-cache-stats");
      statsEl.textContent = "Checking local archive cache...";
      fetch("/api/status")
        .then(function (r) { return r.json(); })
        .then(function (d) {
          statsEl.textContent =
            d.cached_items + " cached 2005 files (" + d.cache_mb + " MB), " + d.indexed_pages + " indexed pages";
        })
        .catch(function () { statsEl.textContent = "Cache online"; });
    },

    clearCache: function () {
      fetch("/api/clear-cache", { method: "POST" })
        .then(function () {
          document.getElementById("sb-text").textContent = "Wayback archive cache cleared.";
          var el = document.getElementById("sys-cache-stats");
          if (el) el.textContent = "0 cached 2005 files (0 MB)";
        });
    }
  };

  // Keyboard Shortcuts (Alt+D address bar, Ctrl+T new tab, Esc stop/close dialogs)
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") {
      RetroShell.closeDialogs();
      RetroShell.closeStartMenu();
      RetroShell.stopLoading();
    } else if (e.altKey && (e.key === "d" || e.key === "D")) {
      e.preventDefault();
      var el = document.getElementById("address-input");
      el.focus(); el.select();
    } else if ((e.ctrlKey || e.metaKey) && (e.key === "k" || e.key === "K")) {
      e.preventDefault();
      var gt = document.getElementById("gt-input");
      gt.focus(); gt.select();
    }
  });

  // Initialize on boot!
  window.addEventListener("DOMContentLoaded", function () {
    setupMenuBar();
    document.getElementById("crt-overlay").classList.toggle("hidden", !state.crt);
    document.getElementById("tray-sound").innerHTML = state.sound ? "&#128266;" : "&#128264;";
    updateClock();
    setInterval(updateClock, 15000);
    RetroShell.createTab("http://www.google.com/");
  });
})();
