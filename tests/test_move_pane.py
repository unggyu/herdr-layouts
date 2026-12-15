import copy
import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location(
    "move_pane", Path(__file__).resolve().parents[1] / "payload/mods/wsl-clipboard/move_pane.py",
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def terminal(pane, address, **fields):
    return {"id": pane, "type": "block", "content": {"terminal": address}, **fields}


def split(node_id, axis, *children, **fields):
    return {"id": node_id, "type": axis, "children": list(children), **fields}


class PaneMoveTests(unittest.TestCase):
    def setUp(self):
        self.pane = terminal("p1", "t1", title="Running", size={"weight": 0.5})
        self.other = terminal("p2", "t2", size={"weight": 0.5})
        self.anchor = terminal("p3", "t3")
        self.source = {"id": "source", "root": split("source", "row", self.pane, self.other)}
        self.destination = {"id": "destination", "root": split("destination", "row", self.anchor)}
        self.tabs = [self.source, self.destination]
        self.document = {"spaces": [{"id": "space", "tabs": self.tabs}]}
        self.request = {
            "space": "space", "source": "source", "pane": "p1",
            "destination": "destination", "beside": "p3",
        }

    def test_move_keeps_the_pane_and_terminal_ids(self):
        module.move_pane(self.document, self.request)
        self.assertEqual(self.source["root"]["children"], [self.other])
        self.assertEqual(self.other["size"], {"weight": 1})
        self.assertEqual(self.destination["root"]["children"], [self.anchor, self.pane])
        self.assertEqual(self.pane, terminal("p1", "t1", title="Running", size={"weight": 0.5}))

    def test_last_pane_removes_the_empty_tab_on_a_remote_machine(self):
        self.source["root"]["children"] = [self.pane]
        request = {key: f"remote/{value}" for key, value in self.request.items()}
        module.move_pane(self.document, {**request, "machine": "remote"})
        self.assertEqual(self.tabs, [self.destination])
        self.assertIs(self.destination["root"]["children"][1], self.pane)

    def test_collapses_source_split_and_preserves_target_slot_size(self):
        self.source["root"]["children"] = [
            split("nested", "column", self.pane, self.other, size={"weight": 2}),
            terminal("p4", "t4"),
        ]
        self.anchor["size"] = {"weight": 3}
        self.destination["root"]["type"] = "column"
        module.move_pane(self.document, self.request)
        self.assertIs(self.source["root"]["children"][0], self.other)
        self.assertEqual(self.other["size"], {"weight": 2})
        wrapper = self.destination["root"]["children"][0]
        self.assertEqual(wrapper["size"], {"weight": 3})
        self.assertEqual(wrapper["children"], [self.anchor, self.pane])
        self.assertNotIn("size", self.anchor)

    def test_stale_drop_leaves_both_tabs_untouched(self):
        before = copy.deepcopy(self.document)
        for changes in ({"beside": "missing"}, {"source": "destination"}, {"pane": "missing"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                module.move_pane(self.document, {**self.request, **changes})
            self.assertEqual(self.document, before)


    def test_move_tab_keeps_the_complete_layout_in_the_other_space(self):
        target = {"id": "other", "tabs": []}
        self.document["spaces"].append(target)
        before = copy.deepcopy(self.source)
        module.move_pane(self.document, {
            "space": "space", "source": "source", "destinationSpace": "other",
        })
        self.assertEqual(self.tabs, [self.destination])
        self.assertEqual(target["tabs"], [before])

    def test_move_split_pane_opens_a_new_tab(self):
        target = {"id": "other", "tabs": [self.destination]}
        self.document["spaces"].append(target)
        module.move_pane(self.document, {**self.request, "destinationSpace": "other"})
        self.assertEqual(self.source["root"]["children"], [self.other])
        tab = target["tabs"][-1]
        self.assertEqual(tab["id"], tab["root"]["id"])
        self.assertEqual(tab["root"]["children"], [self.pane])
        self.assertNotIn("size", self.pane)

    def test_move_lone_pane_keeps_its_tab_and_leaves_source_space(self):
        target = {"id": "other", "tabs": []}
        self.document["spaces"].append(target)
        self.source["root"]["children"] = [self.pane]
        self.tabs[:] = [self.source]
        before = copy.deepcopy(self.source)
        module.move_pane(self.document, {**self.request, "destinationSpace": "other"})
        self.assertEqual(self.tabs, [])
        self.assertEqual(target["tabs"], [before])

    def test_missing_destination_space_leaves_layout_untouched(self):
        before = copy.deepcopy(self.document)
        with self.assertRaises(ValueError):
            module.move_pane(self.document, {**self.request, "destinationSpace": "missing"})
        self.assertEqual(self.document, before)
