"""Offline V8 continuation fixture contract tests (stdlib + NumPy only)."""

import json
import math
from pathlib import Path
import re
import struct
import unittest
import zlib

import numpy as np

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ABSOLUTE_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|/)")


def walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, nested in value.items():
            yield from walk_strings(key)
            yield from walk_strings(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from walk_strings(nested)


def decode_png(data):
    signature = bytes((137,)) + b"PNG" + bytes((13, 10, 26, 10))
    if not data.startswith(signature):
        raise AssertionError("invalid PNG signature")
    cursor = len(signature)
    chunks = []
    while cursor < len(data):
        if cursor + 12 > len(data):
            raise AssertionError("truncated PNG chunk")
        length = struct.unpack_from(">I", data, cursor)[0]
        kind = data[cursor + 4:cursor + 8]
        payload_start = cursor + 8
        payload_end = payload_start + length
        if payload_end + 4 > len(data):
            raise AssertionError("PNG chunk extends beyond file")
        payload = data[payload_start:payload_end]
        expected_crc = struct.unpack_from(">I", data, payload_end)[0]
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != expected_crc:
            raise AssertionError("PNG chunk CRC mismatch")
        chunks.append((kind, payload))
        cursor = payload_end + 4
        if kind == b"IEND":
            break
    if cursor != len(data) or not chunks or chunks[-1][0] != b"IEND":
        raise AssertionError("PNG missing final IEND or contains trailing bytes")
    if chunks[0][0] != b"IHDR" or len(chunks[0][1]) != 13:
        raise AssertionError("invalid PNG IHDR")
    width, height, bit_depth, color_type, compression, filtering, interlace = struct.unpack(">IIBBBBB", chunks[0][1])
    if bit_depth != 8 or color_type != 6 or compression or filtering or interlace:
        raise AssertionError("expected non-interlaced 8-bit RGBA PNG")
    pixels = zlib.decompress(b"".join(payload for kind, payload in chunks if kind == b"IDAT"))
    if len(pixels) != height * (1 + width * 4):
        raise AssertionError("PNG decompressed pixel data has an invalid size")
    return width, height


def decode_glb(path):
    data = path.read_bytes()
    if len(data) < 20:
        raise AssertionError("GLB is shorter than its header and first chunk")
    magic, version, declared_length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2 or declared_length != len(data):
        raise AssertionError("invalid GLB header")
    chunks = []
    cursor = 12
    while cursor < len(data):
        if cursor + 8 > len(data):
            raise AssertionError("truncated GLB chunk header")
        chunk_length, chunk_type = struct.unpack_from("<II", data, cursor)
        cursor += 8
        end = cursor + chunk_length
        if end > len(data) or chunk_length % 4:
            raise AssertionError("invalid GLB chunk length")
        chunks.append((chunk_type, data[cursor:end]))
        cursor = end
    if cursor != len(data):
        raise AssertionError("GLB contains trailing or truncated bytes")
    if len(chunks) != 2 or chunks[0][0] != 0x4E4F534A or chunks[1][0] != 0x004E4942:
        raise AssertionError("expected JSON then BIN GLB chunks")
    return json.loads(chunks[0][1].decode("utf-8").rstrip(" \0")), chunks[1][1]


class V8OfflineFixtures(unittest.TestCase):
    def test_manifest_has_four_relative_asset_kinds_and_existing_files(self):
        manifest = json.loads((FIXTURES / "asset_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema_version"], "1.0")
        assets = manifest["assets"]
        by_kind = {asset["kind"]: asset for asset in assets}
        self.assertEqual(set(by_kind), {
            "mesh_asset", "human_rig_motion", "scene_spatial_ref", "image_ref_layers"
        })
        for text in walk_strings(manifest):
            self.assertIsNone(ABSOLUTE_PATH.match(text), text)
        mesh = by_kind["mesh_asset"]
        self.assertEqual(mesh["format"], "glb")
        self.assertTrue((FIXTURES / mesh["path"]).is_file())
        motion = by_kind["human_rig_motion"]
        self.assertEqual(motion, {
            "kind": "human_rig_motion", "source_model": "flowhmr-0.46b", "format": "smplh",
            "npz_path": "smplh_sample.npz", "fps": 30, "num_frames": 8
        })
        self.assertTrue((FIXTURES / motion["npz_path"]).is_file())
        spatial = by_kind["scene_spatial_ref"]
        for key in ("depth_path", "intrinsics_norm_path", "anchors_path"):
            self.assertTrue((FIXTURES / spatial[key]).is_file())
        layers = by_kind["image_ref_layers"]
        for relative in list(layers["views"].values()) + [layer["path"] for layer in layers["layers"]]:
            self.assertTrue((FIXTURES / relative).is_file(), relative)
            self.assertEqual(decode_png((FIXTURES / relative).read_bytes()), (8, 8))
        self.assertTrue(layers["layers"][0]["has_alpha"])

    def test_glb_header_chunks_mesh_accessors_and_hierarchy(self):
        path = FIXTURES / "multi_part_sample.glb"
        self.assertLess(path.stat().st_size, 200 * 1024)
        gltf, binary = decode_glb(path)
        self.assertEqual(gltf["asset"]["version"], "2.0")
        self.assertEqual(gltf["buffers"][0]["byteLength"], len(binary))
        self.assertGreaterEqual(len(gltf["meshes"]), 2)
        mesh_nodes = [node for node in gltf["nodes"] if "mesh" in node]
        self.assertGreaterEqual(len(mesh_nodes), 2)
        mesh_node_names = {node["extras"]["name"] for node in mesh_nodes}
        self.assertTrue({"BodyPart", "AccessoryPart"}.issubset(mesh_node_names))
        self.assertTrue(all(node["name"] == node["extras"]["name"] for node in mesh_nodes))
        parent_by_child = {}
        for parent_index, node in enumerate(gltf["nodes"]):
            for child_index in node.get("children", []):
                self.assertNotIn(child_index, parent_by_child)
                parent_by_child[child_index] = parent_index
        self.assertTrue(any(gltf["nodes"][i].get("mesh") is not None and
                            gltf["nodes"][child].get("mesh") is not None
                            for i, node in enumerate(gltf["nodes"])
                            for child in node.get("children", [])))
        for view in gltf["bufferViews"]:
            start = view.get("byteOffset", 0)
            self.assertGreaterEqual(start, 0)
            self.assertGreater(view["byteLength"], 0)
            self.assertLessEqual(start + view["byteLength"], len(binary))
        for mesh in gltf["meshes"]:
            for primitive in mesh["primitives"]:
                position = gltf["accessors"][primitive["attributes"]["POSITION"]]
                indices = gltf["accessors"][primitive["indices"]]
                self.assertEqual(position["type"], "VEC3")
                self.assertEqual(position["componentType"], 5126)
                self.assertGreaterEqual(position["count"], 4)
                self.assertEqual(indices["type"], "SCALAR")
                self.assertEqual(indices["count"] % 3, 0)

    def test_smplh_npz_keys_shapes_types_ranges_and_joint_names(self):
        path = FIXTURES / "smplh_sample.npz"
        self.assertLess(path.stat().st_size, 300 * 1024)
        with np.load(path, allow_pickle=False) as sample:
            self.assertEqual(set(sample.files), {"poses", "trans", "betas", "fps", "gender"})
            poses = sample["poses"]
            trans = sample["trans"]
            betas = sample["betas"]
            fps = sample["fps"]
            gender = sample["gender"]
            self.assertEqual(poses.shape, (8, 52, 3))
            self.assertEqual(trans.shape, (8, 3))
            self.assertEqual(betas.shape, (10,))
            self.assertEqual(poses.dtype, np.dtype("float32"))
            self.assertEqual(trans.dtype, np.dtype("float32"))
            self.assertEqual(betas.dtype, np.dtype("float32"))
            self.assertEqual(fps.dtype, np.dtype("int32"))
            self.assertEqual(fps.shape, ())
            self.assertEqual(int(fps), 30)
            self.assertEqual(gender.shape, ())
            self.assertEqual(gender.dtype.kind, "U")
            self.assertEqual(str(gender), "neutral")
            for array in (poses, trans, betas):
                self.assertTrue(np.isfinite(array).all())
            self.assertLessEqual(float(np.max(np.abs(poses))), math.pi)
            self.assertLessEqual(float(np.max(np.abs(trans))), 10.0)
            self.assertTrue(np.array_equal(betas, np.zeros(10, dtype=np.float32)))
        names_data = json.loads((FIXTURES / "smplh_joint_names.json").read_text(encoding="utf-8"))
        names, parents = names_data["jointNames"], names_data["parents"]
        self.assertEqual(len(names), 52)
        self.assertEqual(len(set(names)), 52)
        self.assertEqual(names_data["rootIndex"], 0)
        self.assertEqual(names[0], "pelvis")
        self.assertEqual(names[20:22], ["left_wrist", "right_wrist"])
        self.assertEqual(names[22:37], [
            f"left_{finger}{segment}" for finger in ("index", "middle", "pinky", "ring", "thumb")
            for segment in (1, 2, 3)
        ])
        self.assertEqual(names[37:52], [
            f"right_{finger}{segment}" for finger in ("index", "middle", "pinky", "ring", "thumb")
            for segment in (1, 2, 3)
        ])
        self.assertEqual(len(parents), 52)
        self.assertEqual(parents[0], -1)
        self.assertEqual(parents[20:22], [18, 19])
        self.assertEqual(parents[22:37], [20, 22, 23, 20, 25, 26, 20, 28, 29, 20, 31, 32, 20, 34, 35])
        self.assertEqual(parents[37:52], [21, 37, 38, 21, 40, 41, 21, 43, 44, 21, 46, 47, 21, 49, 50])
        self.assertTrue(all(isinstance(parent, int) and -1 <= parent < 52 for parent in parents))
        self.assertEqual(sum(parent == -1 for parent in parents), 1)

    def test_spatial_depth_intrinsics_and_anchors_are_numerically_valid(self):
        depth = np.load(FIXTURES / "depth_sample.npy", allow_pickle=False)
        self.assertEqual(depth.shape, (48, 64))
        self.assertEqual(depth.dtype, np.dtype("float32"))
        self.assertTrue(np.isfinite(depth).all())
        self.assertGreater(float(depth.min()), 0.0)
        self.assertLess(float(depth.max()), 10.0)
        intrinsics_doc = json.loads((FIXTURES / "intrinsics_norm.json").read_text(encoding="utf-8"))
        intrinsics = np.asarray(intrinsics_doc["intrinsics_norm"], dtype=np.float64)
        self.assertEqual(intrinsics.shape, (3, 3))
        self.assertTrue(np.isfinite(intrinsics).all())
        self.assertGreater(float(intrinsics[0, 0]), 0.0)
        self.assertGreater(float(intrinsics[1, 1]), 0.0)
        self.assertTrue(np.all((intrinsics[:2, 2] >= 0.0) & (intrinsics[:2, 2] <= 1.0)))
        np.testing.assert_allclose(intrinsics[2], [0.0, 0.0, 1.0], atol=1e-7)
        self.assertEqual((intrinsics_doc["width"], intrinsics_doc["height"]), (64, 48))
        anchors_doc = json.loads((FIXTURES / "anchors.json").read_text(encoding="utf-8"))
        self.assertGreater(anchors_doc["scale_factor"], 0.0)
        self.assertGreaterEqual(len(anchors_doc["anchors"]), 2)
        for anchor in anchors_doc["anchors"]:
            center = np.asarray(anchor["center"], dtype=np.float64)
            size = np.asarray(anchor["size"], dtype=np.float64)
            rotation = np.asarray(anchor["rotation"], dtype=np.float64)
            self.assertEqual(center.shape, (3,))
            self.assertEqual(size.shape, (3,))
            self.assertEqual(rotation.shape, (3,))
            self.assertTrue(np.isfinite(center).all() and np.isfinite(size).all() and np.isfinite(rotation).all())
            self.assertTrue((size > 0).all())

    def test_all_fixture_files_stay_under_one_megabyte(self):
        files = [path for path in FIXTURES.rglob("*") if path.is_file()]
        self.assertTrue(files)
        self.assertLess(sum(path.stat().st_size for path in files), 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
