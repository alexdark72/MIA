"""
MIA dashboard: the centre of the main window as a full HUD.

        ┌ uptime ─────── MIA OS ─────── engine ┐
        │ CPU      │                    │ WEATHER   │
        │ MEMORY   │   neural core      │ ACTIVITY  │
        │ DISKS    │   (HudCanvas)      │ PROCESSES │
        │ NETWORK  │ voice        face  │ LEARNING  │
        └──────────┴────────────────────┴───────────┘

The window's top bar, the chat on the right and everything the rest of the app
calls on `hud` are untouched: `MiaDashboard` only wraps the existing HudCanvas
and puts panels around it. Panels are drawn with QPainter in the theme colours,
read one shared `Telemetry` sampler (psutil, once a second) and cost nothing
while hidden. On narrow windows the side columns fold away: the core always
stays.

Pure helpers (`fmt_bytes`, `fmt_rate`, `fmt_uptime`, `learning_level`,
`engine_label`, `weather_glyph`) hold the logic that is worth testing.
"""

from __future__ import annotations

import math
import socket
import threading
import time
from collections import deque
from typing import Optional

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gui.themes.tokens import C, qcol
from gui.themes.typography import FONT_MONO, FONT_UI

HISTORY = 60  # samples (seconds) kept for the graphs


# ═════════════════════════════════════════════════════════════════════════════
#  Pure helpers
# ═════════════════════════════════════════════════════════════════════════════
def fmt_bytes(n: float) -> str:
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024.0 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} TB"


def fmt_rate(bps: float) -> str:
    """Bytes per second -> '3 KB/s'."""
    bps = max(0.0, float(bps))
    if bps < 1024:
        return f"{bps:.0f} B/s"
    if bps < 1024 ** 2:
        return f"{bps / 1024:.0f} KB/s"
    return f"{bps / 1024 ** 2:.1f} MB/s"


def fmt_uptime(seconds: float) -> str:
    """'attiva da 3g 14h 27m' style core: '3g 14h 27m', '14h 27m', '27m'."""
    s = max(0, int(seconds))
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}g {h}h {m}m"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


_DAYS_IT = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
_MONTHS_IT = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
              "agosto", "settembre", "ottobre", "novembre", "dicembre")


def fmt_date_it(t: Optional[time.struct_time] = None) -> str:
    """'giovedì 3 dicembre 2026' — independent of the computer's locale."""
    t = t or time.localtime()
    return f"{_DAYS_IT[t.tm_wday]} {t.tm_mday} {_MONTHS_IT[t.tm_mon - 1]} {t.tm_year}"


