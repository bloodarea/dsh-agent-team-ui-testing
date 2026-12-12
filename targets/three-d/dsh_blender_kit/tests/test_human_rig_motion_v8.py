"""Offline V8 motion tests; temporary fixtures only, no Blender process needed."""

import ast
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dsh_blender_kit import human_rig_motion as motion


class _MotionFixture:
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "motion.npz"
        self.frames = 7
        self.poses = np.zeros((self.frames, 52, 3), dtype=np.float32)
        self.poses[:, 0, 1] = np.linspace(0, .6, self.frames)
        self.poses[:, 18, 2] = np.linspace(0, 1.2, self.frames)
        self.trans = np.zeros((self.frames, 3), dtype=np.float32)
        self.trans[:, 0] = np.linspace(0, .12, self.frames)
        self.fields = {"poses": self.poses, "trans": self.trans,
                       "fps": np.array(30, dtype=np.int32),
                       "betas": np.zeros(10, dtype=np.float32),
                       "gender": np.array("neutral")}

    def parse(self, fields=None, **options):
        np.savez(self.path, **(self.fields if fields is None else fields))
        return motion.parse_smplh_npz(self.path, **options)


class MotionParsingTests(_MotionFixture, unittest.TestCase):
    def test_axis_angle_52_joints(self):
        result = self.parse()
        self.assertEqual(len(result["jointNames"]), 52)
        self.assertEqual(result["jointNames"][0], "pelvis")
        self.assertEqual(result["model"], "smplh")
        self.assertEqual(result["jointCount"], 52)
        self.assertEqual(result["frameCount"], 7)
        self.assertEqual(result["fps"], 30)
        self.assertEqual(result["poses"].shape, (7, 52, 3))
        self.assertEqual(result["rotations"].shape, (7, 52, 4))
        self.assertEqual(result["rootTranslation"].shape, (7, 3))
        self.assertEqual(result["rotationFormat"], "axis_angle")
        self.assertEqual(result["rotationsFormat"], "quaternion_wxyz")
        np.testing.assert_allclose(result["poses"], self.poses, atol=1e-7)
        np.testing.assert_array_equal(result["translations"], self.trans)
        np.testing.assert_array_equal(result["rootTranslation"], result["translations"])
        self.assertIsNone(result["joints"])
        self.assertTrue(any("Missing rest_joints" in item for item in result["warnings"]))

    def test_repository_standard_fixture_matches_parser_contract(self):
        fixtures = Path(__file__).resolve().parent / "fixtures"
        parsed = motion.parse_smplh_npz(fixtures / "smplh_sample.npz")
        table = json.loads((fixtures / "smplh_joint_names.json").read_text(encoding="utf-8"))
        self.assertEqual(parsed["model"], "smplh")
        self.assertEqual(parsed["rotations"].shape, (8, 52, 4))
        self.assertEqual(parsed["rootTranslation"].shape, (8, 3))
        self.assertEqual(parsed["fps"], 30)
        self.assertEqual(parsed["rotationFormat"], "axis_angle")
        self.assertEqual(table["rootIndex"], 0)
        self.assertEqual(parsed["jointNames"], table["jointNames"])
        self.assertEqual(parsed["parents"], table["parents"])
        self.assertEqual(parsed["jointNames"][20:22], ["left_wrist", "right_wrist"])

    def test_flattened_axis_angle(self):
        self.fields["poses"] = self.poses.reshape((self.frames, 156))
        result = self.parse()
        np.testing.assert_allclose(result["poses"], self.poses, atol=1e-7)

    def test_rotation_matrix_shape_detected(self):
        self.fields["poses"] = motion._quaternion_to_matrix(motion._axis_angle_to_quaternion(self.poses)).astype(np.float32)
        result = self.parse()
        self.assertEqual(result["rotationFormat"], "rotmat")
        np.testing.assert_allclose(result["poses"], self.poses, atol=1e-7)

    def test_quaternion_shape_detected_and_sign_continuous(self):
        self.fields["poses"] = motion._axis_angle_to_quaternion(self.poses)
        self.fields["poses"][1::2] *= -1
        result = self.parse()
        self.assertEqual(result["rotationFormat"], "quaternion")
        self.assertTrue(np.all(np.sum(result["rotations"][1:] * result["rotations"][:-1], axis=-1) >= 0))
        np.testing.assert_allclose(motion._quaternion_to_matrix(result["rotations"]),
                                   motion._quaternion_to_matrix(motion._axis_angle_to_quaternion(self.poses)), atol=1e-7)

    def test_smplx_55_detected_and_explicit(self):
        self.fields["poses"] = np.zeros((self.frames, 55, 3), dtype=np.float32)
        result = self.parse()
        self.assertEqual(result["model"], "smplx")
        self.assertEqual(result["jointCount"], 55)
        self.assertEqual(result["jointNames"][22:25], ["jaw", "left_eye_smplhf", "right_eye_smplhf"])
        self.assertTrue(any("Detected smplx (55 joints)" in value for value in result["warnings"]))
        self.assertEqual(self.parse(model="smplx")["rotations"].shape, (7, 55, 4))

    def test_missing_required_fields(self):
        for field in ("poses", "trans"):
            with self.subTest(field=field):
                fields = dict(self.fields)
                del fields[field]
                with self.assertRaisesRegex(ValueError, "Missing required field '" + field + "'"):
                    self.parse(fields)

    def test_joint_count_rejected(self):
        self.fields["poses"] = np.zeros((7, 24, 3))
        with self.assertRaisesRegex(ValueError, "joint count must be 52.*55.*got 24"):
            self.parse()

    def test_translation_frame_mismatch_rejected(self):
        self.fields["trans"] = np.zeros((6, 3))
        with self.assertRaisesRegex(ValueError, "trans shape/frame count must match poses"):
            self.parse()

    def test_invalid_pose_shapes(self):
        for shape in ((7, 52, 6), (7, 156, 1), (7, 10), (0, 52, 3)):
            with self.subTest(shape=shape):
                self.fields["poses"] = np.zeros(shape)
                with self.assertRaisesRegex(ValueError, "poses"):
                    self.parse()

    def test_nonfinite_poses_trans_fps_rejected(self):
        for field in ("poses", "trans", "fps"):
            with self.subTest(field=field):
                fields = dict(self.fields)
                fields[field] = np.full_like(np.asarray(fields[field], dtype=float), np.nan)
                with self.assertRaisesRegex(ValueError, "finite"):
                    self.parse(fields)

    def test_invalid_fps_rejected(self):
        for value in (0, -1, [30, 60]):
            with self.subTest(value=value):
                self.fields["fps"] = value
                with self.assertRaisesRegex(ValueError, "fps"):
                    self.parse()

    def test_missing_optional_data_warns(self):
        result = self.parse({"poses": self.poses, "trans": self.trans})
        warnings = " ".join(result["warnings"])
        for field in ("fps", "joint_names", "rest_joints", "up_axis"):
            self.assertIn("Missing " + field, warnings)
        self.assertEqual(result["fps"], 30)

    def test_alias_fields_and_ambiguity_warn(self):
        fields = {"rotmat": motion._quaternion_to_matrix(motion._axis_angle_to_quaternion(self.poses)),
                  "transl": self.trans, "mocap_framerate": 60}
        result = self.parse(fields)
        self.assertEqual(result["fps"], 60)
        self.assertTrue(any("alias for 'poses'" in item for item in result["warnings"]))
        fields.update(self.fields)
        result = self.parse(fields)
        self.assertEqual(result["rotationFormat"], "axis_angle")
        self.assertTrue(any("Ambiguous fields poses, rotmat" in item for item in result["warnings"]))

    def test_explicit_rest_and_metadata(self):
        names, parents = motion._skeleton("smplh")
        self.fields.update(rest_joints=motion._rest_joints("smplh"),
                           parents=parents, joint_names=names, up_axis="Y")
        result = self.parse()
        self.assertEqual(result["warnings"], [])
        np.testing.assert_array_equal(result["joints"], self.fields["rest_joints"])

    def test_animated_joints_not_silently_used_as_rest(self):
        self.fields["joints"] = np.zeros((7, 52, 3))
        result = self.parse()
        self.assertIsNone(result["joints"])
        self.assertTrue(any("Animated joints are not rest_joints" in item for item in result["warnings"]))

    def test_invalid_names_parents_rest_and_axes(self):
        invalid = (("joint_names", ["bad"] * 52, "joint_names"),
                   ("parents", [-1] * 52, "parents"),
                   ("rest_joints", np.zeros((51, 3)), "rest_joints"),
                   ("up_axis", "X", "up_axis"))
        for field, value, expected in invalid:
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValueError, expected):
                    self.parse(dict(self.fields, **{field: value}))

    def test_invalid_model_and_archive_rejected(self):
        with self.assertRaisesRegex(ValueError, "model"):
            self.parse(model="mano")
        invalid = Path(self.temp.name) / "bad.npz"
        invalid.write_bytes(b"not an archive")
        with self.assertRaisesRegex(ValueError, "Cannot read motion NPZ"):
            motion.parse_smplh_npz(invalid)
        with self.assertRaisesRegex(ValueError, ".npz"):
            motion.parse_smplh_npz("motion.npy")

    def test_pickled_object_poses_rejected(self):
        self.fields["poses"] = np.array([{"poses": "unsafe object"}], dtype=object)
        with self.assertRaisesRegex(ValueError, "Object arrays cannot be loaded"):
            self.parse()

    def test_solve_y_up_and_bone_scale(self):
        result = self.parse()
        solved = motion._solve_motion(result, 2.)
        np.testing.assert_allclose(solved["joints"], motion._rest_joints("smplh") @ motion._Y_TO_Z.T * 2)
        np.testing.assert_allclose(solved["translations"], self.trans @ motion._Y_TO_Z.T * 2)
        source = motion._quaternion_to_matrix(result["rotations"])
        actual = motion._quaternion_to_matrix(solved["rotations"])
        np.testing.assert_allclose(actual, motion._Y_TO_Z @ source @ motion._Y_TO_Z.T, atol=1e-12)
        self.assertTrue(any("approximate rest offsets" in item for item in solved["warnings"]))

    def test_solve_explicit_z_up_rest_unchanged(self):
        rest_z = motion._rest_joints("smplh") @ motion._Y_TO_Z.T
        self.fields.update(rest_joints=rest_z, up_axis="Z")
        result = self.parse()
        solved = motion._solve_motion(result)
        np.testing.assert_allclose(solved["joints"], rest_z)
        np.testing.assert_allclose(solved["translations"], self.trans)
        np.testing.assert_allclose(motion._quaternion_to_matrix(solved["rotations"]),
                                   motion._quaternion_to_matrix(result["rotations"]), atol=1e-12)

    def test_solve_legacy_contract_poses(self):
        result = self.parse()
        expected = motion._solve_motion(result)
        del result["rotations"]
        del result["rootTranslation"]
        actual = motion._solve_motion(result)
        np.testing.assert_allclose(actual["rotations"], expected["rotations"], atol=1e-12)

    def test_invalid_motion_rejected_before_bpy_import(self):
        result = self.parse()
        for scale in (0, -1, float("nan")):
            with self.subTest(scale=scale):
                with self.assertRaisesRegex(ValueError, "bone_scale"):
                    motion.build_armature_from_motion(result, bone_scale=scale)
        for key, value in (("frameCount", 8), ("jointCount", 24), ("jointNames", []),
                           ("translations", np.zeros((1, 3)))):
            altered = dict(result)
            if key == "translations":
                altered.pop("rootTranslation")
            altered[key] = value
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    motion._solve_motion(altered)


