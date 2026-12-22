"""Arrange one Herdr tab in equal-width columns, filling any short last row."""

import importlib.util
import json
from pathlib import Path
import sys
import time
from uuid import NAMESPACE_URL, uuid5


FIRST_ROW_COLUMNS = 4
MAX_COLUMNS = 8
GRID_ORDER = "herdr_layouts_grid_order"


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


def grid_rows(cells):
    if len(cells) <= FIRST_ROW_COLUMNS:
        return [cells]

    # Fill the first 4-column grid, then add each new column top to bottom.
    upper = cells[:FIRST_ROW_COLUMNS] + cells[2 * FIRST_ROW_COLUMNS:2 * MAX_COLUMNS:2]
    lower = cells[FIRST_ROW_COLUMNS:2 * FIRST_ROW_COLUMNS] + cells[2 * FIRST_ROW_COLUMNS + 1:2 * MAX_COLUMNS:2]
    return [upper, lower] + [
        cells[start:start + MAX_COLUMNS] for start in range(2 * MAX_COLUMNS, len(cells), MAX_COLUMNS)
    ]


def grid_root(root, panes):
    cells = [{**pane, "size": {"weight": 1}} for pane in panes]
    groups = grid_rows(cells)
    if len(groups) == 1:
        return {**root, "type": "row", "children": cells}

    def grid_node(name, axis, children, weight=1):
        ident = uuid5(NAMESPACE_URL, f"herdr-pane-grid/{root['id']}/{name}").hex
        return {"id": f"grid-{ident}", "type": axis, "children": children, "size": {"weight": weight}}

    if len(groups[-1]) < len(groups[-2]):
        # Split the first columns across the last two rows. The remaining
        # panes span both rows, so the grid never contains blank slots.
        upper, lower = groups[-2:]
        band = [
            grid_node(f"last-column-{index}", "column", [pane, lower[index]])
            if index < len(lower) else pane
            for index, pane in enumerate(upper)
        ]
        if len(groups) == 2:
            return {**root, "type": "row", "children": band}
        groups = groups[:-2]
        last_band = [grid_node("last-two-rows", "row", band, weight=2)]
    else:
        last_band = []
    rows = [grid_node(f"row-{index}", "row", row) for index, row in enumerate(groups)]
    return {**root, "type": "column", "children": rows + last_band}

def ordered_panes(tab, panes):
    order = tab.get(GRID_ORDER)
    if not isinstance(order, dict):
        return list(panes.values())
    rows, tree = order.get("rows"), order.get("tree")
    if any(not isinstance(ids, list) or not all(isinstance(ident, str) for ident in ids) for ids in (rows, tree)):
        return list(panes.values())
    known = set(rows)
    if len(known) != len(rows) or len(known) != len(tree) or known != set(tree):
        return list(panes.values())

    # Removing a pane can collapse a column, but preserves traversal order.
    # Map the surviving occupants back to their row positions. This also
    # preserves a manual swap when a later addition triggers a grid reflow.
    slots = (ident for ident in tree if ident in panes)
    occupants = (ident for ident in panes if ident in known)
    by_slot = dict(zip(slots, occupants))
    return [panes[by_slot[ident]] for ident in rows if ident in by_slot] + [
        pane for ident, pane in panes.items() if ident not in known
    ]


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
    ordered = ordered_panes(tab, {ident: pane for ident, pane in panes.items() if ident not in appended})
    ordered.extend(panes[ident] for ident in appended if ident in panes)
    grid = grid_root(root, ordered)
    rows = [pane["id"] for pane in ordered]
    tree = [pane["id"] for pane in pane_nodes(grid)]
    order = {"rows": rows, "tree": tree} if rows != tree else None
    if grid == root and order == tab.get(GRID_ORDER):
        return "ok"
    tab["root"] = grid
    if order:
        tab[GRID_ORDER] = order
    else:
        tab.pop(GRID_ORDER, None)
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