def learning_level(facts: int, skills: int, indexed: int, dialogs: int = 0,
                   tools: int = 0, abilities: int = 0) -> tuple[int, int, float]:
    """(level, points, progress to next level 0..1).

    Points: every remembered fact 1, every skill MIA created 3, every fact
    indexed by meaning 0.5, every conversation turn 1, every action that worked
    0.5, and every DIFFERENT kind of action MIA has managed 2. Level n needs
    5*(n-1)^2 points, so the first levels come quickly and later ones slowly:
    a few conversations reach level 2, level 10 takes weeks of use.
    """
    pos = lambda v: max(0, int(v))  # noqa: E731
    points = (pos(facts) + 3 * pos(skills) + pos(indexed) // 2
              + pos(dialogs) + pos(tools) // 2 + 2 * pos(abilities))
    level = 1 + int(math.sqrt(points / 5.0))
    lo = 5 * (level - 1) ** 2
    hi = 5 * level ** 2
    return level, points, (points - lo) / max(1, hi - lo)


_ENGINE_NAMES = {
    "lmstudio": "LM Studio",
    "ollama": "Ollama",
    "llamacpp": "llama.cpp",
    "vllm": "vLLM",
    "jan": "Jan",
    "groq": "Groq",
}


def engine_label(providers_block: dict) -> str:
    """The name shown in the MOTORI tile, from the saved providers block."""
    block = providers_block or {}
    if str(block.get("mode") or "").lower() != "pipeline":
        return "Gemini Live"
    llm = str((block.get("pipeline") or {}).get("llm") or "").strip()
    creds = {}
    for key in ("creds_offline", "creds_online", "creds"):
        scoped = block.get(key)
        if isinstance(scoped, dict) and isinstance(scoped.get(llm), dict):
            creds = scoped[llm]
            break
    cid = str(creds.get("catalog") or "").strip().lower()
    if cid:
        return _ENGINE_NAMES.get(cid, cid)
    return llm or "Pipeline"


def weather_glyph(code: int, is_day: bool = True) -> str:
    """Open-Meteo WMO code -> 'sun' | 'moon' | 'partly' | 'cloud' | 'rain' | 'snow' | 'storm' | 'fog'."""
    c = int(code)
    if c == 0:
        return "sun" if is_day else "moon"
    if c in (1, 2):
        return "partly"
    if c == 3:
        return "cloud"
    if c in (45, 48):
        return "fog"
    if 51 <= c <= 67 or 80 <= c <= 82:
        return "rain"
    if 71 <= c <= 77 or c in (85, 86):
        return "snow"
    if c >= 95:
        return "storm"
    return "cloud"


_WEATHER_TEXT = {
    "sun": "sereno", "moon": "sereno", "partly": "poco nuvoloso", "cloud": "coperto",
    "fog": "nebbia", "rain": "pioggia", "snow": "neve", "storm": "temporale",
}


# ═════════════════════════════════════════════════════════════════════════════
#  Telemetry
# ═════════════════════════════════════════════════════════════════════════════
class Telemetry:
    """One sampler for every panel. `tick()` runs once a second on the GUI thread
    and is cheap; the process list is refreshed every other tick."""

    def __init__(self) -> None:
        import psutil

        self._ps = psutil
        self.ncpu = psutil.cpu_count(logical=True) or 1
        self.cpu_total = 0.0
        self.cpu_cores: list[float] = [0.0] * self.ncpu
        self.cpu_freq = 0.0
        self.cpu_hist: deque = deque([0.0] * HISTORY, maxlen=HISTORY)
        self.ram_pct = self.swap_pct = 0.0
        self.ram_used = self.ram_total = 0
        self.swap_used = self.swap_total = 0
        self.disks: list[dict] = []
        self.disk_read = self.disk_write = 0.0
        self.disk_hist: deque = deque([0.0] * HISTORY, maxlen=HISTORY)
        self.net_down = self.net_up = 0.0
        self.net_down_hist: deque = deque([0.0] * HISTORY, maxlen=HISTORY)
        self.net_up_hist: deque = deque([0.0] * HISTORY, maxlen=HISTORY)
        self.ip = ""
        self.procs: list[dict] = []
        self.boot = psutil.boot_time()
        self._last_io: Optional[tuple] = None
        self._proc_cache: dict = {}
        self._n = 0
        psutil.cpu_percent(percpu=True)  # prime: first call is always 0

    # -- sampling
    def tick(self) -> None:
        ps = self._ps
        now = time.monotonic()
        try:
            self.cpu_cores = ps.cpu_percent(percpu=True) or self.cpu_cores
            self.cpu_total = sum(self.cpu_cores) / max(1, len(self.cpu_cores))
            self.cpu_hist.append(self.cpu_total)
            f = ps.cpu_freq()
            self.cpu_freq = float(f.current) / 1000.0 if f else 0.0
        except Exception:
            pass
        try:
            vm, sw = ps.virtual_memory(), ps.swap_memory()
            self.ram_pct, self.ram_used, self.ram_total = vm.percent, vm.used, vm.total
            self.swap_pct, self.swap_used, self.swap_total = sw.percent, sw.used, sw.total
        except Exception:
            pass
        try:
            dio, nio = ps.disk_io_counters(), ps.net_io_counters()
            cur = (now, dio.read_bytes if dio else 0, dio.write_bytes if dio else 0,
                   nio.bytes_recv if nio else 0, nio.bytes_sent if nio else 0)
            if self._last_io:
                dt = max(0.2, cur[0] - self._last_io[0])
                self.disk_read = (cur[1] - self._last_io[1]) / dt
                self.disk_write = (cur[2] - self._last_io[2]) / dt
                self.net_down = (cur[3] - self._last_io[3]) / dt
                self.net_up = (cur[4] - self._last_io[4]) / dt
                self.disk_hist.append(self.disk_read + self.disk_write)
                self.net_down_hist.append(self.net_down)
                self.net_up_hist.append(self.net_up)
            self._last_io = cur
        except Exception:
            pass
        if self._n % 5 == 0:
            self._sample_disks()
        if self._n % 30 == 0:
            self.ip = self._local_ip()
        if self._n % 2 == 0:
            self._sample_procs()
        self._n += 1

    def _sample_disks(self) -> None:
        out = []
        try:
            for part in self._ps.disk_partitions(all=False):
                if "cdrom" in part.opts or part.fstype in ("", "squashfs", "tmpfs"):
                    continue
                if part.mountpoint.startswith(("/snap", "/boot", "/var/lib")):
                    continue
                try:
                    u = self._ps.disk_usage(part.mountpoint)
                except Exception:
                    continue
                label = part.mountpoint.rstrip("\\/") or part.mountpoint
                if len(part.mountpoint) <= 3:  # C:\ style
                    label = part.mountpoint.rstrip("\\") or part.mountpoint
                out.append({"name": label[:10], "pct": u.percent, "free": u.free})
                if len(out) >= 4:
                    break
        except Exception:
            pass
        self.disks = out

    def _sample_procs(self) -> None:
        ps = self._ps
        rows, alive = [], set()
        try:
            for proc in ps.process_iter(["pid", "name", "memory_percent"]):
                pid = proc.info["pid"]
                alive.add(pid)
                cached = self._proc_cache.get(pid)
                if cached is None:
                    cached = self._proc_cache[pid] = proc
                    try:
                        cached.cpu_percent(None)  # prime
                    except Exception:
                        pass
                    continue
                try:
                    cpu = cached.cpu_percent(None) / self.ncpu
                except Exception:
                    continue
                name = proc.info.get("name") or ""
                if not name or name == "System Idle Process":
                    continue
                rows.append({"name": name, "cpu": cpu, "mem": proc.info.get("memory_percent") or 0.0})
        except Exception:
            pass
        for pid in set(self._proc_cache) - alive:
            self._proc_cache.pop(pid, None)
        rows.sort(key=lambda r: -r["cpu"])
        self.procs = rows[:6]

    @staticmethod
    def _local_ip() -> str:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(0.2)
                s.connect(("10.255.255.255", 1))  # no packet is sent for UDP connect
                return s.getsockname()[0]
        except Exception:
            return ""

    @property
    def uptime(self) -> float:
        return max(0.0, time.time() - self.boot)


# ═════════════════════════════════════════════════════════════════════════════
#  Panels
# ═════════════════════════════════════════════════════════════════════════════
def _font(size: float, bold: bool = False, mono: bool = True) -> QFont:
    f = QFont(FONT_MONO if mono else FONT_UI)
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


class Panel(QWidget):
    """A framed HUD tile: letter-spaced title, optional right-hand value, a
    corner bracket. Subclasses draw into `body` (below the title)."""

    TITLE = ""

    def __init__(self, telemetry: Telemetry, parent=None):
        super().__init__(parent)
        self.t = telemetry
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(120, 60)

    def right_text(self) -> str:
        return ""

    def paint_body(self, p: QPainter, body: QRectF) -> None:  # pragma: no cover
        pass

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.fillRect(r, qcol(C.PANEL, 175))
        p.setPen(QPen(qcol(C.PRI, 85), 1.0))
        p.drawRect(r)
        # corner brackets
        p.setPen(QPen(qcol(C.PRI, 200), 1.6))
        k = 9.0
        p.drawLine(QPointF(r.left(), r.top() + k), QPointF(r.left(), r.top()))
        p.drawLine(QPointF(r.left(), r.top()), QPointF(r.left() + k, r.top()))
        p.drawLine(QPointF(r.right(), r.bottom() - k), QPointF(r.right(), r.bottom()))
        p.drawLine(QPointF(r.right(), r.bottom()), QPointF(r.right() - k, r.bottom()))
        # header
        f = _font(7.5, True)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.2)
        p.setFont(f)
        p.setPen(qcol(C.PRI, 235))
        p.drawText(QRectF(r.left() + 10, r.top() + 4, r.width() * 0.6, 16), Qt.AlignmentFlag.AlignVCenter, self.TITLE)
        rt = self.right_text()
        if rt:
            p.setFont(_font(7.5, True))
            p.setPen(qcol(C.TEXT, 230))
            p.drawText(QRectF(r.left() + 10, r.top() + 4, r.width() - 20, 16),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, rt)
        p.setPen(QPen(qcol(C.PRI, 40), 1.0))
        p.drawLine(QPointF(r.left() + 6, r.top() + 22), QPointF(r.right() - 6, r.top() + 22))
        self.paint_body(p, QRectF(r.left() + 10, r.top() + 28, r.width() - 20, r.height() - 36))
        p.end()