class PurePoseTests(unittest.TestCase):
    def test_known_right_angle_rotations(self):
        cases = (([np.pi/2, 0, 0], [[1, 0, 0], [0, 0, -1], [0, 1, 0]]),
                 ([0, np.pi/2, 0], [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]),
                 ([0, 0, np.pi/2], [[0, -1, 0], [1, 0, 0], [0, 0, 1]]))
        for angles, expected in cases:
            with self.subTest(angles=angles):
                q = motion._axis_angle_to_quaternion(angles)
                np.testing.assert_allclose(motion._quaternion_to_matrix(q), expected, atol=1e-14)
                recovered = motion._matrix_to_quaternion(expected)
                np.testing.assert_allclose(recovered, q, atol=1e-14)
                np.testing.assert_allclose(motion._quaternion_to_axis_angle(recovered), angles, atol=1e-14)

    def test_identity_pi_and_small_rotations(self):
        aa = np.array([[0, 0, 0], [np.pi, 0, 0], [0, np.pi, 0], [0, 0, np.pi], [1e-13, 0, 0]])
        q = motion._axis_angle_to_quaternion(aa)
        recovered = motion._matrix_to_quaternion(motion._quaternion_to_matrix(q))
        np.testing.assert_allclose(motion._quaternion_to_axis_angle(recovered), aa, atol=1e-14)

    def test_random_rotation_roundtrip(self):
        aa = np.random.default_rng(13).normal(size=(7, 55, 3)) * 3
        q = motion._axis_angle_to_quaternion(aa)
        matrices = motion._quaternion_to_matrix(q)
        np.testing.assert_allclose(motion._quaternion_to_matrix(motion._matrix_to_quaternion(matrices)), matrices, atol=2e-15)
        np.testing.assert_allclose(motion._quaternion_to_matrix(motion._axis_angle_to_quaternion(
            motion._quaternion_to_axis_angle(q))), matrices, atol=2e-15)

    def test_invalid_rotation_matrices_and_quaternions(self):
        for value in (np.zeros((3, 3)), np.diag([-1, 1, 1]), np.ones((4, 4))):
            with self.subTest(value=value.tolist()):
                with self.assertRaisesRegex(ValueError, "rotation matrices"):
                    motion._matrix_to_quaternion(value)
        with self.assertRaisesRegex(ValueError, "nonzero"):
            motion._quaternion_to_matrix([0, 0, 0, 0])

    def test_official_hierarchies(self):
        for model, count, hand_start in (("smplh", 52, 22), ("smplx", 55, 25)):
            names, parents = motion._skeleton(model)
            self.assertEqual(len(names), count)
            self.assertEqual(len(set(names)), count)
            self.assertEqual(parents[:22], [-1, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 9, 12, 13, 14, 16, 17, 18, 19])
            self.assertEqual(motion._validate_parents(parents, count), parents)
            self.assertEqual(names[hand_start], "left_index1")
            for i in range(hand_start, count, 3):
                self.assertEqual(parents[i:i+3], [20 if i < hand_start+15 else 21, i, i+1])
            if model == "smplx":
                self.assertEqual(parents[22:25], [15, 15, 15])

    def test_parent_cycles_second_roots_and_bad_length(self):
        for values, count in (([-1, 1], 2), ([-1, -1], 2), ([-1, 2, 1], 3), ([-1], 2), ([-1., 0.], 2)):
            with self.subTest(values=values):
                with self.assertRaisesRegex(ValueError, "parents"):
                    motion._validate_parents(values, count)

    def test_rest_layout_heads_tails_nondegenerate(self):
        for model in ("smplh", "smplx"):
            names, parents = motion._skeleton(model)
            rest = motion._rest_joints(model) @ motion._Y_TO_Z.T
            heads, tails = motion._bone_layout(rest, parents)
            self.assertEqual(heads.shape, (len(names), 3))
            self.assertTrue(np.all(np.linalg.norm(tails - heads, axis=-1) > 1e-4))
            np.testing.assert_array_equal(heads, rest)
            np.testing.assert_allclose(tails[0], rest[3])
            np.testing.assert_allclose(tails[18], rest[20])
            self.assertGreater(tails[15, 2], heads[15, 2])

    def test_rest_basis_conjugation(self):
        rng = np.random.default_rng(9)
        rotations = motion._axis_angle_to_quaternion(rng.normal(size=(7, 52, 3)))
        bases = motion._quaternion_to_matrix(motion._axis_angle_to_quaternion(rng.normal(size=(52, 3))))
        solved = motion._pose_basis_quaternions(rotations, bases)
        np.testing.assert_allclose(bases @ motion._quaternion_to_matrix(solved) @ np.swapaxes(bases, -1, -2),
                                   motion._quaternion_to_matrix(rotations), atol=2e-15)

    def test_chain_fk_rest_basis_matches_smpl_joint_positions(self):
        names, parents = motion._skeleton("smplh")
        joints = motion._rest_joints("smplh")
        rng = np.random.default_rng(3)
        bases = motion._quaternion_to_matrix(motion._axis_angle_to_quaternion(rng.normal(size=(52, 3))))
        rotations = motion._axis_angle_to_quaternion(rng.normal(size=(1, 52, 3)))
        local = motion._quaternion_to_matrix(motion._pose_basis_quaternions(rotations, bases))[0]
        source = motion._quaternion_to_matrix(rotations)[0]
        actual_positions, actual_orientations, expected_positions, globals_ = [], [], [], []
        for i, parent in enumerate(parents):
            if parent < 0:
                actual_positions.append(joints[i])
                expected_positions.append(joints[i])
                actual_orientations.append(bases[i] @ local[i])
                globals_.append(source[i])
            else:
                delta = joints[i] - joints[parent]
                actual_positions.append(actual_positions[parent] + actual_orientations[parent] @ bases[parent].T @ delta)
                actual_orientations.append(actual_orientations[parent] @ bases[parent].T @ bases[i] @ local[i])
                expected_positions.append(expected_positions[parent] + globals_[parent] @ delta)
                globals_.append(globals_[parent] @ source[i])
        np.testing.assert_allclose(actual_positions, expected_positions, atol=2e-15)

    def test_alignment_normalizes_and_centers_with_clearance(self):
        source = np.array([[2, 4, 6], [4, 8, 10]], dtype=float)
        target = np.array([[-1, -2, 0], [1, 2, 2]], dtype=float)
        matrix, scale, offset = motion._alignment_transform(source, target, clearance=.01)
        self.assertAlmostEqual(scale, 1.98/4)
        result = source @ matrix[:3, :3].T + matrix[:3, 3]
        np.testing.assert_allclose(result.mean(axis=0)[:2], [0, 0], atol=1e-14)
        self.assertAlmostEqual(result[0, 2], .01)
        self.assertAlmostEqual(result[1, 2], 1.99)
        np.testing.assert_array_equal(offset, matrix[:3, 3])

    def test_alignment_translation_only_and_invalid_heights(self):
        source = [[2, 4, 6], [4, 8, 10]]
        target = [[-1, -2, 1], [1, 2, 3]]
        matrix, scale, offset = motion._alignment_transform(source, target, height_normalize=False, clearance=0)
        self.assertEqual(scale, 1)
        self.assertEqual(offset[2], -5)
        for bounds, gap in (([[0, 0, 0], [1, 1, 0]], 0), (target, -1), (target, 1), (target, float("nan"))):
            with self.subTest(bounds=bounds, gap=gap):
                with self.assertRaises(ValueError):
                    motion._alignment_transform(source, bounds, clearance=gap)

    def test_pose_hash_measures_pose_without_frame_salt(self):
        first = np.broadcast_to(np.eye(4), (52, 4, 4)).copy()
        hashes = []
        for i in range(7):
            matrices = first.copy()
            matrices[:, 0, 3] += i * .05
            hashes.append(motion._pose_hash(matrices))
        self.assertEqual(len(set(hashes)), 7)
        self.assertEqual(motion._pose_hash(first), motion._pose_hash(first.copy()))
        little = motion._pose_hash(first.astype("<f8"))
        self.assertEqual(little, motion._pose_hash(first.astype(">f8")))
        first[first == 0] = -0.
        self.assertEqual(little, motion._pose_hash(first))

    def test_named_hash_is_independent_of_bone_iteration_order(self):
        matrices = np.broadcast_to(np.eye(4), (3, 4, 4)).copy()
        matrices[:, 0, 3] = [.3, .1, .2]
        names = ["spine1", "pelvis", "left_hip"]
        order = [2, 0, 1]
        self.assertEqual(motion._named_pose_hash(names, matrices),
                         motion._named_pose_hash([names[i] for i in order], matrices[order]))
        with self.assertRaisesRegex(ValueError, "unique bone names"):
            motion._named_pose_hash(["pelvis"] * 3, matrices)

    def test_pose_signature_sorted_mapping_and_preserves_raw_values(self):
        a, b = np.eye(4), np.eye(4)
        a[0, 3], b[0, 3] = .00000049, .00000051
        first = motion.pose_signature({"spine1": b, "pelvis": a})
        second = motion.pose_signature({"pelvis": a.copy(), "spine1": b.copy()})
        self.assertEqual(first["boneNames"], ["pelvis", "spine1"])
        self.assertTrue(motion.poses_equivalent(first, second, pos_tol_m=0, rot_tol_deg=0))
        a[0, 3] = 99
        self.assertAlmostEqual(first["matrices"][0, 0, 3], .00000049)

    def test_pose_equivalence_position_tolerance_boundaries(self):
        matrices = np.eye(4)[None, ...]
        first = motion.pose_signature(matrices)
        for distance, expected in ((.0000999, True), (.0001, True), (.00010001, False)):
            with self.subTest(distance=distance):
                changed = matrices.copy()
                changed[0, 0, 3] = distance
                self.assertEqual(motion.poses_equivalent(first, motion.pose_signature(changed)), expected)
        # Euclidean per-bone error, not three independent coordinate thresholds.
        changed = matrices.copy()
        changed[0, :3, 3] = .00009
        self.assertFalse(motion.poses_equivalent(first, motion.pose_signature(changed)))

    def test_pose_equivalence_rotation_tolerance_boundaries(self):
        matrices = np.eye(4)[None, ...]
        first = motion.pose_signature(matrices)
        for degrees, expected in ((.0999, True), (.1, True), (.10001, False), (180, False)):
            with self.subTest(degrees=degrees):
                changed = matrices.copy()
                changed[0, :3, :3] = motion._quaternion_to_matrix(
                    motion._axis_angle_to_quaternion([0, 0, np.radians(degrees)]))
                self.assertEqual(motion.poses_equivalent(first, motion.pose_signature(changed)), expected)

    def test_pose_equivalence_does_not_compare_quantized_bins(self):
        a, b = np.eye(4)[None, ...], np.eye(4)[None, ...]
        a[0, 0, 3], b[0, 0, 3] = .00000049, .00000051
        first, second = motion.pose_signature(a), motion.pose_signature(b)
        self.assertFalse(np.array_equal(first["quantizedMatrices"], second["quantizedMatrices"]))
        self.assertNotEqual(motion._pose_hash(a), motion._pose_hash(b))
        self.assertTrue(motion.poses_equivalent(first, second))
        self.assertFalse(motion.poses_equivalent(first, second, pos_tol_m=1e-9))

    def test_pose_signature_order_mismatch_scale_and_invalid_data(self):
        first = motion.pose_signature({"pelvis": np.eye(4)})
        other = motion.pose_signature({"spine1": np.eye(4)})
        self.assertFalse(motion.poses_equivalent(first, other))
        other = motion.pose_signature({"pelvis": np.diag([2., 2., 2., 1.])})
        self.assertTrue(motion.poses_equivalent(first, other))
        reflected = motion.pose_signature({"pelvis": np.diag([-1., 1., 1., 1.])})
        with self.assertRaisesRegex(ValueError, "non-reflected"):
            motion.poses_equivalent(first, reflected)
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            motion.poses_equivalent(first, first, pos_tol_m=-1)
        with self.assertRaisesRegex(ValueError, "nonnegative"):
            motion.poses_equivalent(first, first, rot_tol_deg=float("nan"))
        with self.assertRaisesRegex(ValueError, "quantization"):
            motion.pose_signature(np.eye(4)[None, ...], quantization=0)
        with self.assertRaisesRegex(ValueError, "homogeneous"):
            motion.pose_signature(np.zeros((1, 4, 4)))

    def test_mesh_rest_bounds_use_world_transform_and_all_parts(self):
        class Vertices:
            def __init__(self, points):
                self.points = np.asarray(points, dtype=float)
            def __len__(self):
                return len(self.points)
            def foreach_get(self, name, target):
                target[:] = self.points.ravel()
        world = np.diag([2., 3., 4., 1.])
        world[:3, 3] = [10, -1, 2]
        first = SimpleNamespace(data=SimpleNamespace(vertices=Vertices([[0, 0, 0], [1, 2, 3]])), matrix_world=world)
        second = SimpleNamespace(data=SimpleNamespace(vertices=Vertices([[-1, -2, 0], [0, 0, 1]])), matrix_world=np.eye(4))
        np.testing.assert_array_equal(motion._mesh_rest_bounds([first, second]), [[-1, -2, 0], [12, 5, 14]])

    def test_unweighted_count_excludes_non_deform_zero_and_invalid_weights(self):
        bones = [SimpleNamespace(name="pelvis", use_deform=True),
                 SimpleNamespace(name="helper", use_deform=False)]
        rig = SimpleNamespace(data=SimpleNamespace(bones=bones))
        groups = [SimpleNamespace(name="pelvis", index=0), SimpleNamespace(name="helper", index=1)]
        assignments = [[(0, 1.)], [(1, 1.)], [(0, 0.)], [(0, float("nan"))], [(0, -1.)], []]
        vertices = [SimpleNamespace(groups=[SimpleNamespace(group=index, weight=weight) for index, weight in values])
                    for values in assignments]
        obj = SimpleNamespace(vertex_groups=groups, data=SimpleNamespace(vertices=vertices))
        self.assertEqual(motion._unweighted_vertices([obj], rig), 5)

    def test_action_channel_access_legacy_and_layered(self):
        curves = [object(), object()]
        self.assertEqual(motion._action_fcurves(SimpleNamespace(fcurves=curves), None), curves)
        slot = object()
        strip = SimpleNamespace(channelbag=lambda requested: SimpleNamespace(fcurves=curves) if requested is slot else None)
        action = SimpleNamespace(layers=[SimpleNamespace(strips=[strip])])
        self.assertEqual(motion._action_fcurves(action, slot), curves)
        with self.assertRaisesRegex(RuntimeError, "Action channels"):
            motion._action_fcurves(SimpleNamespace(), None)

    def test_no_import_time_blender_dependencies(self):
        module_path = Path(motion.__file__)
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        def imports_at_scope(node):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    continue
                if isinstance(child, ast.Import):
                    yield from (alias.name.split(".")[0] for alias in child.names)
                elif isinstance(child, ast.ImportFrom):
                    yield (child.module or "").split(".")[0]
                yield from imports_at_scope(child)
        self.assertTrue(set(imports_at_scope(tree)).isdisjoint({"bpy", "bmesh", "mathutils"}))
        result = subprocess.run([sys.executable, "-B", "-c",
            "import sys,json;sys.path.insert(0," + repr(str(module_path.parents[1])) + ");"
            "from dsh_blender_kit import human_rig_motion;"
            "print(json.dumps(sorted(set(sys.modules)&{'bpy','bmesh','mathutils'})))"],
            capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [])


