"""Arrange one Herdr tab in rows of equal-sized panes."""

import importlib.util
import json
from pathlib import Path
import sys
import time
from uuid import NAMESPACE_URL, uuid5


MAX_COLUMNS = 8


def pane_nodes(node):
    if node.get("hidden"):
        raise ValueError("A grid needs visible panes.")
    if node["type"] == "block" and {"terminal", "mod"} & node["content"].keys():
        yield node
        return
    if node["type"] not in ("row", "column") or node.get("floating"):
        raise ValueError("This tab contains a group that cannot be arranged in a grid.")
    for child in node["children"]:
        yield from pane_nodes(child)


def grid_root(root, panes):
    # Each blank slot occupies the same space and gap as a pane. Empty rows
    # do not create a terminal or a focus target.
    cells = [{**pane, "size": {"weight": 1}} for pane in panes]
    columns = 4 if len(cells) < MAX_COLUMNS else MAX_COLUMNS
    if len(cells) <= columns:
        return {**root, "type": "row", "children": cells}

    def grid_node(name, children):
        ident = uuid5(NAMESPACE_URL, f"herdr-pane-grid/{root['id']}/{name}").hex
        return {"id": f"grid-{ident}", "type": "row", "children": children, "size": {"weight": 1}}

    rows = []
    for start in range(0, len(cells), columns):
        row = cells[start:start + columns]
        row.extend(grid_node(f"space-{i}", []) for i in range(len(row), columns))
        rows.append(grid_node(f"row-{start // columns}", row))
    return {**root, "type": "column", "children": rows}


def arrange_grid(document, request):
    prefix = f"{request['machine']}/" if request.get("machine") else ""
    space_id = request["space"].removeprefix(prefix)
    tab_id = request["tab"].removeprefix(prefix)
    space = next((space for space in document["spaces"] if space["id"] == space_id), None)
    tab = next((tab for tab in space["tabs"] if tab["id"] == tab_id), None) if space else None
    if tab is None:
        return "retry"

    root = tab["root"]
    display = list(pane_nodes(root))
    panes = {pane["id"]: pane for pane in display}
    expected = {ident.removeprefix(prefix) for ident in request["panes"]}
    # Herdr publishes the new pane before saving its document. Never tile a
    # version that has not seen the same panes yet.
    if panes.keys() != expected:
        return "retry"
    if len(display) < 2:
        return "ok"

    appended = dict.fromkeys(ident.removeprefix(prefix) for ident in request["append"])
    ordered = [pane for pane in display if pane["id"] not in appended]
    ordered.extend(panes[ident] for ident in appended if ident in panes)
    grid = grid_root(root, ordered)
    if grid == root:
        return "ok"
    tab["root"] = grid
    return "changed"


def apply_grid(request):
    # Use the same framed core connection as pane moves and clipboard input.
    spec = importlib.util.spec_from_file_location("terminal_input", Path(__file__).with_name("terminal_input.py"))
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    conn = client.Conn()
    try:
        deadline = time.time() + 10
        params = {"name": "herdr-app", "on": request.get("machine")}
        snapshot = conn.call("doc.get", params, deadline)
        document = snapshot["value"]
        if not isinstance(document, dict) or not isinstance(document.get("spaces"), list):
            return "retry"
        state = arrange_grid(document, request)
        if state != "changed":
            return state
        try:
            conn.call("doc.set", {**params, "version": snapshot["version"], "value": document}, deadline)
        except RuntimeError:
            # A competing writer won. Wait for Herdr to publish its latest
            # panes before trying to arrange them again.
            if conn.call("doc.get", params, deadline)["version"] != snapshot["version"]:
                return "retry"
            raise
        return "ok"
    finally:
        conn.p.stdin.close()


if __name__ == "__main__":
    try:
        print(apply_grid(json.loads(sys.argv[1])))
    except (KeyError, ValueError, RuntimeError, OSError) as error:
        sys.exit(str(error))