def _plot(p: QPainter, rect: QRectF, values, vmax: float, color: QColor, fill: bool = True) -> None:
    vals = list(values)
    if len(vals) < 2 or rect.width() < 4 or rect.height() < 4:
        return
    vmax = max(vmax, 1e-9)
    pts = [
        QPointF(rect.left() + rect.width() * i / (len(vals) - 1),
                rect.bottom() - rect.height() * max(0.0, min(1.0, v / vmax)))
        for i, v in enumerate(vals)
    ]
    path = QPainterPath(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    if fill:
        area = QPainterPath(path)
        area.lineTo(QPointF(rect.right(), rect.bottom()))
        area.lineTo(QPointF(rect.left(), rect.bottom()))
        area.closeSubpath()
        g = QLinearGradient(0, rect.top(), 0, rect.bottom())
        top = QColor(color)
        top.setAlpha(80)
        bot = QColor(color)
        bot.setAlpha(0)
        g.setColorAt(0.0, top)
        g.setColorAt(1.0, bot)
        p.fillPath(area, g)
    p.setPen(QPen(color, 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)


class CpuPanel(Panel):
    TITLE = "CPU"

    def right_text(self):
        return f"{self.t.cpu_total:.0f}%"

    def paint_body(self, p, b):
        graph = QRectF(b.left(), b.top(), b.width(), b.height() * 0.55)
        p.setPen(QPen(qcol(C.PRI, 30), 1.0))
        for i in range(1, 4):
            y = graph.top() + graph.height() * i / 4
            p.drawLine(QPointF(graph.left(), y), QPointF(graph.right(), y))
        _plot(p, graph, self.t.cpu_hist, 100.0, qcol(C.PRI))
        bars = QRectF(b.left(), graph.bottom() + 14, b.width(), max(8.0, b.bottom() - graph.bottom() - 28))
        n = max(1, len(self.t.cpu_cores))
        w = bars.width() / n
        for i, v in enumerate(self.t.cpu_cores):
            h = bars.height() * max(0.04, min(1.0, v / 100.0))
            p.fillRect(QRectF(bars.left() + i * w + 1, bars.bottom() - h, max(1.0, w - 2), h),
                       qcol(C.PRI, 170 if v > 3 else 70))
        p.setFont(_font(6.5))
        p.setPen(qcol(C.TEXT, 170))
        p.drawText(QRectF(b.left(), b.bottom() - 13, b.width(), 13), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{n} core")
        if self.t.cpu_freq:
            p.drawText(QRectF(b.left(), b.bottom() - 13, b.width(), 13), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{self.t.cpu_freq:.1f} GHz")


class MemoryPanel(Panel):
    TITLE = "MEMORIA"

    def right_text(self):
        return f"{fmt_bytes(self.t.ram_used)} / {fmt_bytes(self.t.ram_total)}"

    def _dial(self, p, rect: QRectF, pct: float, label: str, sub: str, color: QColor):
        d = min(rect.width(), rect.height()) - 6
        c = rect.center()
        arc = QRectF(c.x() - d / 2, c.y() - d / 2, d, d)
        p.setPen(QPen(qcol(C.PRI, 40), max(4.0, d * 0.09)))
        p.drawArc(arc, 0, 360 * 16)
        pen = QPen(color, max(4.0, d * 0.09))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(arc, 90 * 16, int(-360 * 16 * max(0.0, min(100.0, pct)) / 100.0))
        p.setPen(qcol(C.TEXT, 240))
        p.setFont(_font(max(8.0, d * 0.16), True, mono=False))
        p.drawText(QRectF(arc.left(), c.y() - d * 0.2, d, d * 0.22), Qt.AlignmentFlag.AlignCenter, f"{pct:.0f}%")
        p.setFont(_font(max(6.0, d * 0.085), True))
        p.drawText(QRectF(arc.left(), c.y() + d * 0.02, d, d * 0.16), Qt.AlignmentFlag.AlignCenter, label)
        p.setFont(_font(max(5.5, d * 0.07)))
        p.setPen(qcol(C.TEXT, 150))
        p.drawText(QRectF(arc.left(), c.y() + d * 0.17, d, d * 0.15), Qt.AlignmentFlag.AlignCenter, sub)

    def paint_body(self, p, b):
        half = b.width() / 2
        self._dial(p, QRectF(b.left(), b.top(), half, b.height()), self.t.ram_pct, "RAM",
                   f"{fmt_bytes(self.t.ram_used)}", qcol(C.PRI))
        self._dial(p, QRectF(b.left() + half, b.top(), half, b.height()), self.t.swap_pct, "SWAP",
                   "scambio", qcol(C.PRI))


class DisksPanel(Panel):
    TITLE = "DISCHI"

    def right_text(self):
        return f"{len(self.t.disks)} vol."

    def paint_body(self, p, b):
        disks = self.t.disks[:3]
        spark_h = b.height() * 0.28 if disks else b.height()
        rows_h = b.height() - spark_h - 4
        row_h = rows_h / max(1, len(disks)) if disks else 0
        for i, d in enumerate(disks):
            y = b.top() + i * row_h
            p.setFont(_font(7, True))
            p.setPen(qcol(C.TEXT, 235))
            p.drawText(QRectF(b.left(), y, 34, row_h), Qt.AlignmentFlag.AlignVCenter, d["name"])
            bar = QRectF(b.left() + 36, y + row_h * 0.25, b.width() - 36 - 92, row_h * 0.5)
            segs = 32
            sw = bar.width() / segs
            on = int(round(segs * d["pct"] / 100.0))
            hot = d["pct"] >= 85
            for s in range(segs):
                col = (qcol(C.ACC) if d["pct"] >= 65 else qcol(C.PRI)) if s < on else qcol(C.PRI, 35)
                if hot and s < on:
                    col = qcol(C.MUTED_C)
                p.fillRect(QRectF(bar.left() + s * sw + 0.5, bar.top(), max(1.0, sw - 1.5), bar.height()), col)
            p.setFont(_font(7, True))
            p.setPen(qcol(C.TEXT, 235))
            p.drawText(QRectF(bar.right() + 4, y, 30, row_h), Qt.AlignmentFlag.AlignVCenter, f"{d['pct']:.0f}%")
            p.setFont(_font(6))
            p.setPen(qcol(C.TEXT, 150))
            p.drawText(QRectF(bar.right() + 32, y, 60, row_h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       f"{fmt_bytes(d['free'])} liberi")
        if disks:
            g = QRectF(b.left(), b.bottom() - spark_h + 2, b.width(), spark_h - 14)
            _plot(p, g, self.t.disk_hist, max(1.0, max(self.t.disk_hist) * 1.2), qcol(C.ACC))
            p.setFont(_font(6))
            p.setPen(qcol(C.TEXT, 150))
            p.drawText(QRectF(b.left(), b.bottom() - 11, b.width(), 11), Qt.AlignmentFlag.AlignLeft,
                       f"LETT {fmt_rate(self.t.disk_read)}")
            p.drawText(QRectF(b.left(), b.bottom() - 11, b.width(), 11), Qt.AlignmentFlag.AlignRight,
                       f"SCRIT {fmt_rate(self.t.disk_write)}")
        else:
            p.setFont(_font(7))
            p.setPen(qcol(C.TEXT, 150))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, "nessun volume")


class NetPanel(Panel):
    TITLE = "RETE"

    def right_text(self):
        return f"▼ {fmt_rate(self.t.net_down)}"

    def paint_body(self, p, b):
        h = b.height()
        top = QRectF(b.left(), b.top() + 12, b.width(), h * 0.4)
        bot = QRectF(b.left(), b.top() + h * 0.55 + 12, b.width(), h * 0.4 - 8)
        green, orange = qcol(C.GREEN), qcol(C.ACC)
        p.setFont(_font(6.5, True))
        p.setPen(green)
        p.drawText(QRectF(b.left(), b.top(), b.width(), 12), Qt.AlignmentFlag.AlignLeft, f"▼ {fmt_rate(self.t.net_down)}")
        p.setPen(qcol(C.TEXT, 150))
        if self.t.ip:
            p.drawText(QRectF(b.left(), b.top(), b.width(), 12), Qt.AlignmentFlag.AlignRight, f"IP {self.t.ip}")
        _plot(p, top, self.t.net_down_hist, max(1024.0, max(self.t.net_down_hist) * 1.2), green)
        p.setPen(orange)
        p.drawText(QRectF(b.left(), b.top() + h * 0.55, b.width(), 12), Qt.AlignmentFlag.AlignLeft, f"▲ {fmt_rate(self.t.net_up)}")
        _plot(p, bot, self.t.net_up_hist, max(1024.0, max(self.t.net_up_hist) * 1.2), orange)


class WeatherPanel(Panel):
    """Open-Meteo (no key). The city is set by double-clicking the panel."""

    TITLE = "METEO"

    def __init__(self, telemetry, parent=None):
        super().__init__(telemetry, parent)
        self._data: Optional[dict] = None
        self._city = ""
        self._fetched = 0.0
        self._busy = False
        self._error = ""
        self.setToolTip("Doppio clic per impostare la città")

    def right_text(self):
        return self._city

    def set_city(self, city: str) -> None:
        self._city = (city or "").strip()
        self._data, self._fetched = None, 0.0
        self.refresh()

    def refresh(self) -> None:
        if self._busy or not self._city or time.time() - self._fetched < 900:
            return
        self._busy = True
        threading.Thread(target=self._fetch, args=(self._city,), daemon=True, name="mia-weather").start()

    def _fetch(self, city: str) -> None:
        try:
            import httpx

            g = httpx.get("https://geocoding-api.open-meteo.com/v1/search",
                          params={"name": city, "count": 1, "language": "it"}, timeout=8).json()
            res = (g.get("results") or [None])[0]
            if not res:
                raise RuntimeError("città non trovata")
            f = httpx.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": res["latitude"], "longitude": res["longitude"],
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min",
                "timezone": "auto", "forecast_days": 4}, timeout=8).json()
            self._data, self._error = f, ""
        except Exception as e:
            self._data, self._error = None, str(e)[:40] or "non disponibile"
        self._fetched = time.time()
        self._busy = False

    def mouseDoubleClickEvent(self, event):
        city, ok = QInputDialog.getText(self, "Meteo", "Città:", text=self._city)
        if ok and city.strip():
            try:
                from memory.config_manager import save_dashboard_city

                save_dashboard_city(city.strip())
            except Exception:
                pass
            self.set_city(city)

    def _glyph(self, p: QPainter, kind: str, c: QPointF, r: float) -> None:
        sun, cloud = qcol("#ffd43b"), qcol("#dfe9f5")
        p.setPen(Qt.PenStyle.NoPen)
        if kind in ("sun", "partly"):
            p.setBrush(sun)
            sc = c if kind == "sun" else QPointF(c.x() - r * 0.25, c.y() - r * 0.25)
            p.drawEllipse(sc, r * 0.55, r * 0.55)
            p.setPen(QPen(sun, max(1.0, r * 0.1)))
            for i in range(8):
                a = i * math.pi / 4
                p.drawLine(QPointF(sc.x() + r * 0.72 * math.cos(a), sc.y() + r * 0.72 * math.sin(a)),
                           QPointF(sc.x() + r * 0.95 * math.cos(a), sc.y() + r * 0.95 * math.sin(a)))
            p.setPen(Qt.PenStyle.NoPen)
        if kind == "moon":
            p.setBrush(qcol("#f1f5ff"))
            p.drawEllipse(c, r * 0.7, r * 0.7)
            p.setBrush(qcol(C.PANEL))
            p.drawEllipse(QPointF(c.x() + r * 0.3, c.y() - r * 0.15), r * 0.62, r * 0.62)
        if kind in ("partly", "cloud", "rain", "snow", "storm", "fog"):
            p.setBrush(cloud)
            cx, cy = c.x() + (r * 0.15 if kind == "partly" else 0), c.y() + r * 0.15
            p.drawEllipse(QPointF(cx - r * 0.3, cy), r * 0.42, r * 0.42)
            p.drawEllipse(QPointF(cx + r * 0.15, cy - r * 0.15), r * 0.5, r * 0.5)
            p.drawRoundedRect(QRectF(cx - r * 0.72, cy, r * 1.5, r * 0.42), r * 0.2, r * 0.2)
            if kind in ("rain", "storm"):
                p.setPen(QPen(qcol(C.PRI), max(1.0, r * 0.1)))
                for dx in (-0.35, 0.0, 0.35):
                    p.drawLine(QPointF(cx + r * dx, cy + r * 0.55), QPointF(cx + r * (dx - 0.1), cy + r * 0.85))
            if kind == "snow":
                p.setPen(QPen(qcol("#ffffff"), max(1.0, r * 0.12)))
                for dx in (-0.3, 0.1, 0.4):
                    p.drawPoint(QPointF(cx + r * dx, cy + r * 0.7))

    def paint_body(self, p, b):
        self.refresh()
        d = self._data
        if not self._city:
            p.setFont(_font(7))
            p.setPen(qcol(C.TEXT, 170))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       "Doppio clic per\nimpostare la città")
            return
        if not d:
            p.setFont(_font(7))
            p.setPen(qcol(C.TEXT, 170))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, self._error or "caricamento…")
            return
        cur, daily = d.get("current", {}), d.get("daily", {})
        kind = weather_glyph(cur.get("weather_code", 3), bool(cur.get("is_day", 1)))
        gh = min(b.height() * 0.5, 54.0)
        self._glyph(p, kind, QPointF(b.left() + gh * 0.6, b.top() + gh * 0.55), gh * 0.5)
        p.setPen(qcol(C.TEXT, 245))
        p.setFont(_font(max(16.0, gh * 0.42), True, mono=False))
        p.drawText(QRectF(b.left() + gh * 1.25, b.top(), b.width() - gh * 1.25, gh * 0.7),
                   Qt.AlignmentFlag.AlignVCenter, f"{cur.get('temperature_2m', 0):.0f}°")
        p.setFont(_font(8, mono=False))
        p.setPen(qcol(C.PRI, 235))
        p.drawText(QRectF(b.left() + gh * 1.25, b.top() + gh * 0.62, b.width() - gh * 1.25, 14),
                   Qt.AlignmentFlag.AlignVCenter, _WEATHER_TEXT.get(kind, ""))
        p.setFont(_font(6.5))
        p.setPen(qcol(C.TEXT, 170))
        p.drawText(QRectF(b.left(), b.top() + gh * 0.95, b.width(), 12), Qt.AlignmentFlag.AlignLeft,
                   f"perc. {cur.get('apparent_temperature', 0):.0f}° · umid. {cur.get('relative_humidity_2m', 0):.0f}% · vento {cur.get('wind_speed_10m', 0):.0f} km/h")
        days = daily.get("time", [])[1:4]
        if days:
            cw = b.width() / len(days)
            names = ("lun", "mar", "mer", "gio", "ven", "sab", "dom")
            for i, day in enumerate(days):
                try:
                    import datetime

                    nm = names[datetime.date.fromisoformat(day).weekday()]
                except Exception:
                    nm = day[-5:]
                x = b.left() + i * cw
                k2 = weather_glyph(daily["weather_code"][i + 1], True)
                self._glyph(p, k2, QPointF(x + 11, b.bottom() - 11), 9)
                p.setFont(_font(6.5, True))
                p.setPen(qcol(C.TEXT, 235))
                p.drawText(QRectF(x + 24, b.bottom() - 24, cw - 24, 12), Qt.AlignmentFlag.AlignVCenter, nm)
                p.setFont(_font(6))
                p.setPen(qcol(C.TEXT, 160))
                p.drawText(QRectF(x + 24, b.bottom() - 12, cw - 24, 12), Qt.AlignmentFlag.AlignVCenter,
                           f"{daily['temperature_2m_max'][i + 1]:.0f}/{daily['temperature_2m_min'][i + 1]:.0f}°")


