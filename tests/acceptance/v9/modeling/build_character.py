"""Background-Blender V9 character study builder.

Run:
  blender -b --factory-startup --python build_character.py -- --target realistic --out DIR

Produces editable geometry, a real Blender scene and neutral-light ortho views.
This is a technical candidate, not evidence of visual or user acceptance.
"""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'targets/three-d'))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bpy
from mathutils import Vector
import dsh_blender_kit as kit


def clear_scene():
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    for blocks in (bpy.data.meshes, bpy.data.curves, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for block in list(blocks):
            if block.users == 0:
                blocks.remove(block)


def rgba(h):
    h = h.lstrip('#')
    srgb = [int(h[i:i+2], 16) / 255 for i in (0, 2, 4)]
    return tuple(c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in srgb)


def mat(name, color, rough=.55, metal=0.0, kind='paint'):
    if kind == 'skin':
        return kit.material.pbr_skin(name=name, base_color=rgba(color), roughness=rough)
    if kind == 'fabric':
        return kit.material.pbr_fabric(name=name, base_color=rgba(color), roughness=rough)
    if kind == 'metal':
        return kit.material.pbr_metal(name=name, base_color=rgba(color), roughness=rough)
    if kind == 'hair':
        m = kit.material.pbr_painted(name=name, base_color=rgba(color), roughness=rough, metallic=metal)
        return m
    return kit.material.pbr_painted(name=name, base_color=rgba(color), roughness=rough, metallic=metal)


def assign(obj, material):
    obj.data.materials.clear()
    obj.data.materials.append(material)
    return obj


def ellipsoid(name, center, radii, material, segments=24, rings=16):
    obj = kit.geo.make_sphere(1.0, segments, rings, name=name, location=center)
    obj.scale = radii
    assign(obj, material)
    return obj


def beam(name, a, b, radius, material, segments=12):
    a, b = Vector(a), Vector(b)
    delta = b - a
    obj = kit.geo.make_cylinder(radius, delta.length, segments, name=name, location=(a + b) / 2)
    obj.rotation_mode = 'QUATERNION'
    obj.rotation_quaternion = Vector((0, 0, 1)).rotation_difference(delta.normalized())
    assign(obj, material)
    return obj


def ring(z, rx, ry, cx=0.0, cy=0.0, n=32):
    return [(cx + rx * math.cos(2 * math.pi * i / n),
             cy + ry * math.sin(2 * math.pi * i / n), z) for i in range(n)]


def loft(name, sections, material):
    obj = kit.geo.loft_sections(sections, name=name)
    kit.qa.recalc_normals_outside(obj)
    assign(obj, material)
    return obj


def arms_down(body, height, proportions):
    """Bake an adducted rest silhouette on the sculpt base (not rig-ready)."""
    p = {'heads': 7.5, 'shoulder_width': .25, 'hip_width': .18, 'torso_depth': .14,
         'arm_length': .34, 'leg_length': .52}
    p.update(proportions)
    head_h = height / p['heads']
    shoulder_z = height - head_h * 1.15 - height * .035
    pivot_x = height * p['shoulder_width'] / 2
    angle = math.radians(72)
    for side, sign in (('L', 1), ('R', -1)):
        pivot = Vector((sign * pivot_x, 0, shoulder_z))
        side_angle = sign * angle
        for v in body.data.vertices:
            world = body.matrix_world @ v.co
            if sign * (world.x - pivot.x) > 0.015:
                rel = world - pivot
                ca, sa = math.cos(side_angle), math.sin(side_angle)
                x = rel.x * ca + rel.z * sa
                z = -rel.x * sa + rel.z * ca
                world = pivot + Vector((x, rel.y, z))
                v.co = body.matrix_world.inverted() @ world
    body.data.update()


def make_body(target, variant):
    if target == 'realistic':
        height = 1.68
        p = {'heads': 7.3, 'shoulder_width': .25, 'hip_width': .20, 'torso_depth': .14, 'arm_length': .34, 'leg_length': .53}
    else:
        height = 1.52
        p = {'heads': 6.3, 'shoulder_width': .225, 'hip_width': .19, 'torso_depth': .135, 'arm_length': .35, 'leg_length': .51}
    body = kit.character.build_organic_base(height=height, proportions=p, name='Body')
    body['kit.asset'] = target
    arms_down(body, height, p)
    return body, height, p


def add_human_face(body, height, heads, anime=False):
    anchors = body['kit.anchors']
    r = float(body['kit.eye_radius'])
    head_h = height / heads
    eye_z = (body.matrix_world @ Vector(anchors['eye.L'])).z
    sx = abs((body.matrix_world @ Vector(anchors['eye.L'])).x)
    white = mat('Eyes.Sclera', '#e8e6e1', .3)
    iris_mat = mat('Eyes.Iris', '#b16a2d' if anime else '#5f4b3b', .22)
    dark = mat('Eyes.Pupil', '#161216', .18)
    eye_scale = 1.25 if anime else .9
    for side, sign in (('L', 1), ('R', -1)):
        x = sign * sx
        # The orb lies slightly forward of the sculpted socket so it remains
        # readable in a neutral clay render, as a stylized assembly.
        # Anchor is the socket-bed centre; move forward just enough for the
        # globe to read while keeping its back half inside the socket.
        anchor_y = (body.matrix_world @ Vector(anchors['eye.L' if side == 'L' else 'eye.R'])).y
        cy = anchor_y - r * .42
        ellipsoid('EyeWhite.' + side, (x, cy, eye_z), (r * eye_scale, r * .56, r * eye_scale), white)
        ellipsoid('Iris.' + side, (x, cy - r * .50, eye_z), (r * (.63 if anime else .48), r * .12, r * (.70 if anime else .52)), iris_mat)
        ellipsoid('Pupil.' + side, (x, cy - r * .59, eye_z), (r * (.28 if anime else .24), r * .06, r * (.33 if anime else .28)), dark)
        if anime:
            ellipsoid('Lash.' + side, (x, cy - r * .54, eye_z + r * .85),
                      (r * .95, r * .12, r * .13), dark, 16, 8)
        # eyebrows and a restrained closed-mouth lip shape
        brow_mat = mat('Face.Brow', '#5a392b', .55)
        ellipsoid('Brow.' + side, (x, cy - r * .36, eye_z + r * (1.9 if anime else 1.55)),
                  (r * 1.10, r * .10, r * .15 if anime else r * .10), brow_mat, 16, 8)
    lip = mat('Face.Lip', '#a85f5b' if anime else '#a56d62', .55)
    ellipsoid('Face.Mouth', (0, cy - r * .10, eye_z - r * (4.1 if anime else 3.7)),
              (r * (1.05 if anime else .90), r * .18, r * .22), lip, 20, 8)
    return eye_z, sx, r


def build_realistic():
    body, H, p = make_body('realistic', 'C')
    skin = body.data.materials[0] if body.data.materials else mat('Skin', '#c9a28d', .55, kind='skin')
    assign(body, mat('Skin.WarmFair', '#d7ad96', .56, kind='skin'))
    eye_z, sx, r = add_human_face(body, H, p['heads'])
    hair = mat('Hair.Chestnut', '#4a2b21', .38)
    hair_dark = mat('Hair.Shadow', '#2e1b17', .42)
    white = mat('Hair.WhiteStreak', '#eee7dd', .35)
    burgundy = mat('Cloth.CardiganBurgundy', '#652e36', .83, kind='fabric')
    shirt = mat('Cloth.ShirtWhite', '#e8e7e2', .78, kind='fabric')
    denim = mat('Cloth.DenimDark', '#2c3542', .86, kind='fabric')
    tights = mat('Cloth.TightsSheer', '#222127', .65, kind='fabric')
    leather = mat('Cloth.BootBrown', '#6c452d', .42)
    belt = mat('Cloth.BeltWhite', '#e6d8c5', .56)
    frame = mat('Glasses.DarkFrame', '#1c1c22', .25, .2)
    head_z = H - H / p['heads'] / 2
    hw = H / p['heads'] * .43
    hd = H / p['heads'] * .47
    # Hair mass: skull cap, back curtain, fringe, and marked white streak.
    ellipsoid('Hair.Cap', (0, .045, head_z + .030), (hw * 1.06, hd * .80, H / p['heads'] * .51), hair)
    loft('Hair.BackLong', [
        ring(head_z + .055, hw * .90, .075, cy=.056),
        ring(head_z - .10, hw * 1.06, .070, cy=.080),
        ring(H * .79, hw * 1.15, .060, cy=.070),
        ring(H * .66, hw * .86, .045, cy=.050),
        ring(H * .58, hw * .22, .022, cy=.044),
    ], hair_dark)
    for i, x in enumerate((-.075, -.035, .0, .04, .078)):
        ellipsoid('Hair.Fringe.%02d' % i, (x, -hd * .70, head_z + .128 - .004 * abs(i - 2)),
                  (hw * .22, .018, .065), hair if i != 3 else white)
    ellipsoid('Hair.WhiteStreak', (-.078, -hd * .74, head_z + .122), (hw * .15, .016, .078), white)
    # Side locks frame the face and reach the collarbone.
    for sign in (-1, 1):
        loft('Hair.SideLock.' + ('L' if sign > 0 else 'R'), [
            ring(head_z + .035, .018, hw * .30, cx=sign * hw * .90, cy=-.025),
            ring(head_z - .12, .022, hw * .26, cx=sign * hw * 1.00, cy=-.040),
            ring(H * .73, .013, .017, cx=sign * hw * .95, cy=-.025),
        ], hair)
    # Round dark glasses: two ring lenses, bridge, temples.
    for sign in (-1, 1):
        tor = kit.geo.make_torus(.033, .0035, 40, 10, name='Glasses.Rim.' + ('L' if sign > 0 else 'R'),
                                 location=(sign * .036, -hd * .92 - .012, eye_z))
        tor.rotation_euler.x = math.radians(90)
        assign(tor, frame)
        beam('Glasses.Temple.' + ('L' if sign > 0 else 'R'),
             (sign * .070, -hd * .90 - .012, eye_z), (sign * .102, .01, eye_z - .006), .003, frame)
    beam('Glasses.Bridge', (-.007, -hd * .92 - .012, eye_z + .006),
         (.007, -hd * .92 - .012, eye_z + .006), .003, frame)
    # Layered clothing: white shirt, open-front-look cardigan, belt, skirt,
    # tights and boots. All remain independent editable objects.
    shoulder_z = H - H / p['heads'] * 1.15 - H * .035
    loft('Cloth.Shirt', [
        ring(H * .565, .142, .102, cy=.002), ring(H * .70, .162, .112, cy=.0),
        ring(H * .80, .178, .124, cy=.0), ring(shoulder_z + .025, .188, .102, cy=.0),
    ], shirt)
    loft('Cloth.Cardigan', [
        ring(H * .535, .174, .122, cy=.008), ring(H * .70, .197, .135, cy=.010),
        ring(H * .80, .214, .145, cy=.010), ring(shoulder_z + .030, .213, .119, cy=.006),
        ring(shoulder_z + .052, .115, .082, cy=.004),
    ], burgundy)
    # Front opening exposes the shirt centre.
    loft('Cloth.ShirtPlacket', [
        ring(H * .568, .047, .012, cy=-.116), ring(H * .82, .053, .012, cy=-.114),
    ], shirt)
    for i in range(5):
        ellipsoid('Cloth.ShirtButton.%d' % i, (0, -.132, H * (.60 + i * .045)), (.008, .005, .008), belt)
    # Sleeves follow the adducted arms, slightly variable to read as cloth.
    for side, sign in (('L', 1), ('R', -1)):
        a = Vector((sign * .173, 0, shoulder_z + .005))
        elbow = Vector((sign * .31, 0, H * .63))
        b = Vector((sign * .36, 0, H * .515))
        beam('Cloth.SleeveUpper.' + side, a, elbow, .075, burgundy, 20)
        beam('Cloth.SleeveLower.' + side, elbow, b, .063, burgundy, 20)
        ellipsoid('Cloth.SleeveShoulder.' + side, a, (.090, .082, .086), burgundy)
        ellipsoid('Cloth.Cuff.' + side, b, (.048, .050, .054), shirt)
    # Waist belt, denim skirt with modest flare, tights and lace boots.
    loft('Cloth.Belt', [ring(H * .537, .161, .111, cy=.0), ring(H * .552, .159, .110, cy=.0)], belt)
    loft('Cloth.Skirt', [
        ring(H * .555, .166, .116, cy=.002), ring(H * .50, .198, .142, cy=.0),
        ring(H * .405, .232, .173, cy=.0), ring(H * .385, .237, .177, cy=.0),
    ], denim)
    for side, sign in (('L', 1), ('R', -1)):
        x = sign * H * p['hip_width'] * .34
        beam('Cloth.Tight.' + side, (x, 0, H * .42), (x, 0, H * .08), .091, tights, 20)
        ellipsoid('Cloth.BootShaft.' + side, (x, -.015, H * .115), (.061, .068, .097), leather)
        ellipsoid('Cloth.BootFoot.' + side, (x, -.070, H * .044), (.067, .127, .046), leather)
        for k in range(4):
            beam('Cloth.BootLace.%s.%d' % (side, k), (x - .04, -.090, H * .068 + k * .024),
                 (x + .04, -.090, H * .068 + k * .024), .004, belt, 6)
    # Eyes remain independent and are placed before hair to preserve visibility.
    return body, H, p


def build_anime():
    body, H, p = make_body('anime', 'C')
    assign(body, mat('Skin.AnimePorcelain', '#f0c9b4', .61, kind='skin'))
    eye_z, sx, r = add_human_face(body, H, p['heads'], anime=True)
    orange = mat('Hair.SunsetOrange', '#c65e20', .42)
    orange_hi = mat('Hair.GoldOrange', '#e27a2c', .39)
    orange_dk = mat('Hair.BurntOrange', '#8e3e18', .46)
    white = mat('Cloth.DressIvory', '#ede9df', .77, kind='fabric')
    white2 = mat('Cloth.RuffleWhite', '#f6f1e7', .72, kind='fabric')
    black = mat('Cloth.WaistBlack', '#201d21', .55, kind='fabric')
    gold = mat('Metal.GoldTrim', '#c79945', .34, metal=.6, kind='metal')
    floral = mat('Cloth.EmbroiderOrange', '#d96a2b', .58, kind='fabric')
    boot = mat('Cloth.BootIvory', '#d7cdbc', .48)
    head_z = H - H / p['heads'] / 2
    hw, hd = H / p['heads'] * .43, H / p['heads'] * .46
    # Long back hair volume down to calf, with layered tapered sections.
    loft('Hair.BackLong', [
        ring(head_z + .055, hw * 1.05, .078, cy=.052),
        ring(head_z - .09, hw * 1.20, .075, cy=.085),
        ring(H * .76, hw * 1.45, .066, cy=.092),
        ring(H * .51, hw * 1.30, .060, cy=.100),
        ring(H * .30, hw * .83, .035, cy=.098),
        ring(H * .20, hw * .35, .022, cy=.100),
    ], orange)
    ellipsoid('Hair.Cap', (0, .040, head_z + .045), (hw * 1.08, hd * .86, H / p['heads'] * .55), orange)
    for i, x in enumerate((-.093, -.06, -.025, .010, .045, .08)):
        ellipsoid('Hair.Bang.%02d' % i, (x, -hd * .66 + abs(x) * .16, head_z + .118 - abs(x) * .08),
                  (hw * .24, .022, .074 if abs(x) < .07 else .082), orange_hi if i % 2 else orange)
    for sign in (-1, 1):
        loft('Hair.SideLong.' + ('L' if sign > 0 else 'R'), [
            ring(head_z + .035, .021, .043, cx=sign * hw * .95, cy=-.020),
            ring(H * .75, .030, .050, cx=sign * hw * 1.12, cy=-.035),
            ring(H * .48, .025, .042, cx=sign * hw * 1.05, cy=-.010),
            ring(H * .31, .011, .019, cx=sign * hw * .90, cy=.010),
        ], orange_dk)
    # Large stylized amber eyes have white highlights.
    hi = mat('Eyes.Highlight', '#fff7e8', .18)
    for sign in (-1, 1):
        ellipsoid('Eye.Glint.' + ('L' if sign > 0 else 'R'),
                  (sign * sx - .007, -.112, eye_z + .010), (r * .22, .006, r * .25), hi, 12, 8)
    # White long gown: fitted bodice and layered floor-length skirt.
    shoulder_z = H - H / p['heads'] * 1.15 - H * .035
    loft('Cloth.GownBodice', [
        ring(H * .59, .118, .090), ring(H * .72, .137, .104),
        ring(H * .81, .155, .110), ring(shoulder_z + .015, .160, .091),
    ], white)
    for side, sign in (('L', 1), ('R', -1)):
        a = (sign * .154, 0, shoulder_z + .005)
        elbow = (sign * .275, 0, H * .61)
        b = (sign * .33, 0, H * .50)
        ellipsoid('Cloth.PuffSleeve.' + side, (sign * .188, 0, shoulder_z - .030), (.092, .092, .102), white2)
        beam('Cloth.SleeveUpper.' + side, a, elbow, .071, white2, 16)
        beam('Cloth.SleeveLower.' + side, elbow, b, .057, white2, 16)
        ellipsoid('Cloth.Cuff.' + side, b, (.050, .046, .030), white2)
        for k in range(3):
            ellipsoid('Cloth.CuffLace.%s.%d' % (side, k), (b[0] + sign * (.016 * k), -.038, b[2] - .018 * k),
                      (.017, .010, .017), floral)
    loft('Cloth.GownSkirt', [
        ring(H * .61, .135, .105), ring(H * .55, .205, .156),
        ring(H * .39, .287, .225), ring(H * .22, .365, .290),
        ring(H * .135, .399, .322), ring(H * .115, .405, .327),
    ], white)
    loft('Cloth.SkirtOverlayer', [
        ring(H * .57, .160, .123), ring(H * .45, .274, .213), ring(H * .32, .354, .281),
        ring(H * .22, .392, .310),
    ], white2)
    loft('Cloth.SkirtHemRuffle', [
        ring(H * .135, .413, .335), ring(H * .12, .424, .344),
        ring(H * .105, .407, .328), ring(H * .095, .415, .335),
    ], white2)
    # Black waist panel, orange ribbon tails, gold buttons and chain.
    loft('Cloth.WaistPanel', [
        ring(H * .635, .143, .112, cy=.002), ring(H * .58, .140, .110, cy=.002),
        ring(H * .54, .166, .132, cy=.002),
    ], black)
    for sign in (-1, 1):
        loft('Cloth.Ribbon.%s' % ('L' if sign > 0 else 'R'), [
            ring(H * .54, .036, .009, cx=sign * .075, cy=-.127),
            ring(H * .37, .040, .009, cx=sign * .105, cy=-.209),
            ring(H * .22, .036, .008, cx=sign * .125, cy=-.277),
        ], floral if sign > 0 else black)
        ellipsoid('Cloth.RibbonTassel.' + ('L' if sign > 0 else 'R'),
                  (sign * .125, -.281, H * .197), (.017, .011, .027), gold)
    for k in range(4):
        ellipsoid('Metal.WaistButton.%d' % k, (-.045 + k * .030, -.119, H * .585), (.008, .006, .008), gold)
    # Collar flower, bow and sunflower hair ornament built from editable parts.
    flower_petals = 10
    for ring_z in (1,):
        for i in range(flower_petals):
            a = 2 * math.pi * i / flower_petals
            x, z = .023 * math.cos(a), .023 * math.sin(a)
            ellipsoid('Flower.Collar.Petal.%02d' % i, (x, -.126, H * .807 + z),
                      (.012, .007, .021), floral, 12, 8)
    ellipsoid('Flower.Collar.Center', (0, -.134, H * .807), (.012, .008, .012), gold, 12, 8)
    for sign in (-1, 1):
        ellipsoid('Cloth.BowCollar.' + ('L' if sign > 0 else 'R'), (sign * .055, -.119, H * .785),
                  (.050, .015, .026), black, 16, 8)
    # Sunflower on character left side of head (viewer right).
    cx, cz = hw * 1.05, head_z + .088
    for i in range(12):
        a = 2 * math.pi * i / 12
        ellipsoid('Flower.Hair.Petal.%02d' % i, (cx + .027 * math.cos(a), -.054, cz + .027 * math.sin(a)),
                  (.014, .009, .024), floral, 12, 8)
    ellipsoid('Flower.Hair.Center', (cx, -.065, cz), (.022, .012, .022), black, 16, 8)
    for sign in (-1, 1):
        beam('Cloth.HairRibbon.' + ('L' if sign > 0 else 'R'), (cx, -.054, cz - .025),
             (cx + sign * .030, -.045, cz - .12), .009, gold, 6)
    # Pale ankle boots with dark brown lacing, partly under the skirt.
    for side, sign in (('L', 1), ('R', -1)):
        x = sign * H * p['hip_width'] * .34
        ellipsoid('Cloth.BootShaft.' + side, (x, -.004, H * .082), (.056, .061, .089), boot)
        ellipsoid('Cloth.BootFoot.' + side, (x, -.056, H * .031), (.060, .112, .039), boot)
        for k in range(3):
            beam('Cloth.BootLace.%s.%d' % (side, k), (x - .033, -.070, H * .050 + k * .023),
                 (x + .033, -.070, H * .050 + k * .023), .0035, orange_dk, 6)
    return body, H, p


def look_at(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat('-Z', 'Y').to_euler()


def render_set(out, target, H):
    scene = bpy.context.scene
    is_scene = target in {'classroom', 'dorm-interior', 'dorm-building', 'canteen', 'sports-field', 'teaching-building'}
    scene.render.engine = next(e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE') if e in
                               [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items])
    scene.render.resolution_x = 720 if not is_scene else 1280
    scene.render.resolution_y = 1080 if not is_scene else 720
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.film_transparent = True
    scene.render.image_settings.color_depth = '8'
    try:
        scene.eevee.taa_render_samples = 32
    except AttributeError:
        pass
    scene.view_settings.view_transform = 'AgX'
    scene.view_settings.look = 'AgX - Medium High Contrast'
    kit.lookdev.clean_world_bg(color=(.32, .34, .38), strength=.8)
    # Neutral studio lights; all image comparisons use this same rig.
    for role, pos, energy, size in [
        ('Key', (-2.5, -4, 3.4), 420, 2.0), ('Fill', (2.6, -3.5, 2.4), 220, 2.5),
        ('Rim', (.5, 2.7, 3.4), 300, 1.6)]:
        data = bpy.data.lights.new('Studio.' + role, 'AREA')
        data.energy, data.size, data.color = energy, size, (1, .95, .9) if role == 'Key' else (.9, .95, 1)
        light = bpy.data.objects.new('Studio.' + role, data)
        scene.collection.objects.link(light)
        light.location = pos
        look_at(light, (0, 0, H * .55 if not is_scene else 1.2))
    cam_data = bpy.data.cameras.new('StudyCamera')
    cam = bpy.data.objects.new('StudyCamera', cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam_data.type = 'ORTHO'
    center_z = H * .5 if not is_scene else 1.2
    if not is_scene:
        cam_data.ortho_scale = H * 1.10
        dist = 5
        views = {
            'front': ((0, -dist, center_z), (0, 0, center_z)),
            'side': ((dist, 0, center_z), (0, 0, center_z)),
            'back': ((0, dist, center_z), (0, 0, center_z)),
            'iso_3_4': ((dist * .62, -dist * .78, center_z + H * .12), (0, 0, center_z)),
        }
        for name, (loc, at) in views.items():
            cam.location = loc
            look_at(cam, at)
            scene.render.filepath = str(out / (name + '.png'))
            bpy.ops.render.render(write_still=True)
        # Close-up re-uses a tighter ortho scale and same lighting.
        cam.location = (0, -dist, H - H / 7.3 * .5)
        look_at(cam, (0, 0, H - H / 7.3 * .5))
        cam_data.ortho_scale = H / 7.3 * 2.5
        scene.render.filepath = str(out / 'face.png')
        bpy.ops.render.render(write_still=True)
    else:
        cam_data.type = 'PERSP'
        classroom_views = [
            ('iso', (10, -12, 8.8), (0, 0, 1.1), 42),
            ('top', (0, -1, 16), (0, 0, .8), 46),
            ('low', (-2.5, -8.5, 2.0), (0, 0, 1.45), 28),
            ('closeup', (3.4, -4.8, 3.0), (1.2, .6, 1.55), 58),
        ]
        for name, loc, target, lens in classroom_views:
            cam.location = loc
            look_at(cam, target)
            cam_data.lens = lens
            scene.render.filepath = str(out / (name + '.png'))
            bpy.ops.render.render(write_still=True)


def main():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument('--target', choices=['realistic', 'anime', 'classroom', 'dorm-interior', 'dorm-building',
                                             'canteen', 'sports-field', 'teaching-building'], required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--variant', default='C')
    opt = parser.parse_args(args)
    out = opt.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    clear_scene()
    if opt.variant == 'A':
        H = 1.68
        p = {'heads': 7.3, 'shoulder_width': .25, 'hip_width': .20, 'torso_depth': .14,
             'arm_length': .34, 'leg_length': .53}
        root = kit.character.humanoid_blockout(height=H, proportions=p, name='ArmA_Blockout')
        base = mat('ArmA.Clay', '#bfb4a7', .8)
        for obj in bpy.context.scene.objects:
            if obj.type == 'MESH':
                assign(obj, base)
        report = {'proportions': p, 'height': H, 'arm': 'A', 'notes': 'humanoid_blockout proxy'}
    elif opt.variant == 'B':
        H = 1.68
        ref = ROOT / 'docs/internal/blender-agent/v9-input/front.png'
        image = bpy.data.images.load(str(ref))
        aspect = image.size[0] / image.size[1]
        width = H * aspect
        verts = [(-width / 2, 0, 0), (width / 2, 0, 0), (width / 2, 0, H), (-width / 2, 0, H)]
        mesh = bpy.data.meshes.new('ArmB_ReferencePlaneMesh')
        mesh.from_pydata(verts, [], [(0, 1, 2, 3)])
        mesh.update()
        uv = mesh.uv_layers.new(name='UVMap')
        for loop_index, coord in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
            uv.data[loop_index].uv = coord
        plane = bpy.data.objects.new('ArmB_ReferencePlane', mesh)
        bpy.context.scene.collection.objects.link(plane)
        m = bpy.data.materials.new('ArmB.ReferenceImage')
        m.use_nodes = True
        nodes, links = m.node_tree.nodes, m.node_tree.links
        bsdf = nodes.get('Principled BSDF')
        tex = nodes.new('ShaderNodeTexImage')
        tex.image = image
        links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
        links.new(tex.outputs['Alpha'], bsdf.inputs['Alpha'])
        plane.data.materials.append(m)
        report = {'proportions': {}, 'height': H, 'arm': 'B',
                  'notes': 'single reference-plane billboard proxy; not a generated 3D white model'}
    elif opt.target == 'classroom':
        from build_classroom import build_classroom
        H, report = build_classroom()
    elif opt.target in {'dorm-interior', 'dorm-building', 'canteen', 'sports-field', 'teaching-building'}:
        from build_other_scenes import build_other
        H, report = build_other(opt.target)
    else:
        body, H, p = build_realistic() if opt.target == 'realistic' else build_anime()
        report = {'proportions': p, 'height': H}
    bpy.context.view_layer.update()
    render_set(out, opt.target, H)
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    report.update({
        'target': opt.target, 'variant': opt.variant, 'blender': bpy.app.version_string,
        'generatedAt': datetime.now(timezone.utc).isoformat(),
        'meshObjects': len(meshes),
        'vertices': sum(len(o.data.vertices) for o in meshes),
        'polygons': sum(len(o.data.polygons) for o in meshes),
        'materials': sorted({m.name for o in meshes for m in o.data.materials if m}),
        'bounds': kit.qa.world_bbox(meshes[0]) if meshes else None,
        'scriptSha256': __import__('hashlib').sha256(Path(__file__).read_bytes()).hexdigest(),
        'stage': 'candidate', 'visualStatus': 'unverified', 'userStatus': 'not-accepted',
    })
    (out / 'build.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    blend = out / 'candidate.blend'
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    glb = out / 'candidate.glb'
    # Export only mesh geometry; studio lights/camera are not part of the asset.
    bpy.ops.object.select_all(action='DESELECT')
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.export_scene.gltf(filepath=str(glb), export_format='GLB', use_selection=True,
                              export_apply=True, export_yup=True)
    print('V9_CANDIDATE_OK', opt.target, out, len(meshes), len(meshes))


if __name__ == '__main__':
    main()
