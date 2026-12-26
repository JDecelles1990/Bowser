"""Capture 7 live Dark Neon Glass screenshots of Bowser using isolated temp data and localhost demo pages."""

from __future__ import annotations

import http.server
import math
import sys
import tempfile
import threading
from io import BytesIO
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if not sys.path or sys.path[0] != str(REPO_ROOT):
    sys.path.insert(0, str(REPO_ROOT))

from PIL import Image, ImageDraw, ImageStat  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QPoint, QRect, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QFrame  # noqa: E402

from src.core.shortcuts import ShortcutRegistry  # noqa: E402
from src.database.connection import DatabaseManager  # noqa: E402
from src.database.migrations import apply_migrations  # noqa: E402
from src.database.paths import db_file_path, profiles_root_path  # noqa: E402
from src.database.seed import seed_defaults_if_empty  # noqa: E402
from src.main import _configure_qtwebengine_env, build_viewport_factory  # noqa: E402
from src.repositories.browser_repository import BrowserRepository  # noqa: E402
from src.repositories.downloads_repo import DownloadsRepository  # noqa: E402
from src.repositories.permissions_repo import PermissionsRepository  # noqa: E402
from src.repositories.settings_repo import SettingsRepository  # noqa: E402
from src.repositories.shield_repo import ShieldRepository  # noqa: E402
from src.repositories.web_memory_repo import WebMemoryRepository  # noqa: E402
from src.services.browser_service import BrowserService  # noqa: E402
from src.services.downloads_service import DownloadsService  # noqa: E402
from src.services.permissions_service import PermissionsService  # noqa: E402
from src.services.profile_manager import ProfileManager  # noqa: E402
from src.services.settings_service import SettingsService  # noqa: E402
from src.services.shield_service import ShieldService  # noqa: E402
from src.services.thumbnail_service import ThumbnailService  # noqa: E402
from src.services.web_memory_service import WebMemoryService  # noqa: E402
from src.ui.bubble_window import BUBBLE_SIZE  # noqa: E402
from src.ui.frameless_win32 import bring_window_to_front  # noqa: E402
from src.ui.main_window import MainWindow  # noqa: E402
from src.ui.window_manager import WindowManager  # noqa: E402

OUT_DIR = REPO_ROOT / "docs" / "screenshots"
TARGET_WIDTH = 1280
TARGET_HEIGHT = 720
FAILSAFE_TIMEOUT_MS = 35_000


# ---------------------------------------------------------------------------
# Procedural Crisp PNG Favicons & Preview Thumbnails (Pillow)
# ---------------------------------------------------------------------------


def _hex_rgb(color: str) -> tuple[int, int, int]:
    cleaned = color.lstrip("#")
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def _make_favicon_png(bg_hex: str, accent_hex: str, glyph: str) -> bytes:
    size = 64  # draw 2x then downsample for smooth edges
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bg = (*_hex_rgb(bg_hex), 255)
    accent = (*_hex_rgb(accent_hex), 255)
    draw.rounded_rectangle((4, 4, size - 4, size - 4), radius=16, fill=bg, outline=accent, width=4)
    # Crisp geometric emblem inside (font-independent so it looks sharp on every Windows box)
    cx, cy = size // 2, size // 2
    if glyph == "docs":
        for y in (20, 30, 40):
            draw.rounded_rectangle((17, y, 47, y + 4), radius=2, fill=accent)
    elif glyph == "pulse":
        pts = [(14, 34), (24, 34), (29, 18), (36, 46), (41, 30), (50, 30)]
        draw.line(pts, fill=accent, width=4, joint="curve")
    elif glyph == "lab":
        draw.polygon([(32, 14), (48, 46), (16, 46)], outline=accent, width=4)
        draw.ellipse((28, 34, 36, 42), fill=accent)
    elif glyph == "news":
        draw.rectangle((16, 18, 48, 46), outline=accent, width=3)
        draw.rectangle((21, 23, 33, 35), fill=accent)
        draw.line((37, 25, 44, 25), fill=accent, width=3)
        draw.line((37, 32, 44, 32), fill=accent, width=3)
        draw.line((21, 40, 43, 40), fill=accent, width=3)
    elif glyph == "mobile":
        draw.rounded_rectangle((20, 12, 44, 52), radius=6, outline=accent, width=4)
        draw.ellipse((30, 44, 34, 48), fill=accent)
    elif glyph == "shield":
        draw.polygon([(32, 13), (48, 20), (45, 39), (32, 51), (19, 39), (16, 20)], outline=accent, width=4)
        draw.ellipse((28, 27, 36, 35), fill=accent)
    elif glyph == "grid":
        for x in (18, 35):
            for y in (18, 35):
                draw.rounded_rectangle((x, y, x + 11, y + 11), radius=3, fill=accent)
    elif glyph == "spark":
        draw.polygon([(32, 12), (37, 27), (52, 32), (37, 37), (32, 52), (27, 37), (12, 32), (27, 27)], fill=accent)
    elif glyph == "cal":
        draw.rounded_rectangle((15, 18, 49, 48), radius=6, outline=accent, width=4)
        draw.rectangle((15, 18, 49, 27), fill=accent)
        draw.rectangle((22, 34, 28, 40), fill=accent)
        draw.rectangle((36, 34, 42, 40), fill=accent)
    else:
        draw.ellipse((cx - 12, cy - 12, cx + 12, cy + 12), outline=accent, width=4)
        draw.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=accent)

    out = img.resize((32, 32), Image.Resampling.LANCZOS)
    buf = BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