class ActivityPanel(Panel):
    """What MIA is doing and the latest log lines."""

    TITLE = ""

    def __init__(self, telemetry, hud, parent=None):
        super().__init__(telemetry, parent)
        self._hud = hud
        self.lines: deque = deque(maxlen=40)
        self.hint = "In ascolto: di' «MIA» per attivarmi."
        self.lines.append(self.hint)

    def push(self, text: str) -> None:
        text = " ".join(str(text).split())
        if text:
            self.lines.append(text)
            self.update()

    def paintEvent(self, e):
        st = str(getattr(self._hud, "state", "") or "").replace("_", " ").lower()
        self.TITLE = {"initialising": "avvio", "listening": "in ascolto", "speaking": "parla",
                      "thinking": "pensa", "processing": "elabora"}.get(st, st or "inattiva")
        super().paintEvent(e)

    def right_text(self):
        return time.strftime("%H:%M:%S")

    def paint_body(self, p, b):
        f = _font(7.5, mono=False)
        p.setFont(f)
        lh = 13.0
        n = max(1, int(b.height() // lh))
        shown = list(self.lines)[-n:]
        y = b.top()
        for line in shown:
            p.setPen(qcol(C.TEXT, 205))
            p.drawText(QRectF(b.left() + 4, y, b.width() - 4, lh), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(line, Qt.TextElideMode.ElideRight, int(b.width() - 6)))
            y += lh
        p.setPen(QPen(qcol(C.PRI, 90), 1.0))
        p.drawLine(QPointF(b.left(), b.top() + 1), QPointF(b.left(), b.bottom()))


class ProcPanel(Panel):
    TITLE = "PROCESSI · CPU / RAM"

    def right_text(self):
        return self.t.procs[0]["name"][:14] if self.t.procs else ""

    def paint_body(self, p, b):
        rows = self.t.procs[:6]
        if not rows:
            p.setFont(_font(7))
            p.setPen(qcol(C.TEXT, 150))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, "…")
            return
        rh = b.height() / 6
        top = max(1.0, max(r["cpu"] for r in rows))
        for i, r in enumerate(rows):
            y = b.top() + i * rh
            p.setFont(_font(6.8, mono=False))
            p.setPen(qcol(C.TEXT, 225))
            p.drawText(QRectF(b.left(), y, b.width() * 0.38, rh), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(r["name"], Qt.TextElideMode.ElideRight, int(b.width() * 0.38)))
            bar = QRectF(b.left() + b.width() * 0.4, y + rh * 0.3, b.width() * 0.34, rh * 0.4)
            p.fillRect(bar, qcol(C.PRI, 30))
            frac = max(0.02, min(1.0, r["cpu"] / max(top, 10.0)))
            p.fillRect(QRectF(bar.left(), bar.top(), bar.width() * frac, bar.height()),
                       qcol(C.MUTED_C) if r["cpu"] > 50 else qcol(C.PRI, 200))
            p.setFont(_font(6.5, True))
            p.setPen(qcol(C.TEXT, 235))
            p.drawText(QRectF(bar.right() + 3, y, 34, rh), Qt.AlignmentFlag.AlignVCenter, f"{r['cpu']:.1f}%")
            p.setPen(qcol(C.TEXT, 150))
            p.drawText(QRectF(b.right() - 36, y, 36, rh), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       f"{r['mem']:.1f}%")


class LearningPanel(Panel):
    """A constellation that grows with what MIA remembers, and a level."""

    TITLE = "APPRENDIMENTO"

    def __init__(self, telemetry, parent=None):
        super().__init__(telemetry, parent)
        self.facts = self.skills = self.indexed = 0
        self.dialogs = self.tools = self.abilities = 0
        self._stamp = 0.0  # slow sources: memory file, vector db, skills folder
        self._fast = 0.0   # in-memory counters: cheap, read often

    @staticmethod
    def _edges(pts):
        """Chain plus each point's nearest neighbour: a small connected network."""
        edges = {(i - 1, i) for i in range(1, len(pts))}
        for i, a in enumerate(pts):
            best = sorted((j for j in range(len(pts)) if j != i),
                          key=lambda j: (pts[j].x() - a.x()) ** 2 + (pts[j].y() - a.y()) ** 2)[:2]
            for j in best:
                edges.add((min(i, j), max(i, j)))
        return sorted(edges)

    def _points(self):
        return learning_level(self.facts, self.skills, self.indexed,
                              self.dialogs, self.tools, self.abilities)

    def refresh(self) -> None:
        now = time.time()
        if now - self._fast >= 2:
            self._fast = now
            try:
                from memory import learning_stats

                snap = learning_stats.snapshot()
                self.dialogs, self.tools, self.abilities = snap["dialogs"], snap["tools"], snap["abilities"]
            except Exception:
                pass
        if now - self._stamp < 20:
            return
        self._stamp = now
        try:
            from memory.memory_manager import load_memory

            mem = load_memory()
            self.facts = sum(len(v) for v in mem.values() if isinstance(v, dict))
        except Exception:
            pass
        try:
            from memory import semantic

            self.indexed = semantic.count()
        except Exception:
            pass
        try:
            from core.paths import data

            folder = data("skills")
            n = sum(1 for _ in folder.glob("*.py")) if folder.is_dir() else 0
            from core import skill_forge

            self.skills = n + skill_forge.count_active()
        except Exception:
            pass

    def right_text(self):
        self.refresh()
        return f"LV {self._points()[0]}"

    def paint_body(self, p, b):
        self.refresh()
        level, points, prog = self._points()
        # constellation: deterministic points, as many as the points earned (max 26)
        n = min(26, 5 + points // 2)
        area = QRectF(b.left(), b.top(), b.width() * 0.58, b.height())
        pts = []
        for i in range(n):
            a = math.sin(i * 12.9898) * 43758.5453
            c = math.sin(i * 78.233) * 12543.1357
            pts.append(QPointF(area.left() + (a - math.floor(a)) * area.width(),
                               area.top() + (c - math.floor(c)) * area.height()))
        now = time.time()
        edges = self._edges(pts)
        # dendrites: faint resting lines
        p.setPen(QPen(qcol(C.PRI, 60), 1.0))
        for a, c2 in edges:
            p.drawLine(pts[a], pts[c2])
        # electric impulses travelling along the lines, with a fading trail;
        # a node flashes when an impulse reaches it
        flash = {}
        for k, (a, c2) in enumerate(edges):
            seed = (math.sin(k * 91.7) * 4375.85) % 1.0
            speed = 0.55 + 0.5 * ((math.sin(k * 17.3) * 977.1) % 1.0)
            u = ((now * speed + seed * 3.0) % 2.4)
            if u >= 1.0:
                continue
            for j in range(5):  # trail
                t0, t1 = max(0.0, u - 0.07 * (j + 1)), max(0.0, u - 0.07 * j)
                if t1 <= t0:
                    continue
                pa = QPointF(pts[a].x() + (pts[c2].x() - pts[a].x()) * t0, pts[a].y() + (pts[c2].y() - pts[a].y()) * t0)
                pb = QPointF(pts[a].x() + (pts[c2].x() - pts[a].x()) * t1, pts[a].y() + (pts[c2].y() - pts[a].y()) * t1)
                p.setPen(QPen(qcol(C.TEXT if j < 2 else C.PRI, int(235 - j * 45)), 1.6 if j < 2 else 1.2))
                p.drawLine(pa, pb)
            head = QPointF(pts[a].x() + (pts[c2].x() - pts[a].x()) * u, pts[a].y() + (pts[c2].y() - pts[a].y()) * u)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcol(C.PRI, 70))
            p.drawEllipse(head, 3.6, 3.6)
            p.setBrush(qcol(C.TEXT, 255))
            p.drawEllipse(head, 1.6, 1.6)
            if u > 0.88:
                flash[c2] = max(flash.get(c2, 0.0), (u - 0.88) / 0.12)
        for i, pt in enumerate(pts):
            f = flash.get(i, 0.0)
            p.setPen(Qt.PenStyle.NoPen)
            if f > 0:
                p.setBrush(qcol(C.PRI, int(110 * f)))
                p.drawEllipse(pt, 2.0 + 4.0 * f, 2.0 + 4.0 * f)
            p.setBrush(qcol(C.TEXT, 235 if f > 0 else 190))
            p.drawEllipse(pt, 1.8, 1.8)
        # level ring
        d = min(b.width() * 0.34, b.height() * 0.62)
        c = QPointF(b.right() - d / 2 - 4, b.top() + d / 2 + 2)
        ring = QRectF(c.x() - d / 2, c.y() - d / 2, d, d)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcol(C.PRI, 45), 3.0))
        p.drawArc(ring, 0, 360 * 16)
        pen = QPen(qcol(C.PRI), 3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(ring, 90 * 16, int(-360 * 16 * prog))
        p.setPen(qcol(C.TEXT, 240))
        p.setFont(_font(6.5))
        p.drawText(QRectF(ring.left(), c.y() - d * 0.33, d, d * 0.22), Qt.AlignmentFlag.AlignCenter, "LV")
        p.setFont(_font(max(11.0, d * 0.34), True, mono=False))
        p.drawText(QRectF(ring.left(), c.y() - d * 0.2, d, d * 0.5), Qt.AlignmentFlag.AlignCenter, str(level))
        p.setFont(_font(6.2))
        p.setPen(qcol(C.TEXT, 170))
        p.drawText(QRectF(b.left() + b.width() * 0.34, b.bottom() - 38, b.width() * 0.66, 38),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                   f"Dialoghi {self.dialogs} · Azioni {self.tools}\n"
                   f"Ricordi {self.facts} · Abilità {self.abilities}\n"
                   f"Skill {self.skills} · Indice {self.indexed}")


class VoicePanel(Panel):
    TITLE = "VOCE"

    def __init__(self, telemetry, hud, parent=None):
        super().__init__(telemetry, parent)
        self._hud = hud
        self.setMinimumSize(110, 64)

    def right_text(self):
        h = self._hud
        if getattr(h, "muted", False):
            return "muto"
        if getattr(h, "speaking", False):
            return "parla"
        return "ascolto" if getattr(h, "state", "") == "LISTENING" else "inattiva"

    def paint_body(self, p, b):
        amp = 0.0 if getattr(self._hud, "muted", False) else float(getattr(self._hud, "_amp_disp", 0.0))
        n = max(6, int(b.width() // 5))
        w = b.width() / n
        t = time.time()
        for i in range(n):
            wave = 0.5 + 0.5 * math.sin(i * 0.9 + t * 6.0) * math.sin(i * 0.37 - t * 2.3)
            h = b.height() * max(0.06, min(1.0, 0.08 + amp * 1.3 * wave))
            p.fillRect(QRectF(b.left() + i * w + 0.5, b.bottom() - h, max(1.0, w - 1.5), h),
                       qcol(C.PRI, 210 if amp > 0.03 else 90))


class FacePanel(Panel):
    TITLE = "VOLTO"

    def __init__(self, telemetry, parent=None):
        super().__init__(telemetry, parent)
        self.who = "nessuno"
        self.setMinimumSize(110, 64)

    def right_text(self):
        return self.who

    def paint_body(self, p, b):
        d = min(b.width(), b.height()) - 2
        c = b.center()
        p.setBrush(Qt.BrushStyle.NoBrush)
        for k in (1.0, 0.66, 0.33):
            p.setPen(QPen(qcol(C.PRI, 70), 1.0))
            p.drawEllipse(c, d / 2 * k, d / 2 * k)
        p.setPen(QPen(qcol(C.PRI, 50), 1.0))
        p.drawLine(QPointF(c.x() - d / 2, c.y()), QPointF(c.x() + d / 2, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - d / 2), QPointF(c.x(), c.y() + d / 2))
        a = (time.time() * 90.0) % 360.0
        path = QPainterPath()
        path.moveTo(c)
        path.arcTo(QRectF(c.x() - d / 2, c.y() - d / 2, d, d), -a, 40)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qcol(C.GREEN, 70))
        p.drawPath(path)


class MiniPlayerPanel(Panel):
    """The audio player on the main screen, between VOCE and VOLTO: title,
    progress and the transport buttons. It drives the same player window as the
    voice tool, which it reaches through `provider` (set by the main window)."""

    TITLE = "PLAYER"

    def __init__(self, telemetry, parent=None):
        super().__init__(telemetry, parent)
        self.provider = None  # callable -> AudioPlayerWindow (created on demand)
        self.setMinimumSize(200, 64)
        self._bar = QRectF()
        self._btns = {}
        for key, text, tip in (("prev", "⏮", "Precedente"), ("play", "▶", "Play / pausa"),
                               ("next", "⏭", "Successivo"), ("open", "♪", "Apri il player")):
            b = QPushButton(text, self)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedSize(28, 20)
            b.setStyleSheet(
                f"QPushButton{{background:transparent;color:{C.TEXT};border:1px solid {qcol(C.PRI, 90).name()};"
                f"border-radius:4px;padding:0;font-size:11px;}}QPushButton:hover{{border-color:{C.PRI};}}")
            b.clicked.connect(lambda _=False, k=key: self._do(k))
            self._btns[key] = b

    @staticmethod
    def _state() -> dict:
        try:
            from gui.app.audio_player import STATE
            return STATE
        except Exception:
            return {"title": "", "playing": False, "count": 0, "pos": 0, "dur": 0}

    def right_text(self):
        st = self._state()
        return "in riproduzione" if st["playing"] else ("pausa" if st["title"] else "fermo")

    def _do(self, key: str) -> None:
        win = self.provider() if self.provider else None
        if win is None:
            return
        if key == "open" or (key == "play" and not win.playlist.items):
            win.show()
            win.raise_()
        elif key == "play":
            win.toggle()
        elif key == "next":
            win.next()
        elif key == "prev":
            win.previous()
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        y = self.height() - 28
        x = 10
        for key in ("prev", "play", "next"):
            self._btns[key].move(x, y)
            x += 32
        self._btns["open"].move(self.width() - 38, y)

    def mousePressEvent(self, e):
        st = self._state()
        if self._bar.contains(QPointF(e.position())) and st["dur"] > 0:
            win = self.provider() if self.provider else None
            if win is not None:
                frac = (e.position().x() - self._bar.left()) / max(1.0, self._bar.width())
                win.media.setPosition(int(max(0.0, min(1.0, frac)) * st["dur"]))
        super().mousePressEvent(e)

    def paint_body(self, p, b):
        st = self._state()
        p.setPen(qcol(C.TEXT, 235))
        p.setFont(_font(8.5, True))
        title = st["title"] or "Nessun brano — premi ♪ o chiedi a MIA"
        title = QFontMetrics(p.font()).elidedText(title, Qt.TextElideMode.ElideRight, int(b.width()))
        p.drawText(QRectF(b.left(), b.top() - 2, b.width(), 16), Qt.AlignmentFlag.AlignVCenter, title)
        self._bar = QRectF(b.left(), b.top() + 17, b.width(), 5)
        p.fillRect(self._bar, qcol(C.PRI, 45))
        if st["dur"] > 0:
            frac = max(0.0, min(1.0, st["pos"] / st["dur"]))
            p.fillRect(QRectF(self._bar.left(), self._bar.top(), self._bar.width() * frac, self._bar.height()),
                       qcol(C.PRI, 220))
        self._btns["play"].setText("⏸" if st["playing"] else "▶")


class TopTile(QWidget):
    """The slim strip on top: uptime, the OS title and the engine."""

    def __init__(self, telemetry: Telemetry, kind: str, parent=None):
        super().__init__(parent)
        self.t, self.kind = telemetry, kind
        self.engine = "Gemini Live"
        self.user = ""
        self.setMinimumHeight(48)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.fillRect(r, qcol(C.PANEL, 175))
        p.setPen(QPen(qcol(C.PRI, 85), 1.0))
        p.drawRect(r)
        if self.kind == "uptime":
            p.setPen(qcol(C.TEXT, 240))
            p.setFont(_font(9, True, mono=False))
            p.drawText(QRectF(r.left() + 12, r.top() + 5, r.width() - 20, 20), Qt.AlignmentFlag.AlignVCenter,
                       fmt_date_it())
            p.setFont(_font(7.5))
            p.setPen(qcol(C.TEXT, 160))
            p.drawText(QRectF(r.left() + 12, r.top() + 24, r.width() - 20, 18), Qt.AlignmentFlag.AlignVCenter,
                       f"attiva da {fmt_uptime(self.t.uptime)}")
        elif self.kind == "title":
            f = _font(15, True, mono=False)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 4)
            p.setFont(f)
            p.setPen(qcol(C.PRI, 245))
            p.drawText(QRectF(r.left(), r.top() + 2, r.width(), 28), Qt.AlignmentFlag.AlignCenter, "MIA OS")
            p.setFont(_font(7))
            p.setPen(qcol(C.TEXT, 150))
            sub = "v1.0" + (f" · {self.user}" if self.user else "")
            p.drawText(QRectF(r.left(), r.top() + 28, r.width(), 16), Qt.AlignmentFlag.AlignCenter, sub)
        else:
            p.setFont(_font(7, True))
            p.setPen(qcol(C.TEXT, 150))
            p.drawText(QRectF(r.left() + 12, r.top() + 5, r.width() - 20, 16), Qt.AlignmentFlag.AlignVCenter, "MOTORI")
            p.setBrush(qcol(C.GREEN))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(r.left() + 16, r.top() + 31), 4, 4)
            p.setPen(qcol(C.TEXT, 240))
            p.setFont(_font(8.5, mono=False))
            p.drawText(QRectF(r.left() + 26, r.top() + 22, r.width() - 32, 18), Qt.AlignmentFlag.AlignVCenter, self.engine)


