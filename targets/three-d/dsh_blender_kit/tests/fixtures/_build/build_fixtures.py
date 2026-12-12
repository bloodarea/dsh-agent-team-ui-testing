"""Build compact, offline V8 continuation fixtures using only Python's stdlib.

Run from the repository root with ``python -B .../build_fixtures.py``.
The generated GLB is a valid glTF 2.0 binary container with two named mesh
parts in a parent-child node hierarchy. NumPy arrays are written directly in
NPY format so this builder itself has no third-party dependency.
"""

from __future__ import annotations

import json
import math
import struct
import zlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

FIXTURES = Path(__file__).resolve().parent.parent


def write_json(name: str, value: object) -> None:
    (FIXTURES / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def npy_bytes(dtype: str, shape: tuple[int, ...], values: list[float | int] | bytes) -> bytes:
    """Encode a little-endian, C-order NPY v1 array without importing NumPy."""
    header = "{'descr': %r, 'fortran_order': False, 'shape': %r, }" % (dtype, shape)
    header_bytes = header.encode("latin1")
    preamble = 10
    padding = (16 - ((preamble + len(header_bytes) + 1) % 16)) % 16
    header_bytes += b" " * padding + b"\n"
    if isinstance(values, bytes):
        data = values
    elif dtype == "<f4":
        data = struct.pack("<%df" % len(values), *values)
    elif dtype == "<i4":
        data = struct.pack("<%di" % len(values), *values)
    elif dtype.startswith("<U"):
        width = int(dtype[2:])
        data = b"".join(str(v).encode("utf-32le").ljust(width * 4, b"\0") for v in values)
    else:
        raise ValueError("unsupported dtype: " + dtype)
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header_bytes)) + header_bytes + data


def write_npy(path: Path, dtype: str, shape: tuple[int, ...], values: list[float | int] | bytes) -> None:
    path.write_bytes(npy_bytes(dtype, shape, values))


def build_glb() -> None:
    vertices = [
        (-0.25, -0.15, 0.0), (0.25, -0.15, 0.0), (0.0, 0.2, 0.0), (0.0, 0.0, 0.7),
        (-0.12, -0.12, 0.7), (0.12, -0.12, 0.7), (0.0, 0.12, 0.7), (0.0, 0.0, 1.0),
    ]
    indices = [0, 1, 2, 0, 3, 1, 1, 3, 2, 2, 3, 0,
               0, 1, 2, 0, 3, 1, 1, 3, 2, 2, 3, 0]
    binary = bytearray()
    buffer_views = []
    accessors = []
    meshes = []
    for part_index, (part_name, start) in enumerate((("BodyPart", 0), ("AccessoryPart", 4))):
        part_vertices = vertices[start:start + 4]
        offset = len(binary)
        for vertex in part_vertices:
            binary.extend(struct.pack("<3f", *vertex))
        buffer_views.append({"buffer": 0, "byteOffset": offset, "byteLength": 48, "target": 34962})
        xs, ys, zs = zip(*part_vertices)
        accessors.append({"bufferView": len(buffer_views) - 1, "componentType": 5126,
                          "count": 4, "type": "VEC3",
                          "min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]})
        pos_accessor = len(accessors) - 1
        while len(binary) % 4:
            binary.append(0)
        offset = len(binary)
        binary.extend(struct.pack("<12H", *indices[part_index * 12:(part_index + 1) * 12]))
        buffer_views.append({"buffer": 0, "byteOffset": offset, "byteLength": 24, "target": 34963})
        accessors.append({"bufferView": len(buffer_views) - 1, "componentType": 5123,
                          "count": 12, "type": "SCALAR", "min": [0], "max": [3]})
        meshes.append({"name": part_name,
                       "primitives": [{"attributes": {"POSITION": pos_accessor},
                                       "indices": len(accessors) - 1, "mode": 4}],
                       "extras": {"name": part_name}})
    while len(binary) % 4:
        binary.append(0)
    gltf = {
        "asset": {"version": "2.0", "generator": "V8 offline fixture builder"},
        "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [
            {"name": "FixtureRoot", "children": [1], "extras": {"name": "FixtureRoot"}},
            {"name": "BodyPart", "mesh": 0, "children": [2], "extras": {"name": "BodyPart"}},
            {"name": "AccessoryPart", "mesh": 1, "extras": {"name": "AccessoryPart"}},
        ],
        "meshes": meshes, "buffers": [{"byteLength": len(binary)}],
        "bufferViews": buffer_views, "accessors": accessors,
    }
    json_chunk = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_chunk += b" " * ((-len(json_chunk)) % 4)
    bin_chunk = bytes(binary)
    total_length = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    glb = (b"glTF" + struct.pack("<II", 2, total_length) +
           struct.pack("<II", len(json_chunk), 0x4E4F534A) + json_chunk +
           struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk)
    (FIXTURES / "multi_part_sample.glb").write_bytes(glb)


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)


