import copy
import importlib.util
from pathlib import Path
import unittest


source = Path(__file__).resolve().parents[1] / "payload/mods/wsl-clipboard/pane_grid.py"
spec = importlib.util.spec_from_file_location("pane_grid", source)
grid = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grid)


def pane(number):
    return {
        "id": f"p{number}", "type": "block", "content": {"terminal": f"t{number}"},
        "title": f"Pane {number}", "size": {"weight": number},
    }


def split(id, kind, children):
    return {"id": id, "type": kind, "children": children}


def tab_with_children(children):
    return {"id": "tab", "root": split("tab", "column", children)}


def arrange(tab, expected, append=(), machine=None):
    prefix = f"{machine}/" if machine else ""
    request = {
        "machine": machine, "space": prefix + "space", "tab": prefix + "tab",
        "panes": [prefix + ident for ident in expected],
        "append": [prefix + ident for ident in append],
    }
    return grid.arrange_grid({"spaces": [{"id": "space", "tabs": [tab]}]}, request)


class PaneGridTests(unittest.TestCase):
    def test_four_column_and_eight_column_breakpoints(self):
        for count, row_lengths in [(4, [4]), (5, [4, 1]), (7, [4, 3]), (8, [8]), (9, [8, 1]), (17, [8, 8, 1])]:
            with self.subTest(count=count):
                panes = [pane(index) for index in range(1, count + 1)]
                root = grid.grid_root(split("tab", "row", []), panes)
                rows = root["children"] if len(row_lengths) > 1 else [root]
                self.assertEqual([len(row["children"]) for row in rows], [max(row_lengths)] * len(rows))
                self.assertEqual([len(list(grid.pane_nodes(row))) for row in rows], row_lengths)
                self.assertEqual([node["id"] for node in grid.pane_nodes(root)], [node["id"] for node in panes])

    def test_existing_uneven_splits_become_one_equal_row(self):
        tab = tab_with_children([pane(1), split("split", "row", [pane(2), pane(3)])])
        self.assertEqual(arrange(tab, ["p1", "p2", "p3"]), "changed")
        self.assertEqual(tab["root"]["type"], "row")
        for index, cell in enumerate(tab["root"]["children"], 1):
            self.assertEqual(cell, {**pane(index), "size": {"weight": 1}})
        self.assertEqual(arrange(tab, ["p1", "p2", "p3"]), "ok")

    def test_ninth_pane_appends_to_a_new_row_even_if_split_in_the_middle(self):
        tab = tab_with_children([pane(1), pane(9), *map(pane, range(2, 9))])
        ids = [f"p{i}" for i in range(1, 10)]
        self.assertEqual(arrange(tab, ids, ["p9"]), "changed")
        rows = tab["root"]["children"]
        self.assertEqual(tab["root"]["type"], "column")
        self.assertEqual([row["size"] for row in rows], [{"weight": 1}, {"weight": 1}])
        self.assertEqual([len(row["children"]) for row in rows], [8, 8])
        self.assertEqual(rows[1]["children"][0]["id"], "p9")
        self.assertTrue(all(cell["children"] == [] for cell in rows[1]["children"][1:]))
        self.assertEqual([cell["id"] for cell in grid.pane_nodes(tab["root"])], ids)
        self.assertEqual(arrange(tab, ids), "ok")

    def test_removing_a_pane_fills_the_preceding_row(self):
        tab = tab_with_children(list(map(pane, range(1, 10))))
        arrange(tab, [f"p{i}" for i in range(1, 10)])
        tab["root"]["children"][0]["children"].pop(0)
        ids = [f"p{i}" for i in range(2, 10)]
        self.assertEqual(arrange(tab, ids), "changed")
        self.assertEqual(tab["root"]["type"], "row")
        self.assertEqual([cell["id"] for cell in tab["root"]["children"]], ids)

    def test_waits_for_the_core_to_save_pane_membership(self):
        tab = tab_with_children([pane(1), pane(2)])
        original = copy.deepcopy(tab)
        self.assertEqual(arrange(tab, ["p1", "p2", "p3"], ["p3"]), "retry")
        self.assertEqual(tab, original)

    def test_remote_mod_panes_keep_their_ids_and_props(self):
        mod = {"id": "viewer", "type": "block", "content": {"mod": "files", "props": {"path": "/tmp"}}}
        tab = tab_with_children([pane(1), mod])
        self.assertEqual(arrange(tab, ["p1", "viewer"], machine="other"), "changed")
        self.assertEqual(tab["root"]["children"][1], {**mod, "size": {"weight": 1}})
