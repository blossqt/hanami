"""Colours for Hanami's window, following Windows' light or dark mode.

They are the suite's, from suitetheme.py - the shared file kept in step by
tests/check_copies.py - and Hanami adds none of its own. An app that needs
more colours subclasses Colors here, as Keytap and Dropshift do.
"""

from pathlib import Path

from PySide6.QtGui import QColor

from .suitetheme import *  # noqa: F401,F403 - the suite's look, used as theme.<name>

BLOSSOM = str(Path(__file__).with_name('blossom.bloom'))     # the windows' flower (build/blossoms)


def soft_text() -> QColor:
    """The quieter words of the home page: dim, or on glass, where the flower and whatever is behind
    the window show through under them, nearly the text's own colour."""
    c = colors()
    if not glass_on():
        return QColor(c.dim)
    return QColor('#d6d5de') if is_dark() else QColor('#24242b')


def running_ink() -> str:
    """'Running' on the home page: green, deeper or paler on glass for the same reason."""
    if glass_on():
        return '#a5ecc8' if is_dark() else '#083a25'
    return '#89dcb2' if is_dark() else '#216e4d'


def glass_buttons() -> str:
    """Style sheet for the plain buttons of Hanami's window, over the suite's solid ones: see-through
    on glass (the user's wish, 2026-12-28). The main action of a page keeps its solid pink."""
    if not glass_on():
        return ''
    face, over, down = ('rgba(255,255,255,30)', 'rgba(255,205,220,46)', 'rgba(255,170,200,70)') if is_dark() else \
        ('rgba(255,255,255,96)', 'rgba(255,228,237,140)', 'rgba(246,201,216,190)')
    return f"""
        QPushButton {{ background: {face}; }}
        QPushButton:hover {{ background: {over}; }}
        QPushButton:pressed {{ background: {down}; }}
        QPushButton:checked {{ background: {ACCENT}; }}
        QPushButton:disabled {{ background: {css(colors().chip)}; }}
    """
