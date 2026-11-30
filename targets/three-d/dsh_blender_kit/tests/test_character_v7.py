"""V7 pure-Python contracts; real topology/pose checks live in acceptance."""
import ast
import inspect
from math import isfinite
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dsh_blender_kit import character


class OrganicCharacterContracts(unittest.TestCase):
    def test_public_signatures(self):
        self.assertEqual(str(inspect.signature(character.build_organic_base)),
                         "(height=1.75, proportions=None, *, name='CharacterBody', collection=None, eye_offset_ratio=-0.15)")
        self.assertEqual(str(inspect.signature(character.create_garment_shell)),
                         "(body_obj, *, z_min=None, z_max=None, clearance=0.008, thickness=0.01, name='Garment')")

    def test_package_import_has_no_blender_dependency(self):
        code = "import sys; sys.path.insert(0, " + repr(str(ROOT)) + "); import dsh_blender_kit; assert 'bpy' not in sys.modules; assert 'bmesh' not in sys.modules"
        result = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_top_level_blender_import(self):
        tree = ast.parse(Path(character.__file__).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Import):
                self.assertFalse(any(a.name in {"bpy", "bmesh"} for a in node.names))
            if isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module, {"bpy", "bmesh"})

    def test_realistic_and_stylized_recipes(self):
        for heads in (4, 5, 6, 7.5, 8):
            with self.subTest(heads=heads):
                sections, anchors, p = character._organic_sections(1.75, {"heads": heads})
                self.assertEqual(len(sections), 8)
                self.assertEqual(p["heads"], heads)
                self.assertEqual(anchors["head_tip"][2], 1.75)
                for _, _, profile, _ in sections:
                    self.assertTrue(all(isfinite(v) for row in profile for v in row))
                    self.assertTrue(all(row[1] > 0 and row[2] > 0 for row in profile))
                head = next(row[2] for row in sections if row[0] == "Head")
                self.assertAlmostEqual(head[-1][0], 1.75)
                self.assertAlmostEqual(head[0][0], 1.75 - .98 * 1.75 / heads)

    def test_uniform_scaling_recipe(self):
        small, _, _ = character._organic_sections(1)
        large, _, _ = character._organic_sections(3)
        for a, b in zip(small, large):
            for ar, br in zip(a[2], b[2]):
                for x, y in zip(ar, br):
                    self.assertAlmostEqual(y, x * 3)
            for x, y in zip(a[3], b[3]):
                self.assertAlmostEqual(y, x * 3)

    def test_contour_interpolation_is_positive_and_bounded(self):
        sections, _, _ = character._organic_sections(1.75)
        for label, _, profile, _ in sections:
            with self.subTest(label=label):
                dense = character._contour_samples(profile)
                self.assertEqual(len(dense), (len(profile) - 1) * 6 + 1)
                self.assertEqual(dense[0], profile[0])
                self.assertEqual(dense[-1], profile[-1])
                self.assertTrue(all(row[1] > 0 and row[2] > 0 for row in dense))
                for channel in range(1, 4):
                    self.assertGreaterEqual(min(row[channel] for row in dense), min(row[channel] for row in profile) - 1e-12)
                    self.assertLessEqual(max(row[channel] for row in dense), max(row[channel] for row in profile) + 1e-12)

    def test_facial_planes_are_shallow_symmetric_and_integrated(self):
        for x in (0, .1, .2, .35):
            for z in (.2, .32, .43, .51, .59, .86):
                relief = character._facial_relief(x, z)
                self.assertAlmostEqual(relief, character._facial_relief(-x, z))
                self.assertLess(abs(relief), .13)
        self.assertGreater(character._facial_relief(0, .51), character._facial_relief(.3, .51))
        self.assertGreater(character._facial_relief(.17, .32), character._facial_relief(.17, .43))

    @staticmethod
    def _face_probe(height, heads=7.5):
        # Native Blender/BVH regression measures the real surface. This pure
        # probe isolates normal normalization, units and centre offset logic.
        hh = height / heads
        def ray_cast(origin, direction):
            assert direction == (0, 1, 0)
            return True, (origin[0], -.4 * hh, origin[2]), (origin[0] / hh, -2, .1), 0
        return ray_cast

    def test_eye_anchor_names_and_outward_normals(self):
        eyes, normals, radius, offset = character._eye_surface_anchors(1.75, 7.5, self._face_probe(1.75))
        self.assertEqual(set(eyes), {"eye.L", "eye.R"})
        self.assertEqual(set(normals), set(eyes))
        self.assertGreater(eyes["eye.L"][0], 0)
        self.assertLess(eyes["eye.R"][0], 0)
        for normal in normals.values():
            self.assertAlmostEqual(sum(v * v for v in normal), 1)
            self.assertLess(normal[1], 0)
        self.assertAlmostEqual(radius, 1.75 / 7.5 * .05)
        self.assertAlmostEqual(offset, radius * -.15)

    def test_eye_centres_default_slightly_inside_socket_bed(self):
        probe = self._face_probe(1.75)
        eyes, _, radius, _ = character._eye_surface_anchors(1.75, 7.5, probe)
        for side, sign in (("L", 1), ("R", -1)):
            seed = (sign * 1.75 / 7.5 * .17, -1.75 / 7.5, 1.75 - 1.75 / 7.5 * .44)
            _, surface, normal, _ = probe(seed, (0, 1, 0))
            delta = [eyes["eye." + side][i] - surface[i] for i in range(3)]
            distance = sum(v * v for v in delta) ** .5
            self.assertLess(sum(a * b for a, b in zip(delta, normal)), 0)
            self.assertAlmostEqual(distance, .00175)
            self.assertLess(distance, radius)
            self.assertAlmostEqual(distance / radius, .15)

    def test_eye_offset_ratio_supports_signed_depth_and_legacy_placement(self):
        for ratio in (-.5, -.15, 0, .15, .5):
            eyes, normals, radius, offset = character._eye_surface_anchors(
                1.75, 7.5, self._face_probe(1.75), ratio)
            self.assertAlmostEqual(offset, radius * ratio)
            for key in eyes:
                restored = [eyes[key][i] - normals[key][i] * offset for i in range(3)]
                self.assertAlmostEqual(restored[1], -.4 * 1.75 / 7.5)
        for invalid in (None, 'bad', float('nan'), float('inf'), -.51, .51):
            with self.subTest(value=invalid), self.assertRaisesRegex(ValueError, 'eye_offset_ratio'):
                character.build_organic_base(eye_offset_ratio=invalid)

    def test_eye_anchors_scale_with_height_and_head_proportion(self):
        baseline = character._eye_surface_anchors(1.75, 7.5, self._face_probe(1.75))
        for height in (1.60, 1.95):
            eyes, normals, radius, offset = character._eye_surface_anchors(height, 7.5, self._face_probe(height))
            with self.subTest(height=height):
                self.assertAlmostEqual(radius / baseline[2], height / 1.75)
                self.assertAlmostEqual(offset / baseline[3], height / 1.75)
                for key in eyes:
                    for small, large in zip(baseline[0][key], eyes[key]):
                        self.assertAlmostEqual(large, small * height / 1.75)
                    for a, b in zip(baseline[1][key], normals[key]):
                        self.assertAlmostEqual(a, b)
        for heads in (4, 7.5, 12):
            _, _, radius, offset = character._eye_surface_anchors(1.75, heads, self._face_probe(1.75, heads))
            self.assertAlmostEqual(radius, 1.75 / heads * .05)
            self.assertAlmostEqual(offset, radius * -.15)

    def test_eye_projection_miss_fails_instead_of_floating_fallback(self):
        for result in ((False, (0, 0, 0), (0, 0, 0), -1),
                       (True, (0, 0, 0), (0, 0, 0), 0)):
            with self.subTest(result=result), self.assertRaisesRegex(RuntimeError, "head surface"):
                character._eye_surface_anchors(1.75, 7.5, lambda *args: result)

    def test_eye_anchors_are_fitted_after_final_mesh_update(self):
        source = inspect.getsource(character.build_organic_base)
        self.assertLess(source.index('bpy.ops.object.modifier_apply'), source.index('_eye_surface_anchors('))
        self.assertLess(source.index('vertex.co.z ='), source.index('_eye_surface_anchors('))
        self.assertLess(source.index('obj.data.update()'), source.index('_eye_surface_anchors('))
        sync = source.index('bpy.context.view_layer.update()', source.index('obj.data.update()'))
        self.assertLess(sync, source.index('_eye_surface_anchors('))
        self.assertLess(source.index('_eye_surface_anchors('), source.index('anchors.update(eye_anchors)'))
        self.assertIn('obj["kit.eye_radius"] = eye_radius', source)
        self.assertIn('obj["kit.eye_normals"]', source)

    def test_eyelid_annulus_has_an_untouched_socket_bed_and_compact_support(self):
        # Units are globe radii. The centre and projection bed must not move.
        for u, v in ((0, 0), (.4, 0), (0, .4), (.2, .2), (3, 0), (0, 3)):
            self.assertEqual(character._eyelid_relief(u, v), 0)
        self.assertGreater(character._eyelid_relief(0, .7), .5)
        self.assertLess(character._eyelid_relief(0, 1), character._eyelid_relief(0, .7))
        self.assertGreater(character._eyelid_relief(1.3, 0), 0)
        self.assertGreater(character._eyelid_relief(0, .7), character._eyelid_relief(0, -.7))
        self.assertGreater(character._eyelid_relief(0, .7), character._eyelid_relief(.7, 0))
        for u in (0, .2, .7, 1, 1.4, 2.4, 4):
            for v in (0, .3, .8, 1.2, 2.1):
                relief = character._eyelid_relief(u, v)
                self.assertTrue(isfinite(relief))
                self.assertGreaterEqual(relief, 0)
                self.assertLessEqual(relief, 1.50)
                self.assertAlmostEqual(relief, character._eyelid_relief(-u, v))

    def test_eyelid_section_blends_without_a_position_or_slope_jump(self):
        for ratio in (-.5, -.15, 0, .5):
            outer = .80 + 1.5 * (ratio + .66)
            samples = ((lambda x: character._eyelid_relief(x, 0, offset_ratio=ratio), (.88, 1.32, outer)),
                       (lambda x: character._eyelid_relief(0, x, offset_ratio=ratio), (.55, .65, .80, outer)))
            for sample, joins in samples:
                for q in joins:
                    eps = 1e-6
                    self.assertLess(abs(sample(q + eps) - sample(q - eps)), 1e-5)
                    left = (sample(q) - sample(q - eps)) / eps
                    right = (sample(q + eps) - sample(q)) / eps
                    self.assertLess(abs(left - right), .001)

    def test_eyelid_skin_follows_globe_envelope_despite_loft_depth_variation(self):
        for ratio in (-.5, -.15, 0, .5):
            target = ratio + .06 + (1 - .7**2)**.5
            for depth in (-.4, -.1, 0, .1, .4):
                self.assertAlmostEqual(depth + character._eyelid_relief(0, .7, depth, ratio), target)
                self.assertEqual(character._eyelid_relief(0, 0, depth, ratio), 0)
                self.assertEqual(character._eyelid_relief(3, 0, depth, ratio), 0)

    def test_eyelids_refine_existing_closed_skin_after_voxel_smoothing(self):
        sculpt = inspect.getsource(character._sculpt_eyelids)
        source = inspect.getsource(character.build_organic_base)
        self.assertIn('bmesh.ops.subdivide_edges', sculpt)
        self.assertNotIn('bmesh.ops.delete', sculpt)
        self.assertNotIn('bpy.data.objects.new', sculpt)
        self.assertLess(source.index('bmesh.ops.smooth_vert'), source.index('_reapply_facial_relief(obj'))
        self.assertLess(source.index('vertex.co.z ='), source.index('_reapply_facial_relief(obj'))
        self.assertLess(source.index('_reapply_facial_relief(obj'), source.index('_eye_surface_anchors('))
        self.assertLess(source.index('_sculpt_eyelids('), source.rindex('_eye_surface_anchors('))
        self.assertIn('for _ in range(6):', source)
        self.assertNotIn('for _ in range(12):', source)
        relief = inspect.getsource(character._reapply_facial_relief)
        self.assertIn('vertex.normal.y', relief)
        self.assertIn('vertex.co += vertex.normal', relief)
        self.assertIn('_facial_relief(vertex.co.x / hh, below_crown)', relief)
        self.assertLess(source.rindex('_eye_surface_anchors('), source.index('anchors.update(eye_anchors)'))

    def test_eye_landmarks_preserve_existing_rig_contract(self):
        _, anchors, _ = character._organic_sections(1.75)
        before = dict(anchors)
        eyes, _, _, _ = character._eye_surface_anchors(1.75, 7.5, self._face_probe(1.75))
        anchors.update(eyes)
        self.assertEqual(len(anchors), 24)
        self.assertTrue(all(anchors[key] == value for key, value in before.items()))
        specs = character._bone_specs()
        self.assertEqual(len(specs), 19)
        required = {key for _, head, tail, _ in specs for key in (head, tail)}
        self.assertTrue(required <= set(before))
        self.assertFalse(required & set(eyes))

    def test_body_has_waist_chest_and_neck_contours(self):
        sections, _, _ = character._organic_sections(1.75)
        torso = sections[0][2]
        self.assertLess(torso[3][1], torso[2][1])
        self.assertLess(torso[3][1], torso[5][1])
        self.assertLess(torso[-1][1], torso[6][1] / 2)
        self.assertLess(torso[3][2], torso[5][2])

    def test_palm_wrist_calf_and_instep_are_distinct(self):
        sections, _, _ = character._organic_sections(1)
        arm = next(row[2] for row in sections if row[0] == "Arm.L")
        self.assertLess(arm[7][1], arm[8][1])
        self.assertLess(arm[7][2], arm[1][2])
        leg = next(row[2] for row in sections if row[0] == "Leg.L")
        self.assertGreater(leg[3][2], leg[4][2])
        foot = next(row[2] for row in sections if row[0] == "Foot.L")
        self.assertGreater(foot[2][2], foot[-1][2] * 2)

    def test_hand_wrist_palm_thickness_and_finger_groups(self):
        sections, anchors, _ = character._organic_sections(1)
        arm = next(row[2] for row in sections if row[0] == "Arm.L")
        # The wrist must visibly narrow relative to the distal forearm.
        self.assertLess(arm[7][1], arm[6][1])
        self.assertLess(arm[7][2], arm[6][2])
        # Palm stations regain volume in both depth and vertical thickness.
        self.assertGreaterEqual(arm[9][1], .032)
        self.assertGreaterEqual(arm[10][2], .04)
        features = character._hand_feature_specs(1, anchors, "L")
        fingers = [item for item in features if item[0].startswith("Fingers.")]
        self.assertEqual(len(fingers), 3)
        self.assertEqual(len({round(item[1][1], 5) for item in fingers}), 3)
        self.assertGreater(max(item[1][2] for item in fingers) - min(item[1][2] for item in fingers), .01)
        thumb = next(item for item in features if item[0].startswith("Thumb."))
        self.assertGreater(thumb[2][1], .02)

        for height, proportions in ((0, None), (None, None), (1.75, 42), (-1, None), (float("nan"), None),
                                    (1.75, {"heads": 3}), (1.75, {"heads": 13}),
                                    (1.75, {"leg_length": .85}), (1.75, {"typo": 1})):
            with self.subTest(height=height, proportions=proportions), self.assertRaises(ValueError):
                character.build_organic_base(height, proportions)

    def test_default_garment_interval(self):
        self.assertEqual(character._garment_interval(None, None, 0, 2), (.96, 1.7))
        lower, upper = character._garment_interval(None, None, 3, 5)
        self.assertAlmostEqual(lower, 3.96)
        self.assertAlmostEqual(upper, 4.7)

    def test_explicit_world_garment_interval(self):
        self.assertEqual(character._garment_interval(-1, 3, 0, 2), (-1, 3))
        self.assertEqual(character._garment_interval(.7, 1.4, 0, 2), (.7, 1.4))

    def test_invalid_garment_interval(self):
        for args in ((1, 1, 0, 2), (2, 1, 0, 2), (3, 4, 0, 2),
                     (-2, -1, 0, 2), (float("nan"), 1, 0, 2),
                     (0, float("inf"), 0, 2), (None, None, 1, 1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                character._garment_interval(*args)

    def test_invalid_garment_object(self):
        for obj in (None, [], SimpleNamespace(type="EMPTY"),
                    [SimpleNamespace(type="MESH"), SimpleNamespace(type="MESH")],
                    SimpleNamespace(type="MESH", mode="EDIT")):
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                character.create_garment_shell(obj)

    def test_invalid_garment_distance(self):
        for key in ("clearance", "thickness"):
            for value in (0, -1, float("nan"), float("inf")):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    character.create_garment_shell(None, **{key: value})

    def test_garment_solidify_keeps_outward_thickness_without_miter_amplification(self):
        # Execute the native modifier configuration without requiring bpy.
        # Real concave geometry is covered by blender-v7-garment-clearance.mjs.
        tree = ast.parse(inspect.getsource(character.create_garment_shell))
        assignments = [node for node in ast.walk(tree)
                       if isinstance(node, ast.Assign)
                       and any(isinstance(child, ast.Attribute)
                               and isinstance(child.value, ast.Name)
                               and child.value.id == "solid"
                               for target in node.targets for child in ast.walk(target))]
        self.assertGreaterEqual(len(assignments), 3)
        code = compile(ast.Module(body=assignments, type_ignores=[]), "garment-solidify", "exec")
        for thickness in (1e-7, .001, .01, .024, .1):
            with self.subTest(thickness=thickness):
                solid = SimpleNamespace()
                exec(code, {"solid": solid, "thickness": thickness})
                self.assertEqual(solid.thickness, thickness)
                self.assertEqual(solid.offset, 1.0)
                self.assertFalse(solid.use_even_offset)
                self.assertTrue(solid.use_quality_normals)

    def test_garment_raw_offset_preserves_tiny_and_large_clearances(self):
        # Guard against replacing the defect with a hidden clearance clamp.
        tree = ast.parse(inspect.getsource(character.create_garment_shell))
        offset = next(node for node in ast.walk(tree)
                      if isinstance(node, ast.For)
                      and isinstance(node.iter, ast.Attribute)
                      and isinstance(node.iter.value, ast.Name)
                      and node.iter.value.id == "bm" and node.iter.attr == "verts")
        code = compile(ast.Module(body=[offset], type_ignores=[]), "garment-offset", "exec")

        class UnitNormal:
            def __mul__(self, distance):
                return distance

        for clearance in (1e-7, .0001, .004, .008, .012, .016, .024, .1):
            with self.subTest(clearance=clearance):
                vertex = SimpleNamespace(co=0.0, normal=UnitNormal())
                exec(code, {"bm": SimpleNamespace(verts=[vertex]), "clearance": clearance})
                self.assertTrue(isfinite(vertex.co))
                self.assertEqual(vertex.co, clearance)

    def test_collar_converges_to_chest_at_top(self):
        self.assertEqual(character._collar_weight(0, 1.5, 1.5, 1.75, .25), 1)
        self.assertEqual(character._collar_weight(0, 1.3, 1.5, 1.75, .25), 0)
        self.assertEqual(character._collar_weight(.24, 1.5, 1.5, 1.75, .25), 0)
        self.assertEqual(character._collar_weight(-.24, 1.5, 1.5, 1.75, .25), 0)
        mid = character._collar_weight(0, 1.5 - 1.75 * .055 / 2, 1.5, 1.75, .25)
        self.assertAlmostEqual(mid, .5)

    def test_existing_blockout_and_anchor_contract_remains(self):
        self.assertEqual(str(inspect.signature(character.humanoid_blockout)),
                         "(height=1.75, proportions=None, *, name='Humanoid', collection=None)")
        anchors, _ = character._anchor_positions(1.75)
        self.assertEqual(len(anchors), 22)
        self.assertEqual(len(character._bone_specs()), 19)


if __name__ == "__main__":
    unittest.main()
