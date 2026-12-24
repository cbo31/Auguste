"""capture, annotate, run_job, run_python and undo."""

from __future__ import annotations

import base64
import contextlib
import io
import os
import tempfile

import hou

from auguste_houdini.reads import network_check

MAX_OUTPUT = 4000  # characters of run_python output returned to the model


def capture(target: str = "viewport", path: str | None = None, frame: float | None = None) -> dict:
    """Screenshot of the viewport or of the network editor, as a base64 JPEG."""
    if not hou.isUIAvailable():
        return {"ok": False, "error": "no UI: capture needs an interactive Houdini session"}
    if frame is not None:
        hou.setFrame(frame)
    node = hou.node(path) if path else None
    file_path = os.path.join(tempfile.gettempdir(), "auguste_capture.jpg")
    if target == "network":
        _capture_network(node, file_path)
    else:
        _capture_viewport(node, file_path)
    with open(file_path, "rb") as handle:
        data = base64.standard_b64encode(handle.read()).decode("ascii")
    return {"ok": True, "image": {"media_type": "image/jpeg", "data": data}}


def _capture_viewport(node: hou.Node | None, file_path: str) -> None:
    viewer = hou.ui.paneTabOfType(hou.paneTabType.SceneViewer)
    if viewer is None:
        raise hou.OperationFailed("no scene viewer pane is open")
    if node is not None:
        viewer.setPwd(node if node.isNetwork() else node.parent())
    viewport = viewer.curViewport()
    viewport.frameAll()
    settings = viewer.flipbookSettings().stash()
    frame = int(hou.frame())
    settings.frameRange((frame, frame))
    settings.outputToMPlay(False)
    settings.output(file_path)
    settings.resolution((960, 540))
    viewer.flipbook(viewport, settings)


def _capture_network(node: hou.Node | None, file_path: str) -> None:
    """Grab the screen area of the network editor pane."""
    from hutil.Qt import QtWidgets  # noqa: PLC0415 - only available with a UI

    editor = hou.ui.paneTabOfType(hou.paneTabType.NetworkEditor)
    if editor is None:
        raise hou.OperationFailed("no network editor pane is open")
    if node is not None:
        editor.cd(node.path() if node.isNetwork() else node.parent().path())
    bounds = editor.qtScreenGeometry()
    screen = QtWidgets.QApplication.primaryScreen()
    pixmap = screen.grabWindow(0, bounds.x(), bounds.y(), bounds.width(), bounds.height())
    pixmap.save(file_path, "JPG", 80)


def annotate(
    parent: str,
    boxes: list[dict] | None = None,
    notes: list[dict] | None = None,
    colors: dict | None = None,
    comments: dict | None = None,
    layout: bool = False,
) -> dict:
    """Network boxes, sticky notes, node colors and comments, as one undo step."""
    network = hou.node(parent)
    if network is None:
        return {"ok": False, "errors": [f"{parent} does not exist"]}
    errors: list[str] = []
    with hou.undos.group("Auguste: annotate"):
        if layout:
            network.layoutChildren()
        for name, color in (colors or {}).items():
            _on_node(network, name, errors, lambda node, c=color: node.setColor(hou.Color(c)))
        for name, text in (comments or {}).items():
            _on_node(network, name, errors, lambda node, t=text: _set_comment(node, t))
        for box_spec in boxes or []:
            _make_box(network, box_spec, errors)
        for note_spec in notes or []:
            _make_note(network, note_spec)
    done = {"boxes": len(boxes or []), "notes": len(notes or []), "colors": len(colors or {})}
    return {"ok": not errors, **done, **({"errors": errors} if errors else {})}


def _on_node(network: hou.Node, name: str, errors: list, action) -> None:
    node = network.node(name)
    if node is None:
        errors.append(f"no node '{name}' in {network.path()}")
    else:
        action(node)


def _set_comment(node: hou.Node, text: str) -> None:
    node.setComment(text)
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def _make_box(network: hou.Node, spec: dict, errors: list) -> None:
    box = network.createNetworkBox()
    box.setComment(spec.get("label", ""))
    for name in spec.get("nodes") or []:
        _on_node(network, name, errors, box.addItem)
    if spec.get("color"):
        box.setColor(hou.Color(spec["color"]))
    box.fitAroundContents()


def _make_note(network: hou.Node, spec: dict) -> None:
    note = network.createStickyNote()
    note.setText(spec.get("text", ""))
    anchor = network.node(spec.get("near") or "")
    if anchor is not None:
        note.setPosition(anchor.position() + hou.Vector2(3.0, 0.0))


def run_job(kind: str, node: str | None = None, frames: list[int] | None = None) -> dict:
    """Long jobs: cache a sim, render frames, cook TOPs, save the hip. Blocks until done."""
    if kind == "save":
        hou.hipFile.save()
        return {"ok": True, "saved": hou.hipFile.path()}
    target = hou.node(node or "")
    if target is None:
        return {"ok": False, "error": f"node {node} does not exist"}
    frame_range = tuple(frames) if frames else ()
    try:
        if kind == "cook_tops":
            target.cookWorkItems(block=True)
        elif hasattr(target, "render"):
            target.render(frame_range=frame_range, verbose=False)
        elif target.parm("execute") is not None:  # filecache and similar wrappers
            target.parm("execute").pressButton()
        else:
            return {"ok": False, "error": f"{node} has nothing to {kind}: expected a ROP, a cache node or a TOP node"}
    except hou.Error as error:
        return {"ok": False, "error": " ".join(error.instanceMessage().split())[:300]}
    return {"ok": True, "kind": kind, "node": target.path(), **network_check([target], cook=False)}


def run_python(code: str, reason: str = "") -> dict:
    """Run Python with `hou` available. Set a variable named `result` to return a value."""
    scope: dict = {"hou": hou}
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), hou.undos.group("Auguste: run python"):
            exec(code, scope)  # noqa: S102 - the user approved this exact code
    except Exception as error:  # noqa: BLE001 - any failure goes back to the model
        return {"ok": False, "error": f"{type(error).__name__}: {error}"[:500], "output": output.getvalue()[-500:]}
    answer: dict = {"ok": True}
    if output.getvalue():
        answer["output"] = output.getvalue()[:MAX_OUTPUT]
    if "result" in scope:
        answer["result"] = repr(scope["result"])[:MAX_OUTPUT]
    return answer


def undo(steps: int = 1) -> dict:
    """Undo the last steps; each Auguste tool call is one step."""
    undone = 0
    for _ in range(max(1, int(steps))):
        if not hou.undos.undoLabels():
            break
        hou.undos.performUndo()
        undone += 1
    return {"ok": undone > 0, "undone": undone}
