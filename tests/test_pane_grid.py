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


def grid_slots(node, width, height, x=0, y=0):
    if node["type"] == "block":
        return {node["id"]: (x, y, width, height)}
    children = node["children"]
    if not children:
        raise AssertionError("The grid has a blank slot")
    total = sum(child["size"]["weight"] for child in children)
    slots = {}
    for child in children:
        share = child["size"]["weight"] / total
        if node["type"] == "row":
            child_width = width * share
            slots.update(grid_slots(child, child_width, height, x, y))
            x += child_width
        else:
            child_height = height * share
            slots.update(grid_slots(child, width, child_height, x, y))
            y += child_height
    return slots


class PaneGridTests(unittest.TestCase):
    def test_four_column_and_eight_column_breakpoints(self):
        for count, columns, rows in [
            (4, 4, 1), (5, 4, 2), (7, 4, 2), (8, 4, 2),
            (9, 8, 2), (16, 8, 2), (17, 8, 3),
        ]:
            with self.subTest(count=count):
                panes = [pane(index) for index in range(1, count + 1)]
                root = grid.grid_root(split("tab", "row", []), panes)
                slots = grid_slots(root, columns, rows)
                for index in range(count):
                    row, col = divmod(index, columns)
                    width = columns / min(columns, count - row * columns)
                    x, y, cell_width, cell_height = slots[f"p{index + 1}"]
                    self.assertAlmostEqual(x, col * width)
                    self.assertEqual(y, row)
                    self.assertAlmostEqual(cell_width, width)
                    self.assertEqual(cell_height, 1)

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
        slots = grid_slots(tab["root"], 8, 2)
        self.assertEqual(slots["p1"], (0, 0, 1, 1))
        self.assertEqual(slots["p9"], (0, 1, 8, 1))
        self.assertEqual(slots["p2"], (1, 0, 1, 1))
        self.assertEqual(arrange(tab, ids), "ok")

    def test_removing_a_pane_fills_the_preceding_row(self):
        tab = tab_with_children(list(map(pane, range(1, 10))))
        arrange(tab, [f"p{i}" for i in range(1, 10)])
        first_row = tab["root"]["children"][0]
        first_row["children"].pop(0)
        ids = [f"p{i}" for i in range(2, 10)]
        self.assertEqual(arrange(tab, ids), "changed")
        self.assertEqual(tab["root"]["type"], "column")
        self.assertEqual(
            [[cell["id"] for cell in row["children"]] for row in tab["root"]["children"]],
            [ids[:4], ids[4:]],
        )
        self.assertNotIn(grid.GRID_ORDER, tab)

    def test_next_split_keeps_the_previous_bottom_pane_in_place(self):
        tab = tab_with_children(list(map(pane, range(1, 6))))
        ids = [f"p{i}" for i in range(1, 7)]
        arrange(tab, ids[:-1])
        lower = tab["root"]["children"][1]
        tab["root"]["children"][1] = split("lower", "row", [lower, pane(6)])
        self.assertEqual(arrange(tab, ids, ["p6"]), "changed")
        slots = grid_slots(tab["root"], 4, 2)
        self.assertEqual(slots["p5"], (0, 1, 2, 1))
        self.assertEqual(slots["p6"], (2, 1, 2, 1))
        self.assertEqual(slots["p4"], (3, 0, 1, 1))

    def test_manual_swap_is_preserved_on_the_next_reflow(self):
        tab = tab_with_children(list(map(pane, range(1, 6))))
        ids = [f"p{i}" for i in range(1, 7)]
        arrange(tab, ids[:-1])
        upper, lower = tab["root"]["children"]
        upper["children"][0], lower = lower, upper["children"][0]
        tab["root"]["children"][1] = split("lower", "row", [lower, pane(6)])
        self.assertEqual(arrange(tab, ids, ["p6"]), "changed")
        slots = grid_slots(tab["root"], 4, 2)
        self.assertEqual(slots["p5"], (0, 0, 1, 1))
        self.assertEqual(slots["p1"], (0, 1, 2, 1))
        self.assertEqual(slots["p6"], (2, 1, 2, 1))

    def test_upgrades_a_grid_with_empty_placeholders(self):
        tab = tab_with_children([
            split("upper", "row", list(map(pane, range(1, 5)))),
            split("lower", "row", [pane(5), *[split(f"empty-{i}", "row", []) for i in range(3)]]),
        ])
        self.assertEqual(arrange(tab, [f"p{i}" for i in range(1, 6)]), "changed")
        slots = grid_slots(tab["root"], 4, 2)
        self.assertEqual(slots["p5"], (0, 1, 4, 1))
        self.assertEqual(slots["p2"], (1, 0, 1, 1))

    def test_old_tall_columns_reflow_in_original_row_order(self):
        tab = tab_with_children([split("left", "column", [pane(1), pane(5)]),
                                 pane(2), pane(3), pane(4)])
        ids = [f"p{i}" for i in range(1, 6)]
        tab[grid.GRID_ORDER] = {"rows": ids, "tree": ["p1", "p5", "p2", "p3", "p4"]}
        self.assertEqual(arrange(tab, ids), "changed")
        self.assertEqual([p["id"] for p in grid.pane_nodes(tab["root"])], ids)
        self.assertNotIn(grid.GRID_ORDER, tab)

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
