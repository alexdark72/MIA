"""
Italiano ovunque: traduce i testi dell'interfaccia anche dove il codice li scrive
direttamente in inglese.

COME FUNZIONA
    1. I metodi che impostano un testo (setText, setToolTip, setPlaceholderText,
       setWindowTitle, addItem, setTabText, ...) passano da `tr_text()`: se il testo
       e' nel dizionario (o e' un testo dinamico noto, come "Updated 11:23") viene
       sostituito, altrimenti resta com'e'.
    2. Quando un widget viene mostrato, i testi con cui e' stato creato nel
       costruttore (che non passa dai setter) sono tradotti una volta.

PERCHE' E' SICURO
    Un testo sconosciuto non viene mai modificato e ogni errore e' ignorato: al
    peggio compare l'inglese, mai un'eccezione.
    Attivo solo per la lingua italiana.
"""

from __future__ import annotations

_installed = False
_cache: dict[str, str] = {}


def tr_text(text):
    if not isinstance(text, str) or not text.strip():
        return text
    hit = _cache.get(text)
    if hit is not None:
        return hit
    try:
        from memory.translations import _TRANSLATIONS
        from memory.translations_it_extra import EXTRA, translate_dynamic

        base = _TRANSLATIONS.get("it", {})
        out = base.get(text) or EXTRA.get(text)
        if out is None:
            stripped = text.strip()
            core = base.get(stripped) or EXTRA.get(stripped)
            out = text.replace(stripped, core) if core else translate_dynamic(text)
        if len(_cache) < 4000:
            _cache[text] = out
        return out
    except Exception:
        return text


def _wrap(cls, name, positions=(0,), items=False):
    original = getattr(cls, name, None)
    if original is None or getattr(original, "_it_wrapped", False):
        return

    def wrapper(self, *args, **kw):
        try:
            args = list(args)
            for p in positions:
                if p < len(args) and isinstance(args[p], str):
                    args[p] = tr_text(args[p])
                elif p < len(args) and items and isinstance(args[p], (list, tuple)):
                    args[p] = [tr_text(a) if isinstance(a, str) else a for a in args[p]]
        except Exception:
            pass
        return original(self, *args, **kw)

    wrapper._it_wrapped = True
    wrapper.__name__ = name
    try:
        setattr(cls, name, wrapper)
    except Exception:
        pass


def _retranslate_widget(w) -> None:
    from PyQt6.QtGui import QAction
    from PyQt6.QtWidgets import (QAbstractButton, QComboBox, QGroupBox, QLabel,
                                 QLineEdit, QTabBar, QTabWidget)

    def fix(get, put):
        try:
            cur = get()
            new = tr_text(cur)
            if new != cur:
                put(new)
        except Exception:
            pass

    if isinstance(w, QLabel) and w.textFormat() != 3:  # 3 = AutoText... plain/rich both fine
        pass
    if isinstance(w, (QLabel, QAbstractButton)):
        fix(w.text, w.setText)
    if isinstance(w, QGroupBox):
        fix(w.title, w.setTitle)
    if isinstance(w, QLineEdit):
        fix(w.placeholderText, w.setPlaceholderText)
    fix(w.toolTip, w.setToolTip)
    fix(w.windowTitle, w.setWindowTitle)
    if isinstance(w, QComboBox):
        for i in range(w.count()):
            fix(lambda i=i: w.itemText(i), lambda t, i=i: w.setItemText(i, t))
    if isinstance(w, (QTabBar, QTabWidget)):
        for i in range(w.count()):
            fix(lambda i=i: w.tabText(i), lambda t, i=i: w.setTabText(i, t))
    for act in w.actions():
        if isinstance(act, QAction):
            fix(act.text, act.setText)
            fix(act.toolTip, act.setToolTip)


def retranslate_tree(root) -> None:
    from PyQt6.QtWidgets import QWidget

    _retranslate_widget(root)
    for child in root.findChildren(QWidget):
        _retranslate_widget(child)


def install(app) -> None:
    """Attiva la traduzione italiana globale (una sola volta)."""
    global _installed
    if _installed:
        return
    _installed = True
    from PyQt6.QtCore import QEvent, QObject
    from PyQt6.QtGui import QAction
    from PyQt6.QtWidgets import (QAbstractButton, QComboBox, QGroupBox, QLabel,
                                 QLineEdit, QMenu, QPlainTextEdit, QTabBar,
                                 QTabWidget, QTextEdit, QWidget)

    _wrap(QLabel, "setText")
    _wrap(QAbstractButton, "setText")
    _wrap(QWidget, "setToolTip")
    _wrap(QWidget, "setWindowTitle")
    _wrap(QLineEdit, "setPlaceholderText")
    _wrap(QTextEdit, "setPlaceholderText")
    _wrap(QPlainTextEdit, "setPlaceholderText")
    _wrap(QGroupBox, "setTitle")
    _wrap(QComboBox, "addItem", (0, 1) if False else (0,))
    _wrap(QComboBox, "addItems", (0,), items=True)
    _wrap(QComboBox, "insertItem", (1,))
    _wrap(QComboBox, "setItemText", (1,))
    _wrap(QTabWidget, "addTab", (1,))
    _wrap(QTabWidget, "insertTab", (2,))
    _wrap(QTabWidget, "setTabText", (1,))
    _wrap(QTabBar, "addTab", (0,))
    _wrap(QTabBar, "setTabText", (1,))
    _wrap(QAction, "setText")
    _wrap(QAction, "setToolTip")
    _wrap(QMenu, "setTitle")

    class _Filter(QObject):
        def eventFilter(self, obj, ev):  # noqa: N802
            try:
                if ev.type() == QEvent.Type.Show and isinstance(obj, QWidget):
                    _retranslate_widget(obj)
            except Exception:
                pass
            return False

    app._it_filter = _Filter(app)
    app.installEventFilter(app._it_filter)
