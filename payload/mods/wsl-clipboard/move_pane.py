"""Move existing panes and tabs within one Herdr layout document."""

import importlib.util
import json
from pathlib import Path
import sys
import time
from uuid import uuid4


SPLITS = ("row", "column")


def pane_path(node, pane_id):
    if node["type"] == "block" and node["id"] == pane_id:
        if "terminal" in node["content"] or "mod" in node["content"]:
            return [node]
    for child in node.get("children", ()):
        path = pane_path(child, pane_id)
        if path:
            return [node, *path]
    return None


def set_size(node, size):
    if size is None:
        node.pop("size", None)
    else:
        node["size"] = size


def weight(node):
    return (node.get("size") or {"weight": 1}).get("weight")


def remove_pane(tab, path):
    removed = path[-1]
    child = removed
    replacement = None
    for parent in reversed(path[:-1]):
        children = parent["children"]
        index = next(i for i, node in enumerate(children) if node is child)
        if replacement is None:
            children.pop(index)
            if parent["type"] in SPLITS and children:
                neighbor = children[max(0, index - 1)]
                if weight(neighbor) is not None and weight(child) is not None:
                    set_size(neighbor, {"weight": weight(neighbor) + weight(child)})
            if parent.get("active") == child["id"]:
                parent["active"] = children[min(index, len(children) - 1)]["id"] if children else None
        else:
            children[index] = replacement
            if parent.get("active") == child["id"]:
                parent["active"] = replacement["id"]
        replacement = parent if children else None
        if parent is not path[0] and parent["type"] in SPLITS and len(children) == 1:
            replacement = children[0]
            set_size(replacement, parent.get("size"))
        child = parent
    tab["root"] = replacement
    return removed


def split_right(tab, path, pane):
    target = path[-1]
    parent = path[-2] if len(path) > 1 else None
    set_size(pane, None)
    if parent is not None and parent["type"] == "row":
        share = weight(target)
        if share is not None:
            set_size(target, {"weight": share / 2})
        set_size(pane, {"weight": (1 if share is None else share) / 2})
        children = parent["children"]
        index = next(i for i, node in enumerate(children) if node is target)
        children.insert(index + 1, pane)
        return

    wrapper = {"id": "s-" + uuid4().hex, "type": "row", "children": [target, pane]}
    set_size(wrapper, target.get("size"))
    set_size(target, None)
    if parent is None:
        tab["root"] = wrapper
    else:
        children = parent["children"]
        index = next(i for i, node in enumerate(children) if node is target)
        children[index] = wrapper
        if parent.get("active") == target["id"]:
            parent["active"] = wrapper["id"]


def move_pane(document, request):
    machine = request.get("machine")

    def local(key):
        identifier = request[key]
        return identifier.removeprefix(f"{machine}/") if machine else identifier

    space = next((s for s in document["spaces"] if s["id"] == local("space")), None)
    if space is None:
        raise ValueError("The source space is no longer available.")
    tabs = space["tabs"]
    source = next((t for t in tabs if t["id"] == local("source")), None)
    if source is None:
        raise ValueError("The source tab is no longer available.")

    if request.get("destinationSpace"):
        destination_space = next(
            (s for s in document["spaces"] if s["id"] == local("destinationSpace")), None,
        )
        if destination_space is None or destination_space is space:
            raise ValueError("Choose a different space on the same machine.")
        destination_tabs = destination_space["tabs"]
        if not request.get("pane"):
            tabs.remove(source)
            destination_tabs.append(source)
            return
    else:
        destination = next((t for t in tabs if t["id"] == local("destination")), None)
        if destination is None or source is destination:
            raise ValueError("Choose a different tab in the same space.")

    pane_id = local("pane")
    source_path = pane_path(source["root"], pane_id)
    if not source_path:
        raise ValueError("The pane is no longer in the source tab.")
    movable = next((node["movable"] for node in reversed(source_path) if "movable" in node), True)
    if not movable:
        raise ValueError("The layout has disabled moving this pane.")

    if request.get("destinationSpace"):
        if all(len(parent["children"]) == 1 for parent in source_path[:-1]):
            tabs.remove(source)
            destination_tabs.append(source)
        else:
            pane = remove_pane(source, source_path)
            set_size(pane, None)
            tab_id = "tb" + uuid4().hex
            destination_tabs.append({
                "id": tab_id, "name": pane.get("title") or "",
                "root": {"id": tab_id, "type": "row", "children": [pane]},
            })
        return

    if pane_path(destination["root"], pane_id):
        raise ValueError("The destination already contains this pane.")
    target_path = pane_path(destination["root"], local("beside")) if request.get("beside") else None
    if not target_path:
        raise ValueError("The destination pane is no longer available.")

    pane = remove_pane(source, source_path)
    if source["root"] is None:
        tabs.remove(source)
    split_right(destination, target_path, pane)


def main(request):
    # Use the bundled clipboard mod's client for the same hc installation and
    # framed protocol. This operation only uses the document RPCs.
    client_path = Path(__file__).with_name("terminal_input.py")
    spec = importlib.util.spec_from_file_location("terminal_input", client_path)
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    conn = client.Conn()
    try:
        deadline = time.time() + 10
        params = {"name": "herdr-app", "on": request.get("machine")}
        snapshot = conn.call("doc.get", params, deadline)
        document = snapshot["value"]
        if not isinstance(document, dict) or not isinstance(document.get("spaces"), list):
            raise ValueError("The Herdr layout is unavailable.")
        move_pane(document, request)
        conn.call("doc.set", {**params, "version": snapshot["version"], "value": document}, deadline)
    finally:
        conn.p.stdin.close()


if __name__ == "__main__":
    try:
        main(json.loads(sys.argv[1]))
    except (KeyError, ValueError, RuntimeError, OSError, TimeoutError) as error:
        sys.exit(str(error))