def _make_preview_card_png(title: str, accent_hex: str, variant: str) -> bytes:
    """Create a sleek 640x360 dark neon mockup PNG for tab thumbnails in Overview/Preview cards."""
    w, h = 640, 360
    img = Image.new("RGB", (w, h), (11, 14, 23))
    draw = ImageDraw.Draw(img)
    accent = _hex_rgb(accent_hex)
    dim = (accent[0] // 4, accent[1] // 4, accent[2] // 4)
    card_bg = (18, 24, 39)
    border = (40, 52, 78)

    # Top glowing bar + fake chrome strip
    draw.rectangle((0, 0, w, 4), fill=accent)
    draw.rectangle((20, 20, w - 20, 66), fill=card_bg, outline=border, width=2)
    draw.rounded_rectangle((36, 34, 210, 52), radius=6, fill=dim, outline=accent, width=2)
    for i in range(3):
        x0 = w - 120 + i * 32
        draw.ellipse((x0, 36, x0 + 14, 50), fill=accent if i == 0 else border)

    if variant == "status":
        # 4 KPI tiles + bar chart
        for idx in range(4):
            x0 = 20 + idx * 154
            draw.rounded_rectangle((x0, 86, x0 + 138, 178), radius=10, fill=card_bg, outline=border, width=2)
            draw.rectangle((x0 + 16, 106, x0 + 82, 116), fill=(110, 126, 158))
            draw.rectangle((x0 + 16, 132, x0 + 108, 156), fill=accent if idx in (0, 2) else (226, 232, 240))
        draw.rounded_rectangle((20, 198, w - 20, 340), radius=12, fill=card_bg, outline=border, width=2)
        heights = [52, 78, 64, 96, 82, 108, 72, 88, 104, 68, 92, 112]
        for i, bh in enumerate(heights):
            bx = 44 + i * 47
            draw.rounded_rectangle((bx, 322 - bh, bx + 28, 322), radius=4, fill=accent if i % 3 == 0 else dim)
    elif variant == "lab":
        # Benchmark table + comparison bars
        draw.rounded_rectangle((20, 86, 390, 340), radius=12, fill=card_bg, outline=border, width=2)
        for row in range(5):
            ry = 112 + row * 42
            draw.rounded_rectangle((36, ry, 170, ry + 14), radius=4, fill=(180, 192, 220) if row == 0 else (90, 104, 136))
            bar_w = max(50, 170 - row * 22)
            draw.rounded_rectangle((196, ry, 196 + bar_w, ry + 14), radius=4, fill=accent if row < 2 else dim)
        draw.rounded_rectangle((410, 86, w - 20, 340), radius=12, fill=card_bg, outline=border, width=2)
        cx, cy = 515, 210
        draw.ellipse((cx - 72, cy - 72, cx + 72, cy + 72), outline=dim, width=18)
        draw.arc((cx - 72, cy - 72, cx + 72, cy + 72), start=-90, end=155, fill=accent, width=18)
        draw.ellipse((cx - 42, cy - 42, cx + 42, cy + 42), fill=card_bg)
    elif variant == "personal":
        # Editorial reading layout
        draw.rounded_rectangle((20, 86, 410, 216), radius=12, fill=card_bg, outline=accent, width=2)
        for row in range(4):
            ry = 110 + row * 24
            draw.rounded_rectangle((40, ry, 360 - (row % 2) * 58, ry + 12), radius=4, fill=accent if row == 0 else (120, 134, 166))
        draw.rounded_rectangle((20, 234, 410, 340), radius=12, fill=card_bg, outline=border, width=2)
        for row in range(3):
            ry = 258 + row * 24
            draw.rounded_rectangle((40, ry, 350 - row * 34, ry + 10), radius=4, fill=(92, 106, 138))
        draw.rounded_rectangle((430, 86, w - 20, 340), radius=12, fill=card_bg, outline=border, width=2)
        for row in range(6):
            ry = 112 + row * 36
            draw.rounded_rectangle((450, ry, 594, ry + 14), radius=4, fill=dim if row % 2 else (96, 112, 146))
    else:
        # Docs article layout
        draw.rounded_rectangle((20, 86, 168, 340), radius=10, fill=card_bg, outline=border, width=2)
        for row in range(7):
            ry = 108 + row * 30
            draw.rounded_rectangle((36, ry, 146, ry + 11), radius=4, fill=accent if row == 1 else (78, 92, 122))
        draw.rounded_rectangle((188, 86, w - 20, 340), radius=12, fill=card_bg, outline=border, width=2)
        draw.rounded_rectangle((212, 110, 448, 130), radius=6, fill=accent)
        for row in range(4):
            ry = 148 + row * 20
            draw.rounded_rectangle((212, ry, 588 - (row % 2) * 64, ry + 10), radius=4, fill=(116, 130, 164))
        draw.rounded_rectangle((212, 240, 592, 316), radius=8, fill=(11, 14, 23), outline=dim, width=2)
        draw.rounded_rectangle((230, 260, 468, 270), radius=3, fill=accent)
        draw.rounded_rectangle((230, 282, 520, 292), radius=3, fill=(96, 116, 150))

    # Crisp bottom-left label pill
    draw.rounded_rectangle((20, h - 38, 22, h - 38), radius=2, fill=accent)
    _ = title
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# In-Process Localhost Demo HTTP Server (Zero External Requests)
# ---------------------------------------------------------------------------


_BASE_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body {
  background: #0b0e17;
  color: #edf2ff;
  font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
  line-height: 1.55;
  overflow: hidden;
}
body {
  background-image:
    radial-gradient(ellipse 68% 48% at 18% 12%, rgba(0, 229, 255, 0.11), transparent 65%),
    radial-gradient(ellipse 55% 45% at 88% 82%, rgba(168, 85, 247, 0.10), transparent 65%);
  min-height: 100vh;
}
.mono { font-family: 'Cascadia Code', 'Consolas', monospace; }
.badge {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 3px 10px; border-radius: 999px; font-size: 11px; font-weight: 600;
  border: 1px solid rgba(0, 229, 255, 0.45); color: #7ceeff;
  background: rgba(0, 229, 255, 0.10);
}
.badge.ok { border-color: rgba(34, 197, 94, 0.5); color: #86efac; background: rgba(34, 197, 94, 0.12); }
.badge.purple { border-color: rgba(168, 85, 247, 0.5); color: #d8b4fe; background: rgba(168, 85, 247, 0.12); }
.badge.amber { border-color: rgba(245, 158, 11, 0.5); color: #fcd34d; background: rgba(245, 158, 11, 0.12); }
.card {
  background: rgba(17, 24, 39, 0.86);
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 14px;
  padding: 16px 18px;
}
"""

_DOCS_HTML = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Bowser Architecture &amp; Zero-Trust Runbook</title>
<link rel="icon" href="/favicon/docs.png" />
<style>
{_BASE_CSS}
.shell {{ display: grid; grid-template-columns: 162px 1fr; height: 100vh; padding: 68px 22px 20px 20px; gap: 18px; }}
.nav {{ display: flex; flex-direction: column; gap: 5px; padding-top: 6px; }}
.nav-title {{ font-size: 11px; letter-spacing: 0.08em; text-transform: uppercase; color: #7c89a6; margin: 0 0 8px 10px; }}
.nav a {{ text-decoration: none; color: #9db0d4; padding: 7px 10px; border-radius: 10px; font-size: 12.5px; border: 1px solid transparent; white-space: nowrap; }}
.nav a.active {{ color: #edf2ff; background: rgba(0, 229, 255, 0.12); border-color: rgba(0, 229, 255, 0.38); }}
.main {{ display: flex; flex-direction: column; gap: 13px; padding-top: 4px; max-width: 660px; }}
.kicker {{ display: flex; align-items: center; gap: 8px; }}
h1 {{ font-size: 24px; font-weight: 700; letter-spacing: -0.02em; color: #f8fbff; }}
p.lead {{ color: #b2c0db; font-size: 13.5px; }}
.grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; }}
.stat-label {{ font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.06em; color: #7f8fab; }}
.stat-val {{ font-size: 18px; font-weight: 700; color: #00e5ff; margin-top: 3px; }}
.highlight-box {{
  background: rgba(0, 229, 255, 0.09);
  border: 1px solid rgba(0, 229, 255, 0.36);
  border-left: 3px solid #00e5ff;
  border-radius: 10px;
  padding: 11px 13px;
  font-size: 13px;
  color: #e6f6ff;
}}
mark {{ background: rgba(0, 229, 255, 0.28); color: #ffffff; padding: 1px 4px; border-radius: 4px; }}
pre {{
  background: #070a12; border: 1px solid rgba(255,255,255,0.08);
  border-radius: 12px; padding: 12px 14px; font-size: 11.5px; color: #a5f3fc;
  line-height: 1.55; overflow: hidden;
}}
.checklist {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; font-size: 13px; color: #c7d2e8; }}
.chk {{ display: flex; align-items: center; gap: 8px; }}
.dot {{ width: 8px; height: 8px; border-radius: 99px; background: #22c55e; flex-shrink: 0; }}
</style>
</head>
<body>
<div class="shell">
  <aside class="nav">
    <div class="nav-title">Runbook · Core</div>
    <a class="active" href="#">01 · TLS &amp; DNS Triage</a>
    <a href="#">02 · Profile Isolation</a>
    <a href="#">03 · Read-Only Shield</a>
    <a href="#">04 · FTS5 Web Memory</a>
    <a href="#">05 · Local Ollama Actions</a>
    <a href="#">06 · Evidence Capture</a>
  </aside>
  <main class="main">
    <div class="kicker">
      <span class="badge">● Zero-Trust Ops</span>
      <span class="badge ok">Shield Ready</span>
      <span class="badge purple">Localhost Demo</span>
    </div>
    <h1>Bowser Architecture &amp; Zero-Trust Runbook</h1>
    <p class="lead">Fast, reproducible checks for isolated Chromium workspace sessions, read-only request enforcement, and local neural micro-skills.</p>
    <div class="grid">
      <div class="card"><div class="stat-label">Workspace Mode</div><div class="stat-val">Isolated WAL</div></div>
      <div class="card"><div class="stat-label">Shield Policy</div><div class="stat-val" style="color:#4ade80">GET / HEAD</div></div>
      <div class="card"><div class="stat-label">Local Inference</div><div class="stat-val" style="color:#d8b4fe">qwen3.5:4b</div></div>
    </div>
    <div class="highlight-box">
      <mark>When conditional access fails after an edge proxy certificate rotation, verify that the OCSP stapling response matches the active intermediate CA before clearing session cookies.</mark>
    </div>
    <pre class="mono">$ openssl s_client -connect gateway.demo.local:443 -status | grep -E "Verify|OCSP"
OCSP Response Status: successful (0x0)
Verify return code: 0 (ok)
Profile: ws_work  ·  Cookie Store: Persistent  ·  Shield: Enforced</pre>
    <div class="card">
      <div class="stat-label" style="margin-bottom:8px;">Session Safety Checklist</div>
      <div class="checklist">
        <div class="chk"><span class="dot"></span>Separate QWebEngineProfile per workspace</div>
        <div class="chk"><span class="dot"></span>Mobile UA isolated inside Side-App pane</div>
        <div class="chk"><span class="dot"></span>FTS5 + BM25 offline Web Memory indexing</div>
        <div class="chk"><span class="dot"></span>Sanitized 85% JPEG capture with CSS blur</div>
      </div>
    </div>
  </main>
</div>
</body>
</html>
"""

_MOBILE_HTML = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Ops Quick Reference</title>
<link rel="icon" href="/favicon/mobile.png" />
<style>
{_BASE_CSS}
body {{ padding: 66px 14px 14px 14px; display: flex; flex-direction: column; gap: 11px; }}
.top {{ display: flex; justify-content: space-between; align-items: center; }}
h2 {{ font-size: 16px; font-weight: 700; color: #f8fbff; }}
.row {{ display: flex; justify-content: space-between; align-items: center; padding: 9px 11px; border-radius: 10px; background: rgba(11, 14, 23, 0.72); border: 1px solid rgba(255,255,255,0.07); font-size: 12.5px; }}
.ok-txt {{ color: #4ade80; font-weight: 600; }}
.warn-txt {{ color: #fbbf24; font-weight: 600; }}
.cmd {{ font-size: 11.5px; color: #a5f3fc; background: #070a12; border-radius: 8px; padding: 9px 10px; border: 1px solid rgba(0,229,255,0.22); }}
</style>
</head>
<body>
  <div class="top">
    <h2>Ops Quick Ref</h2>
    <span class="badge ok">● Healthy</span>
  </div>
  <div class="card" style="display:flex; flex-direction:column; gap:8px; padding:12px;">
    <div style="font-size:11px; color:#8494b3; text-transform:uppercase; letter-spacing:0.06em;">Cluster Endpoints</div>
    <div class="row"><span>Auth Gateway</span><span class="ok-txt">14 ms</span></div>
    <div class="row"><span>Edge Proxy EU/NA</span><span class="ok-txt">22 ms</span></div>
    <div class="row"><span>Telemetry Ingest</span><span class="warn-txt">68 ms</span></div>
    <div class="row"><span>Local Ollama</span><span class="ok-txt">Ready</span></div>
  </div>
  <div class="card" style="display:flex; flex-direction:column; gap:8px; padding:12px;">
    <div style="font-size:11px; color:#8494b3; text-transform:uppercase; letter-spacing:0.06em;">Quick Commands</div>
    <div class="cmd mono">Resolve-DnsName auth.demo.local</div>
    <div class="cmd mono">curl -I https://status.demo.local</div>
  </div>
  <div class="card" style="padding:12px; display:flex; flex-direction:column; gap:6px;">
    <div style="font-size:11px; color:#8494b3; text-transform:uppercase; letter-spacing:0.06em;">Active Safeguards</div>
    <div style="font-size:12px; color:#cbd5e1;">• Read-Only Shield: <strong style="color:#4ade80">Active</strong></div>
    <div style="font-size:12px; color:#cbd5e1;">• Ad-Blocker Rules: <strong style="color:#7ceeff">Loaded</strong></div>
    <div style="font-size:12px; color:#cbd5e1;">• Profile: <strong style="color:#d8b4fe">side_app_mobile</strong></div>
  </div>
</body>
</html>
"""

_STATUS_HTML = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Cloud Ops · Cluster Telemetry</title>
<link rel="icon" href="/favicon/pulse.png" />
<style>
{_BASE_CSS}
body {{ padding: 28px; display: flex; flex-direction: column; gap: 16px; }}
.hdr {{ display: flex; justify-content: space-between; align-items: center; }}
h1 {{ font-size: 24px; }}
.kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }}
.kpi-val {{ font-size: 26px; font-weight: 700; color: #00e5ff; margin-top: 4px; }}
.bars {{ display: flex; align-items: flex-end; gap: 10px; height: 140px; padding-top: 18px; }}
.bar {{ flex: 1; border-radius: 6px 6px 0 0; background: linear-gradient(180deg, #00e5ff 0%, rgba(0,229,255,0.22) 100%); }}
</style>
</head>
<body>
  <div class="hdr">
    <div><h1>Cloud Ops · Cluster Telemetry</h1><p style="color:#8fa0bf; font-size:13px;">Synthetic localhost dashboard for Bowser showcase</p></div>
    <span class="badge ok">● All Systems Operational</span>
  </div>
  <div class="kpis">
    <div class="card"><div style="font-size:11px;color:#8494b3;">UPTIME (30D)</div><div class="kpi-val" style="color:#4ade80;">99.98%</div></div>
    <div class="card"><div style="font-size:11px;color:#8494b3;">P95 LATENCY</div><div class="kpi-val">14 ms</div></div>
    <div class="card"><div style="font-size:11px;color:#8494b3;">OPEN INCIDENTS</div><div class="kpi-val" style="color:#a855f7;">0</div></div>
    <div class="card"><div style="font-size:11px;color:#8494b3;">ACTIVE NODES</div><div class="kpi-val" style="color:#38bdf8;">42</div></div>
  </div>
  <div class="card">
    <div style="font-size:12px; color:#9db0d4;">Request Throughput (req/s)</div>
    <div class="bars">
      <div class="bar" style="height:46%"></div><div class="bar" style="height:62%"></div><div class="bar" style="height:54%"></div>
      <div class="bar" style="height:78%"></div><div class="bar" style="height:68%"></div><div class="bar" style="height:92%"></div>
      <div class="bar" style="height:80%"></div><div class="bar" style="height:86%"></div><div class="bar" style="height:72%"></div>
      <div class="bar" style="height:96%"></div><div class="bar" style="height:84%"></div><div class="bar" style="height:88%"></div>
    </div>
  </div>
</body>
</html>
"""

_LAB_HTML = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8" /><title>Local Inference Lab · Qwen 3.5</title>
<link rel="icon" href="/favicon/lab.png" />
<style>{_BASE_CSS} body {{ padding: 28px; display:flex; flex-direction:column; gap:14px; }}</style>
</head>
<body>
  <div style="display:flex; justify-content:space-between; align-items:center;">
    <h1 style="font-size:24px;">Local Inference Lab · Qwen 3.5</h1>
    <span class="badge purple">num_ctx=16384 · think=False</span>
  </div>
  <div class="card">
    <p style="color:#b8c6e0; font-size:14px;">Benchmark notes for offline KV-cache reuse across summarization, error triage, and bilingual EN/FR translation micro-skills.</p>
  </div>
</body>
</html>
"""

_PERSONAL_HTML = f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8" /><title>Daily Engineering Digest</title>
<link rel="icon" href="/favicon/news.png" />
<style>{_BASE_CSS} body {{ padding: 28px; display:flex; flex-direction:column; gap:14px; }}</style>
</head>
<body>
  <div style="display:flex; justify-content:space-between; align-items:center;">
    <h1 style="font-size:24px;">Daily Engineering Digest</h1>
    <span class="badge ok">Reading List</span>
  </div>
  <div class="card">
    <p style="color:#b8c6e0; font-size:14px;">Curated engineering notes, browser architecture articles, and desktop UI craft references.</p>
  </div>
</body>
</html>
"""


def _start_demo_server(
    favicons: dict[str, bytes],
) -> tuple[http.server.ThreadingHTTPServer, str]:
    pages: dict[str, bytes] = {
        "/docs": _DOCS_HTML.encode("utf-8"),
        "/status": _STATUS_HTML.encode("utf-8"),
        "/mobile": _MOBILE_HTML.encode("utf-8"),
        "/lab": _LAB_HTML.encode("utf-8"),
        "/personal": _PERSONAL_HTML.encode("utf-8"),
        "/": _DOCS_HTML.encode("utf-8"),
    }

    class _DemoHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path.startswith("/favicon/") and path.endswith(".png"):
                slug = path[len("/favicon/") : -4]
                payload = favicons.get(slug)
                if payload is not None:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
            body = pages.get(path)
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *_args: Any) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _DemoHandler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, name="bowser-demo-http", daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


# ---------------------------------------------------------------------------
# Qt Wait, Capture & Validation Helpers
# ---------------------------------------------------------------------------


def _wait_ms(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(max(0, int(ms)), loop.quit)
    loop.exec()
    QApplication.processEvents()


def _wait_viewport_loaded(vp: Any, *, timeout_ms: int = 8000) -> None:
    """Wait briefly for a real QtWebEngineView page load to settle."""
    if vp is None:
        return
    view = vp.widget()
    sig = getattr(view, "loadFinished", None)
    if sig is None:
        _wait_ms(400)
        return
    loop = QEventLoop()
    done = [False]

    def _finish(*_args: Any) -> None:
        if not done[0]:
            done[0] = True
            loop.quit()

    sig.connect(_finish)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(_finish)
    timer.start(timeout_ms)
    # Also check if already loaded after a tiny yield
    QTimer.singleShot(350, lambda: _finish() if getattr(view, "url", lambda: None)() and getattr(view, "title", lambda: "")() else None)
    loop.exec()
    timer.stop()
    try:
        sig.disconnect(_finish)
    except Exception:
        pass
    _wait_ms(700)


def _max_rgb_stddev(img: Image.Image) -> float:
    stat = ImageStat.Stat(img.convert("RGB"))
    return max(float(s) for s in stat.stddev) if stat.stddev else 0.0


def _validate_png(path: Path, *, check_center: bool = True) -> tuple[tuple[int, int], float, float]:
    if not path.is_file():
        raise RuntimeError(f"Screenshot missing: {path}")
    size_bytes = path.stat().st_size
    if size_bytes <= 10_240:
        raise RuntimeError(f"Screenshot too small ({size_bytes} bytes): {path}")
    with Image.open(path) as img:
        rgb = img.convert("RGB")
        dims = rgb.size
        overall = _max_rgb_stddev(rgb)
        if not math.isfinite(overall) or overall <= 5.0:
            raise RuntimeError(f"Screenshot looks solid/blank (stddev={overall:.2f}): {path}")
        if check_center:
            cw, ch = rgb.size
            crop = rgb.crop((cw // 4, ch // 4, (cw * 3) // 4, (ch * 3) // 4))
            center_std = _max_rgb_stddev(crop)
            if center_std <= 3.0:
                raise RuntimeError(
                    f"Screenshot center looks black/solid (center_stddev={center_std:.2f}): {path}"
                )
    return dims, size_bytes / 1024.0, overall


def _capture_window(
    window: MainWindow,
    out_path: Path,
    *,
    expect_web_center: bool = True,
) -> tuple[tuple[int, int], float, float]:
    screen = window.screen() or QGuiApplication.primaryScreen()
    assert screen is not None, "No primary screen available for screenshot capture."
    window.raise_()
    bring_window_to_front(int(window.winId()))
    window.activateWindow()
    window.repaint()
    QApplication.processEvents()
    _wait_ms(800)

    # Grab directly from the desktop compositor at window geometry while window is topmost
    # so GPU-composited QtWebEngineView updates are always captured fresh.
    geom = window.geometry()
    pixmap = screen.grabWindow(0, geom.x(), geom.y(), geom.width(), geom.height())
    pixmap.save(str(out_path), "PNG")
    return _validate_png(out_path, check_center=expect_web_center)


def _clamp_main_geometry(window: MainWindow) -> None:
    screen = QGuiApplication.primaryScreen()
    assert screen is not None
    avail = screen.availableGeometry()
    w = min(TARGET_WIDTH, avail.width())
    h = min(TARGET_HEIGHT, avail.height())
    # Keep slightly below/left of the top-right screen corner to avoid GPU driver overlays
    x = avail.x() + max(0, (avail.width() - w) // 2 - 40)
    y = avail.y() + max(0, min(avail.height() - h, (avail.height() - h) // 2 + 24))
    window.setGeometry(QRect(x, y, w, h))


# ---------------------------------------------------------------------------
# Demo State Seeding (Strictly Through Services, Zero Raw SQL)
# ---------------------------------------------------------------------------


def _seed_demo_state(
    *,
    service: BrowserService,
    thumb_service: ThumbnailService,
    shield_service: ShieldService,
    permissions_service: PermissionsService,
    data_dir: Path,
    base_url: str,
    favicons: dict[str, bytes],
) -> dict[str, Any]:
    """Replace seeded external defaults with crisp localhost demo data & generated assets."""
    # Remove default external favorites & side-apps
    for fav in list(service.list_all_favorites()):
        service.remove_favorite(fav.id, data_dir=data_dir)
    for app in list(service.list_side_apps()):
        service.delete_side_app(app.id, data_dir=data_dir)

    ws_by_name = {ws.name: ws for ws in service.list_workspaces("persistent")}
    work_ws = ws_by_name["Work"]
    lab_ws = ws_by_name["Lab"]
    personal_ws = ws_by_name["Personal"]

    # Helper to replace all tabs inside a persistent workspace
    def _reset_ws_tabs(ws_id: int, specs: list[tuple[str, str, str, str, str]]) -> list[Any]:
        old_tabs = list(service.list_tabs(ws_id))
        created = []
        for idx, (title, route, icon_slug, accent, variant) in enumerate(specs):
            tab = service.open_tab(ws_id, f"{base_url}{route}", title, activate=(idx == 0))
            png = _make_preview_card_png(title, accent, variant)
            thumb_service.store_thumbnail(tab.id, png)
            thumb_service.store_favicon(tab.id, favicons[icon_slug])
            created.append(tab)
        for old in old_tabs:
            service.close_tab(old.id)
        service.activate_tab(ws_id, created[0].id)
        return created

    work_tabs = _reset_ws_tabs(
        work_ws.id,
        [
            ("Bowser Architecture & Runbook", "/docs", "docs", "#00E5FF", "docs"),
            ("Cloud Ops · Cluster Telemetry", "/status", "pulse", "#22C55E", "status"),
            ("Local Inference Lab", "/lab", "lab", "#A855F7", "lab"),
        ],
    )
    _reset_ws_tabs(
        lab_ws.id,
        [
            ("Qwen 3.5 Benchmarks", "/lab", "lab", "#A855F7", "lab"),
            ("Cluster Telemetry", "/status", "pulse", "#00E5FF", "status"),
        ],
    )
    _reset_ws_tabs(
        personal_ws.id,
        [
            ("Daily Engineering Digest", "/personal", "news", "#22C55E", "personal"),
            ("Bowser Docs", "/docs", "docs", "#00E5FF", "docs"),
        ],
    )

    # Seed 1 Ephemeral Mission (thumbnails/favicons remain strictly in memory)
    eph_ws = service.create_ephemeral_workspace("Incident Triage #402", f"{base_url}/status")
    eph_tabs = service.list_tabs(eph_ws.id)
    if eph_tabs:
        service.update_tab_navigation(eph_tabs[0].id, title="Edge Proxy Status", url=f"{base_url}/status")
        thumb_service.store_thumbnail(
            eph_tabs[0].id,
            _make_preview_card_png("Edge Proxy Status", "#FF4D2E", "status"),
        )
        thumb_service.store_favicon(eph_tabs[0].id, favicons["pulse"])

    # Global Favorites (workspace_id = NULL)
    for title, route, slug in (
        ("Docs", "/docs", "docs"),
        ("Status", "/status", "pulse"),
        ("Lab", "/lab", "lab"),
        ("Digest", "/personal", "news"),
    ):
        service.pin_favorite(
            workspace_id=None,
            title=title,
            url=f"{base_url}{route}",
            favicon_bytes=favicons[slug],
            data_dir=data_dir,
        )

    # Workspace Favorites (2 concise chips per column so Overview stays crisp & unclipped)
    for title, route, slug in (
        ("Runbook", "/docs", "docs"),
        ("Telemetry", "/status", "pulse"),
    ):
        service.pin_favorite(
            workspace_id=work_ws.id,
            title=title,
            url=f"{base_url}{route}",
            favicon_bytes=favicons[slug],
            data_dir=data_dir,
        )

    for title, route, slug in (
        ("Benchmarks", "/lab", "lab"),
        ("AI Lab", "/docs", "spark"),
    ):
        service.pin_favorite(
            workspace_id=lab_ws.id,
            title=title,
            url=f"{base_url}{route}",
            favicon_bytes=favicons[slug],
            data_dir=data_dir,
        )

    for title, route, slug in (
        ("Digest", "/personal", "news"),
        ("Apps", "/mobile", "grid"),
    ):
        service.pin_favorite(
            workspace_id=personal_ws.id,
            title=title,
            url=f"{base_url}{route}",
            favicon_bytes=favicons[slug],
            data_dir=data_dir,
        )

    # 5 Right Sidebar Side-Apps with generated 32x32 PNG favicons
    side_apps = []
    for title, route, slug, mode in (
        ("Ops Ref", "/mobile", "mobile", "mobile"),
        ("Telemetry", "/status", "pulse", "mobile"),
        ("Runbook", "/docs", "docs", "mobile"),
        ("AI Lab", "/lab", "spark", "desktop"),
        ("Digest", "/personal", "news", "mobile"),
    ):
        side_apps.append(
            service.pin_side_app(
                title=title,
                url=f"{base_url}{route}",
                icon_emoji="",
                view_mode=mode,  # type: ignore[arg-type]
                favicon_bytes=favicons[slug],
                data_dir=data_dir,
            )
        )

    # Sanitized demo Downloads directory so no personal Windows username appears in screenshots
    settings_service = SettingsService(SettingsRepository(service.repo.db))
    settings_service.set_downloads_dir(data_dir / "Downloads")

    # Shield, Ad-Block & Site Permissions demo entries for Settings screenshot
    shield_service.shield_domain("prod.ops.demo.local")
    shield_service.add_adblock_bypass("status.demo.local")
    permissions_service.set_rule("https://meet.demo.local", "microphone", "allow")
    permissions_service.set_rule("https://docs.demo.local", "clipboard", "allow")

    status_thumb_png = _make_preview_card_png("Cloud Ops · Cluster Telemetry", "#22C55E", "status")
    return {
        "work_ws": work_ws,
        "docs_tab": work_tabs[0],
        "status_tab": work_tabs[1],
        "status_thumb_png": status_thumb_png,
        "side_app_mobile": side_apps[0],
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp_ctx = tempfile.TemporaryDirectory(prefix="bowser_shots_", ignore_cleanup_errors=True)
    data_dir = Path(tmp_ctx.name).resolve()

    favicons: dict[str, bytes] = {
        "docs": _make_favicon_png("#0F172A", "#00E5FF", "docs"),
        "pulse": _make_favicon_png("#0F172A", "#22C55E", "pulse"),
        "lab": _make_favicon_png("#1E1233", "#A855F7", "lab"),
        "news": _make_favicon_png("#0D1F17", "#34D399", "news"),
        "mobile": _make_favicon_png("#0F172A", "#38BDF8", "mobile"),
        "shield": _make_favicon_png("#0D211B", "#10B981", "shield"),
        "grid": _make_favicon_png("#181C30", "#60A5FA", "grid"),
        "spark": _make_favicon_png("#1E1430", "#C084FC", "spark"),
        "cal": _make_favicon_png("#241B0D", "#F59E0B", "cal"),
    }

    server, base_url = _start_demo_server(favicons)

    db = DatabaseManager(db_file_path(data_dir))
    apply_migrations(db)
    seed_defaults_if_empty(db)

    settings_service = SettingsService(SettingsRepository(db))
    permissions_service = PermissionsService(PermissionsRepository(db), settings_service)
    _configure_qtwebengine_env(
        settings_service.get_performance(),
        force_gpu=False,
        force_no_gpu=False,
    )

    repo = BrowserRepository(db)
    service = BrowserService(repo)
    shield_service = ShieldService(ShieldRepository(db), settings_service=settings_service)
    web_memory_service = WebMemoryService(WebMemoryRepository(db))
    thumb_service = ThumbnailService(
        repo,
        data_dir,
        is_private=lambda _url, eph: eph,
    )

    seeded = _seed_demo_state(
        service=service,
        thumb_service=thumb_service,
        shield_service=shield_service,
        permissions_service=permissions_service,
        data_dir=data_dir,
        base_url=base_url,
        favicons=favicons,
    )

    app = QApplication.instance() or QApplication(sys.argv)
    assert isinstance(app, QApplication)
    app.setApplicationName("BowserScreenshotCapture")

    from src.browser.request_interceptor import BowserUrlRequestInterceptor

    interceptor = BowserUrlRequestInterceptor(shield_service.policy, parent=app)
    profile_manager = ProfileManager(
        profiles_root_path(data_dir),
        url_request_interceptor=interceptor,
    )
    factory = build_viewport_factory(
        use_stub=False,
        profile_manager=profile_manager,
        settings_service=settings_service,
    )
    downloads_service = DownloadsService(DownloadsRepository(db), settings_service, parent=app)
    registry = ShortcutRegistry()

    window_manager = WindowManager(
        service=service,
        shortcut_registry=registry,
        viewport_factory=factory,
        profile_manager=profile_manager,
        shield_service=shield_service,
        web_memory_service=web_memory_service,
        ollama_client=None,
        data_dir=data_dir,
        thumbnail_service=thumb_service,
        settings_service=settings_service,
        permissions_service=permissions_service,
        downloads_service=downloads_service,
        interceptor=interceptor,
        parent=app,
    )

    window = MainWindow(
        service=service,
        shortcut_registry=registry,
        viewport_factory=factory,
        profile_manager=profile_manager,
        shield_service=shield_service,
        web_memory_service=web_memory_service,
        ollama_client=None,
        data_dir=data_dir,
        thumbnail_service=thumb_service,
        settings_service=settings_service,
        permissions_service=permissions_service,
        downloads_service=downloads_service,
        auto_probe_ollama=False,
        enable_tray_icon=False,
        enable_global_hotkey=False,
        startup_enabled=False,
        window_id="main",
        window_manager=window_manager,
        initial_workspace_id=seeded["work_ws"].id,
    )
    window_manager.register_window(window, primary=True)

    # Display an audible badge on the background /status tab without playing real audio
    audible_tab_id = int(seeded["status_tab"].id)
    orig_audio_state = window._get_tab_audio_state

    def _demo_audio_state(tab_id: int) -> tuple[bool, bool]:
        if tab_id == audible_tab_id:
            return (True, False)
        return orig_audio_state(tab_id)

    window._get_tab_audio_state = _demo_audio_state  # type: ignore[method-assign]
    window.overview_page._audio_state_provider = _demo_audio_state  # type: ignore[attr-defined]

    results: list[tuple[str, tuple[int, int], float, float]] = []
    aborted = [False]

    def _failsafe_abort() -> None:
        aborted[0] = True
        print("ERROR: Screenshot capture timed out (35s failsafe).", file=sys.stderr)
        try:
            window_manager.quit_all()
        finally:
            app.quit()

    failsafe = QTimer()
    failsafe.setSingleShot(True)
    failsafe.timeout.connect(_failsafe_abort)
    failsafe.start(FAILSAFE_TIMEOUT_MS)

    try:
        # Keep capture window strictly topmost so background IDE/apps never occlude compositor grabs.
        window.setWindowFlags(window.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        _clamp_main_geometry(window)
        window.show()
        bring_window_to_front(int(window.winId()))
        window.raise_()
        window.activateWindow()
        QApplication.processEvents()

        # ------------------------------------------------------------------
        # 1. hero.png — Focus Canvas + TopGlassPill + Paired Right Side Panel
        # ------------------------------------------------------------------
        _wait_viewport_loaded(window.active_viewport())
        window.top_hover.lock_focus()
        window.open_side_app(seeded["side_app_mobile"].id)
        window._sync_hover_overlays()
        window._update_top_pill_context()
        # Allocate balanced Focus Canvas / SidePane widths (never letting SidePane consume 100%)
        rail_reserve = window._right_rail_reserve_px()
        side_w = 340
        main_w = max(600, window.width() - rail_reserve - side_w - 8)
        window.focus_splitter.setSizes([main_w, side_w])
        window._sync_side_pane_layout_margins()
        window.right_popover.setFixedHeight(max(266, window.right_popover.sizeHint().height()))
        window.right_popover.updateGeometry()
        window._reposition_overlays()
        _wait_viewport_loaded(window.side_pane.viewport)
        results.append(("hero.png", *_capture_window(window, OUT_DIR / "hero.png")))

        # ------------------------------------------------------------------
        # 2. overview.png — Workspaces & Tabs Overview (Alt+O, Index 1)
        # ------------------------------------------------------------------
        window.close_side_pane()
        window.top_hover.unlock_focus(0.0, start_exit_grace=False)
        window.top_hover.dismiss(0.0)
        window._sync_hover_overlays()
        window.set_overview_visible(True)
        window.overview_page.refresh()
        results.append(
            ("overview.png", *_capture_window(window, OUT_DIR / "overview.png", expect_web_center=False))
        )

        # ------------------------------------------------------------------
        # 3. spotlight_favorites.png — Spotlight URL Bar & Pinned Favorites
        # ------------------------------------------------------------------
        window.set_overview_visible(False)
        _wait_ms(300)
        window.handle_action("focus_url_bar")
        results.append(
            (
                "spotlight_favorites.png",
                *_capture_window(window, OUT_DIR / "spotlight_favorites.png"),
            )
        )
        window.spotlight.hide()

        # ------------------------------------------------------------------
        # 4. left_tab_rail.png — Left-Edge Hover Tab Rail & TabPreviewCard
        # ------------------------------------------------------------------
        window.left_hover.lock_focus()
        window.refresh_left_tab_rail()
        window._sync_hover_overlays()
        window.show_tab_preview(audible_tab_id)
        window._reposition_overlays()
        results.append(
            ("left_tab_rail.png", *_capture_window(window, OUT_DIR / "left_tab_rail.png"))
        )
        window.hide_tab_preview_immediately()
        window.left_hover.unlock_focus(0.0, start_exit_grace=False)
        window.left_hover.dismiss(0.0)
        window._sync_hover_overlays()

        # ------------------------------------------------------------------
        # 5. ai_selection_popover.png — SelectionQuickPill + AIPopover
        # ------------------------------------------------------------------
        screen = window.screen() or QGuiApplication.primaryScreen()
        assert screen is not None
        avail = screen.availableGeometry()
        sample_quote = (
            "When conditional access fails after an edge proxy certificate rotation, "
            "verify that the OCSP stapling response matches the active intermediate CA "
            "before clearing session cookies."
        )
        bounds = QRect(12, 24, window.width() - 24, window.height() - 36)
        pill_anchor_local = QPoint(385, 360)
        pill_anchor_global = window.mapToGlobal(pill_anchor_local)
        window.selection_quick_pill.show_for(
            sample_quote,
            pill_anchor_local,
            (pill_anchor_global.x(), pill_anchor_global.y()),
            bounds,
        )
        ai_anchor_global = window.mapToGlobal(QPoint(630, 175))
        window.ai_popover.set_online_status(
            True,
            models=("qwen3.5:4b", "qwen3-embedding:0.6b"),
        )
        window.ai_popover.enter_selection_mode(
            sample_quote,
            anchor_global_pos=(ai_anchor_global.x(), ai_anchor_global.y()),
        )
        window.ai_popover.show_result(
            "explain_and_translate",
            "Explanation:\n"
            "• After rotating a TLS certificate on the edge proxy, a stale or mismatched "
            "OCSP stapling response can cause Conditional Access handshakes to fail.\n"
            "• Validate the stapled intermediate CA chain first instead of resetting user "
            "browser cookies prematurely.\n\n"
            "Translation (EN → FR):\n"
            "Lorsque l'accès conditionnel échoue après une rotation de certificat sur le "
            "mandataire périphérique, vérifiez que la réponse d'agrafage OCSP correspond "
            "à l'autorité de certification intermédiaire active avant de vider les témoins "
            "de session.",
            "selection · qwen3.5:4b",
        )
        window._reposition_overlays()
        window.selection_quick_pill.raise_()
        window.ai_popover.raise_()
        results.append(
            (
                "ai_selection_popover.png",
                *_capture_window(window, OUT_DIR / "ai_selection_popover.png"),
            )
        )
        window.selection_quick_pill.hide()
        window.ai_popover.hide()

        # ------------------------------------------------------------------
        # 6. bubble_hover_card.png — Single-Tab Floating Favicon Bubble
        # ------------------------------------------------------------------
        backdrop = QFrame(None)
        backdrop.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        backdrop.setStyleSheet(
            "QFrame { background-color: #0B0E17; border: 1px solid #1E293B; border-radius: 14px; }"
        )
        bd_w, bd_h = 520, 340
        bd_x = max(avail.x() + 24, avail.x() + avail.width() - bd_w - 80)
        bd_y = max(avail.y() + 24, avail.y() + avail.height() - bd_h - 80)
        backdrop.setGeometry(bd_x, bd_y, bd_w, bd_h)
        backdrop.show()
        backdrop.raise_()
        QApplication.processEvents()

        drop_pt = QPoint(bd_x + 76, bd_y + 112)
        detached = window_manager.detach_tab_to_bubble(window.window_id, audible_tab_id, drop_pt)
        assert detached is not None and detached.bubble_window is not None
        # Patch detached window's audio state provider so live load events keep the demo 🔊 badge
        detached._get_tab_audio_state = _demo_audio_state  # type: ignore[method-assign]
        # Re-apply crisp dark neon thumbnail in case detach captured an unpainted background page
        thumb_service.store_thumbnail(audible_tab_id, seeded["status_thumb_png"])
        bubble = detached.bubble_window
        detached_tab = service.repo.get_tab(audible_tab_id)
        assert detached_tab is not None
        bubble.update_state(
            detached_tab,
            "#22C55E",
            thumb_service.get_favicon_bytes(audible_tab_id),
            thumb_service.get_thumbnail_bytes(audible_tab_id),
            is_audible=True,
            is_muted=False,
        )
        bubble.move(bd_x + 48, bd_y + 76)
        bubble.show()
        bubble.raise_()
        bubble.show_preview_now()
        # Explicitly keep mute_btn laid out & visible and repaint before grabbing
        card = bubble.preview_card
        card.mute_btn.setText("🔊")
        card.mute_btn.show()
        card.layout().activate()
        card.adjustSize()
        card.move(bubble.x() + BUBBLE_SIZE + 14, bd_y + max(24, (bd_h - card.height()) // 2))
        card.show()
        card.raise_()
        QApplication.processEvents()
        _wait_ms(700)

        union = bubble.geometry().united(card.geometry()).adjusted(-36, -36, 36, 36)
        crop = union.intersected(backdrop.geometry())
        bubble_pm = screen.grabWindow(0, crop.x(), crop.y(), crop.width(), crop.height())
        bubble_out = OUT_DIR / "bubble_hover_card.png"
        bubble_pm.save(str(bubble_out), "PNG")
        results.append(("bubble_hover_card.png", *_validate_png(bubble_out, check_center=True)))

        detached._on_bubble_close_window_requested()
        backdrop.hide()
        backdrop.close()
        backdrop.deleteLater()
        QApplication.processEvents()

        # ------------------------------------------------------------------
        # 7. settings_page.png — Native Settings Page (Ctrl+,, Index 2)
        # ------------------------------------------------------------------
        window.set_settings_visible(True)
        window.settings_page.set_ollama_status(True, ["qwen3.5:4b", "qwen3-embedding:0.6b"])
        # Use a clean generic path label in the screenshot (zero personal username)
        window.settings_page.downloads_dir_input.setText(r"C:\Bowser\Downloads")
        window.settings_page.nav_list.setCurrentRow(0)
        results.append(
            (
                "settings_page.png",
                *_capture_window(
                    window,
                    OUT_DIR / "settings_page.png",
                    expect_web_center=False,
                ),
            )
        )

    finally:
        failsafe.stop()
        window_manager.quit_all()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QApplication.processEvents()
        server.shutdown()
        server.server_close()
        db.close()
        tmp_ctx.cleanup()

    if aborted[0]:
        return 1

    print("Captured and validated 7 Bowser screenshots:")
    for name, (w, h), kb, std in results:
        print(f"  - docs/screenshots/{name:<26} {w}x{h:<6} {kb:7.1f} KB   stddev={std:5.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