@unittest.skipUnless(importlib.util.find_spec("bpy") is not None,
                     "Requires an existing Blender Python runtime; offline suite never launches Blender")
class NativeMotionTests(_MotionFixture, unittest.TestCase):
    def test_native_action_hashes_and_clean_binding(self):
        import bpy
        parsed = self.parse()
        built = motion.build_armature_from_motion(parsed)
        rig = built["armature"]
        self.addCleanup(lambda: bpy.data.objects.remove(rig, do_unlink=True))
        self.assertEqual(built["boneCount"], 52)
        self.assertEqual(built["frameRange"], [1, self.frames])
        self.assertEqual(len(set(built["framePoseHashes"])), self.frames)
        data = bpy.data.meshes.new("OfflineTestMesh")
        data.from_pydata([(-.2, -.1, 0), (.2, -.1, 0), (.2, .1, 0), (-.2, .1, 0),
                          (-.2, -.1, 2), (.2, -.1, 2), (.2, .1, 2), (-.2, .1, 2)], [],
                         [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)])
        obj = bpy.data.objects.new("OfflineTestMesh", data)
        bpy.context.collection.objects.link(obj)
        self.addCleanup(lambda: bpy.data.objects.remove(obj, do_unlink=True))
        aligned = motion.align_mesh_to_rig([obj], rig)
        self.assertTrue(aligned["bound"])
        self.assertEqual(aligned["unweightedVertices"], 0)


if __name__ == "__main__":
    unittest.main()
