"""Pure Python construction tests for the grid Geometry Nodes recipe."""

import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dsh_blender_kit import gn


class Socket:
    def __init__(self, identifier, socket_type):
        self.identifier = identifier
        self.bl_idname = socket_type
        self.default_value = None


class Node:
    SOCKETS = {
        "GeometryNodeMeshGrid": ({"Size X": "NodeSocketFloatDistance", "Size Y": "NodeSocketFloatDistance",
                                  "Vertices X": "NodeSocketInt", "Vertices Y": "NodeSocketInt"},
                                 {"Mesh": "NodeSocketGeometry"}),
        "GeometryNodeMeshLine": ({"Count": "NodeSocketInt", "Start Location": "NodeSocketVector",
                                  "Offset": "NodeSocketVector"},
                                 {"Mesh": "NodeSocketGeometry"}),
        "GeometryNodeInstanceOnPoints": ({"Points": "NodeSocketGeometry", "Instance": "NodeSocketGeometry"},
                                          {"Instances": "NodeSocketGeometry"}),
        "GeometryNodeTransform": ({"Geometry": "NodeSocketGeometry", "Translation": "NodeSocketVector"},
                                   {"Geometry": "NodeSocketGeometry"}),
    }

    def __init__(self, node_type, label):
        inputs, outputs = self.SOCKETS[node_type]
        self.bl_idname = node_type
        self.label = label
        self.inputs = [Socket(identifier, socket_type) for identifier, socket_type in inputs.items()]
        self.outputs = [Socket(identifier, socket_type) for identifier, socket_type in outputs.items()]


class GridArrayTests(unittest.TestCase):
    def setUp(self):
        self.nodes = []
        self.links = []
        self.tree = SimpleNamespace()
        self.modifier = object()
        self.group_in = Node("GeometryNodeInstanceOnPoints", "group input")
        self.group_out = Node("GeometryNodeInstanceOnPoints", "group output")
        self.group_in.outputs = [Socket("Geometry", "NodeSocketGeometry")]
        self.group_out.inputs = [Socket("Geometry", "NodeSocketGeometry")]
        self.obj = SimpleNamespace(type="MESH")
        self.bpy = ModuleType("bpy")

    def build(self, counts, spacings, *args, **kwargs):
        def node_factory(_tree, node_type, label):
            node = Node(node_type, label)
            self.nodes.append(node)
            return node

        def link_factory(_tree, source, output_id, target, input_id, *types):
            self.links.append((source, output_id, target, input_id))

        start = (self.tree, self.modifier, self.group_in, self.group_out, "Geometry", "Geometry")
        with patch.dict(sys.modules, {"bpy": self.bpy}), \
             patch.object(gn, "_start", return_value=start), \
             patch.object(gn, "_node", side_effect=node_factory), \
             patch.object(gn, "_link", side_effect=link_factory), \
             patch.object(gn, "_finish"):
            result = gn.grid_array(self.obj, counts, spacings, *args, **kwargs)
        self.assertIs(result, self.modifier)
        return {node.label: node for node in self.nodes}

    @staticmethod
    def value(node, identifier):
        return next(socket.default_value for socket in node.inputs if socket.identifier == identifier)

    @staticmethod
    def bounds(counts, spacings, dimensions, centered):
        half = [dimension / 2 for dimension in dimensions]
        low = [-(count - 1) * step / 2 if centered else 0
               for count, step in zip(counts, spacings)]
        high = [start + (count - 1) * step
                for start, count, step in zip(low, counts, spacings)]
        return ([low[i] - half[i] for i in range(3)],
                [high[i] + half[i] for i in range(3)])

    def test_single_instance_axis_accepts_zero_spacing(self):
        nodes = self.build((12, 10, 1), (.4, .6, 0))
        self.assertEqual(self.value(nodes["Z array points"], "Count"), 1)
        self.assertEqual(self.value(nodes["Z array points"], "Offset"), (0.0, 0.0, 0.0))

    def test_repeated_axis_still_rejects_zero_or_negative_spacing(self):
        for spacings in ((.4, .6, 0), (.4, .6, -1)):
            with self.subTest(spacings=spacings), patch.dict(sys.modules, {"bpy": None}):
                with self.assertRaisesRegex(ValueError, "spacings must be finite and positive"):
                    gn.grid_array(self.obj, (12, 10, 2), spacings)

    def test_center_modes_have_distinct_expected_bounds(self):
        counts = (4, 3, 1)
        spacings = (2, 1.5, 0)
        centered_nodes = self.build(counts, spacings)
        self.assertNotIn("Anchor XY array at origin", [node.label for node in centered_nodes.values()])
        self.assertEqual(self.value(centered_nodes["Z array points"], "Start Location"), (0.0, 0.0, 0.0))
        centered_bbox = self.bounds(counts, spacings, (1, 1, 1), True)
        self.assertEqual(centered_bbox, ([-3.5, -2.0, -.5], [3.5, 2.0, .5]))

        self.nodes.clear()
        self.links.clear()
        uncentered_nodes = self.build(counts, spacings, center=False)
        transform = uncentered_nodes["Anchor XY array at origin"]
        self.assertEqual(self.value(transform, "Translation"), (3.0, 1.5, 0.0))
        self.assertEqual(self.value(uncentered_nodes["Z array points"], "Start Location"), (0.0, 0.0, 0.0))
        uncentered_bbox = self.bounds(counts, spacings, (1, 1, 1), False)
        self.assertEqual(uncentered_bbox, ([-.5, -.5, -.5], [6.5, 3.5, .5]))
        self.assertNotEqual(centered_bbox, uncentered_bbox)

    def test_center_must_be_explicit_boolean(self):
        with patch.dict(sys.modules, {"bpy": None}), self.assertRaisesRegex(ValueError, "center must be bool"):
            gn.grid_array(self.obj, (1, 1, 1), (0, 0, 0), center=1)


if __name__ == "__main__":
    unittest.main()