# ═════════════════════════════════════════════════════════════════════════════
#  The container
# ═════════════════════════════════════════════════════════════════════════════
class MiaDashboard(QWidget):
    """Wraps the HudCanvas (`hud`) with the panels. Everything the main window
    does with `hud` keeps working because the very same object is used."""

    SIDE_MIN_W = 250
    HIDE_RIGHT_BELOW = 1020
    HIDE_LEFT_BELOW = 720
    HIDE_BOTTOM_BELOW = 600

    def __init__(self, hud: QWidget, user: str = "", parent=None):
        super().__init__(parent)
        self.hud = hud
        self.telemetry = Telemetry()
        self.setObjectName("MiaDashboard")
        # Same floor the plain HUD had: the side columns fold away below their
        # thresholds, so they must not decide how narrow the centre can get.
        self.setMinimumSize(300, 300)

        # top strip
        self.t_uptime = TopTile(self.telemetry, "uptime")
        self.t_title = TopTile(self.telemetry, "title")
        self.t_engine = TopTile(self.telemetry, "engine")
        self.t_title.user = user
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(self.t_uptime, 3)
        top.addWidget(self.t_title, 3)
        top.addWidget(self.t_engine, 2)

        # left column
        self.cpu = CpuPanel(self.telemetry)
        self.mem = MemoryPanel(self.telemetry)
        self.disks = DisksPanel(self.telemetry)
        self.net = NetPanel(self.telemetry)
        self.left = QWidget()
        lv = QVBoxLayout(self.left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(6)
        for panel in (self.cpu, self.mem, self.disks, self.net):
            lv.addWidget(panel, 1)

        # right column
        self.weather = WeatherPanel(self.telemetry)
        self.activity = ActivityPanel(self.telemetry, hud)
        self.procs = ProcPanel(self.telemetry)
        self.learning = LearningPanel(self.telemetry)
        self.right = QWidget()
        rv = QVBoxLayout(self.right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)
        rv.addWidget(self.weather, 3)
        rv.addWidget(self.activity, 3)
        rv.addWidget(self.procs, 3)
        rv.addWidget(self.learning, 3)

        # centre: the core, with voice and face under it
        self.voice = VoicePanel(self.telemetry, hud)
        self.face = FacePanel(self.telemetry)
        self.bottom = QWidget()
        bl = QHBoxLayout(self.bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(6)
        self.player = MiniPlayerPanel(self.telemetry)
        self.player.setFixedHeight(84)
        bl.addWidget(self.voice, 0)
        bl.addWidget(self.player, 1)
        bl.addWidget(self.face, 0)
        self.voice.setFixedSize(150, 84)
        self.face.setFixedSize(150, 84)
        self.centre = QWidget()
        cv = QVBoxLayout(self.centre)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(6)
        hud.setParent(self.centre)
        cv.addWidget(hud, 1)
        cv.addWidget(self.bottom, 0)

        body = QHBoxLayout()
        body.setSpacing(6)
        body.addWidget(self.left, 22)
        body.addWidget(self.centre, 56)
        body.addWidget(self.right, 22)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)
        root.addLayout(top)
        root.addLayout(body, 1)

        self._panels = [self.cpu, self.mem, self.disks, self.net, self.weather, self.activity,
                        self.procs, self.learning, self.voice, self.face, self.player,
                        self.t_uptime, self.t_title, self.t_engine]
        self._load_settings()
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()
        self._anim = QTimer(self)  # faster, only for the small live widgets
        self._anim.setInterval(80)
        self._anim.timeout.connect(self._animate)
        self._anim.start()

    # -- settings
    def _load_settings(self) -> None:
        try:
            from memory.config_manager import get_dashboard_city, get_providers

            self.weather.set_city(get_dashboard_city())
            self.t_engine.engine = engine_label(get_providers())
        except Exception:
            pass

    # -- feeding
    def push_log(self, text: str) -> None:
        self.activity.push(text)

    def _tick(self) -> None:
        if not self.isVisible():
            return
        self.telemetry.tick()
        for w in self._panels:
            if w.isVisible():
                w.update()

    def _animate(self) -> None:
        if not self.isVisible():
            return
        for w in (self.voice, self.face, self.learning, self.player):
            if w.isVisible():
                w.update()

    # -- responsive
    def resizeEvent(self, e):
        super().resizeEvent(e)
        w, h = self.width(), self.height()
        self.right.setVisible(w >= self.HIDE_RIGHT_BELOW)
        self.left.setVisible(w >= self.HIDE_LEFT_BELOW)
        self.bottom.setVisible(h >= self.HIDE_BOTTOM_BELOW)
        self.player.setVisible(self.centre.width() >= 540)
        self.t_uptime.setVisible(w >= 560)
        self.t_engine.setVisible(w >= 560)
