# Retro 2005 Google Search Browser (Wayback Machine)

A complete **2005 computer & web browsing experience** — **Windows Me (Millennium Edition)** classic desktop, Internet Explorer Classic (with 2005 Google Toolbar & switchable Mozilla Firefox 1.0 skin), pixel-authentic June 2005 Google Search, and a local Wayback Machine proxy that lets you click and surf real archived 2005 webpages as if it were 2005.

## Quick Start

```powershell
python run_2005_browser.py
```

Or double-click `launch_2005_browser.bat`. It starts a local server at **http://127.0.0.1:2005/** and opens automatically.

## Features

- **Authentic 2005 Computer Shell**: Windows XP Luna desktop, Taskbar with Start Menu, 2005 system clock, blinking network tray icon, optional subtle CRT scanlines, optional Windows XP click / 56k dial-up sounds, and Notepad "View Source".
- **Internet Explorer 6 + Switchable Firefox 1.0 (2005) Skin**: Full menu bar, Back/Forward/Stop/Refresh/Home, Address Bar, 2005 Google Toolbar (with live simulated PageRank bar, `Cached` snapshot picker, and Pop-up Blocker with yellow IE6 XP SP2 Information Bar), Favorites & History Explorer Bar, and multi-tab support.
- **Pixel-Authentic June 2005 Google Search**: Real June 2005 Google logo & pagination sprites, working `Google Search`, `I'm Feeling Lucky`, `Images`, `News`, `Froogle (Beta)`, `Advanced Search`, `site:` queries, and a 2005 Google Web Directory.
- **Temporally Accurate 2005 Search & Browsing**:
  - Combines a curated 2005 Web Directory, live Wayback Machine host discovery + 2005 capture verification, 2005-time-locked Wikipedia search (filtering out post-2005 topics & spoilers!), and a growing SQLite index of pages you browse.
  - **Strict 2005 Temporal Lock**: Blocks sites invented after 2005 with an authentic IE6 *"The page cannot be displayed"* error page (with a one-click override if you want to peek anyway).
  - **2005 Time Machine Date Picker**: Jump between any date in 2005 (e.g., May 19 Star Wars Episode III, Nov 22 Xbox 360 Launch, Dec 15 YouTube Launch) and inspect monthly 2005 captures via `Cached`.
  - **SQLite Disk Cache & Dead-Tracker Blocker**: Caches archived pages & assets locally in `data/cache.db` and blocks dead 2005 ad/analytics hosts so pages load fast.
