"""Houdini side of Auguste: scene actions and the chat panel."""


def show():
    """Open the Auguste panel (shelf tool entry point)."""
    from auguste_houdini.panel import show as show_panel  # noqa: PLC0415 - Qt only when needed

    return show_panel()