def write_png(path: Path, rgba: tuple[int, int, int, int]) -> None:
    width = height = 8
    raw = b"".join(b"\0" + bytes(rgba) * width for _ in range(height))
    content = (b"\x89PNG\r\n\x1a\n" +
               png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
               png_chunk(b"IDAT", zlib.compress(raw)) + png_chunk(b"IEND", b""))
    path.write_bytes(content)


def build_motion() -> None:
    frames = 8
    joint_names = [
        "pelvis", "left_hip", "right_hip", "spine1", "left_knee", "right_knee",
        "spine2", "left_ankle", "right_ankle", "spine3", "left_foot", "right_foot",
        "neck", "left_collar", "right_collar", "head", "left_shoulder", "right_shoulder",
        "left_elbow", "right_elbow", "left_wrist", "right_wrist",
    ]
    finger_chains = ("index", "middle", "pinky", "ring", "thumb")
    for side in ("left", "right"):
        for finger in finger_chains:
            joint_names.extend(f"{side}_{finger}{segment}" for segment in (1, 2, 3))
    assert len(joint_names) == 52 and joint_names[0] == "pelvis"
    parents = [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19]
    for wrist_idx, start in ((20, 22), (21, 37)):
        for finger_index in range(5):
            base = start + finger_index * 3
            parents.extend((wrist_idx, base, base + 1))
    assert len(parents) == 52
    write_json("smplh_joint_names.json", {"jointNames": joint_names, "parents": parents, "rootIndex": 0})
    poses = []
    for frame in range(frames):
        for joint in range(52):
            phase = frame * 0.12 + joint * 0.003
            poses.extend((0.04 * math.sin(phase), 0.035 * math.cos(phase), 0.025 * math.sin(phase * 0.7)))
    trans = []
    for frame in range(frames):
        trans.extend((frame * 0.01, 0.0, 0.0))
    arrays = {
        "poses.npy": npy_bytes("<f4", (frames, 52, 3), poses),
        "trans.npy": npy_bytes("<f4", (frames, 3), trans),
        "betas.npy": npy_bytes("<f4", (10,), [0.0] * 10),
        "fps.npy": npy_bytes("<i4", (), [30]),
        "gender.npy": npy_bytes("<U7", (), ["neutral"]),
    }
    with ZipFile(FIXTURES / "smplh_sample.npz", "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for member, data in arrays.items():
            archive.writestr(member, data)


def write_json(name: str, value: object) -> None:
    (FIXTURES / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def build_spatial() -> None:
    width, height = 64, 48
    depths = [1.0 + x * 0.004 + y * 0.006 for y in range(height) for x in range(width)]
    write_npy(FIXTURES / "depth_sample.npy", "<f4", (height, width), depths)
    write_json("intrinsics_norm.json", {
        "intrinsics_norm": [[0.92, 0.0, 0.5], [0.0, 0.92, 0.5], [0.0, 0.0, 1.0]],
        "width": width, "height": height,
    })
    write_json("anchors.json", {
        "scale_factor": 1.0,
        "anchors": [
            {"name": "floor_patch", "center": [0.0, 0.0, 0.0], "size": [2.0, 2.0, 0.05], "rotation": [0.0, 0.0, 0.0]},
            {"name": "wall_marker", "center": [0.0, 1.0, 1.0], "size": [1.0, 0.05, 2.0], "rotation": [0.0, 0.0, 0.0]},
        ],
    })


def build_manifest() -> None:
    write_json("asset_manifest.json", {
        "schema_version": "1.0",
        "assets": [
            {"kind": "mesh_asset", "source_model": "fixture-generator", "format": "glb",
             "path": "multi_part_sample.glb", "target_height_m": 1.0,
             "parts": ["BodyPart", "AccessoryPart"]},
            {"kind": "human_rig_motion", "source_model": "flowhmr-0.46b", "format": "smplh",
             "npz_path": "smplh_sample.npz", "fps": 30, "num_frames": 8},
            {"kind": "scene_spatial_ref", "depth_path": "depth_sample.npy",
             "intrinsics_norm_path": "intrinsics_norm.json", "anchors_path": "anchors.json",
             "scale_factor": 1.0, "width": 64, "height": 48},
            {"kind": "image_ref_layers", "views": {"front": "ref_front.png", "side": "ref_side.png", "back": "ref_back.png"},
             "layers": [{"name": "subject", "path": "ref_subject_layer.png", "has_alpha": True}],
             "width": 8, "height": 8},
        ],
    })


def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    build_glb()
    build_motion()
    build_spatial()
    write_png(FIXTURES / "ref_front.png", (220, 80, 70, 255))
    write_png(FIXTURES / "ref_side.png", (70, 180, 110, 255))
    write_png(FIXTURES / "ref_back.png", (70, 100, 220, 255))
    write_png(FIXTURES / "ref_subject_layer.png", (240, 190, 80, 180))
    build_manifest()
    print("Built V8 fixtures in", FIXTURES)


if __name__ == "__main__":
    main()
