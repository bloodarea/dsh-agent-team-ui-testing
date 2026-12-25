"""Repair a working copy, preserving original UVs and semantic split objects.

Realistic: relink the measured UV-local base-color patch. Anime: use the actual
texture as toon color; eliminate the R5 constant ellipse override. The old
whole-mesh inverted hull is replaced by a 2 px alpha-silhouette compositor.
The original Principled shader remains available as a glTF-compatible fallback.
"""
import argparse
import json
import os
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r8_03_probe import cap, configure, camera, emission, restore, render_pass


def active_output(tree):
    return next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output)


def original_materials():
    return sorted({s.material for ob in cap.mesh_objects() for s in ob.material_slots
                   if s.material}, key=lambda m: m.name)


def real_relink(patch):
    original_name = 'Color_20b5c646-9306-4972-91ba-9f683e855b3a'
    replacement = bpy.data.images.load(str(patch), check_existing=False)
    replacement.name = 'R8_D04_RealHead_Color'
    replacement.colorspace_settings.name = 'sRGB'
    replacement.pack()
    relinked = []
    for mat in original_materials():
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image and original_name in node.image.name:
                relinked.append({'material': mat.name, 'node': node.name,
                                 'originalImage': node.image.name, 'newImage': replacement.name})
                node.image = replacement
    assert relinked, 'No matching real head base-color image'
    return relinked


def textured_toon(soft_bands=False):
    changes = []
    for mat in original_materials():
        tree = mat.node_tree
        pbr = next((n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if pbr is None:
            continue
        base = pbr.inputs['Base Color']
        # Keep generated eye / iris / hardware materials that lack the actual
        # source Color graph intact. This does not replace their color with a zone.
        if not base.is_linked:
            continue
        source = base.links[0].from_socket
        out = active_output(tree)
        diffuse = tree.nodes.new('ShaderNodeBsdfDiffuse')
        diffuse.name = 'R8 Toon white lighting response'
        diffuse.inputs['Color'].default_value = (1., 1., 1., 1.)
        rgb = tree.nodes.new('ShaderNodeShaderToRGB')
        rgb.name = 'R8 Lighting to bands'
        ramp = tree.nodes.new('ShaderNodeValToRGB')
        ramp.name = 'R8 Three multiplicative lighting bands'
        ramp.color_ramp.interpolation = 'EASE' if soft_bands else 'CONSTANT'
        ramp.color_ramp.elements[0].position = 0.
        ramp.color_ramp.elements[0].color = (.60, .60, .60, 1.)
        ramp.color_ramp.elements[1].position = .80 if soft_bands else .75
        ramp.color_ramp.elements[1].color = (1., 1., 1., 1.)
        ramp.color_ramp.elements.new(.40 if soft_bands else .35).color = (.82, .82, .82, 1.)
        if soft_bands:
            ramp.color_ramp.elements.new(.25).color = (.60, .60, .60, 1.)
            ramp.color_ramp.elements.new(.65).color = (.82, .82, .82, 1.)
        multiply = tree.nodes.new('ShaderNodeMixRGB')
        multiply.name = 'R8 Tint original Color; no face-ellipse overwrite'
        multiply.blend_type = 'MULTIPLY'
        multiply.inputs[0].default_value = 1.
        emit = tree.nodes.new('ShaderNodeEmission')
        emit.name = 'R8 Textured toon'
        tree.links.new(diffuse.outputs[0], rgb.inputs[0])
        tree.links.new(rgb.outputs[0], ramp.inputs[0])
        tree.links.new(source, multiply.inputs[1])
        tree.links.new(ramp.outputs[0], multiply.inputs[2])
        tree.links.new(multiply.outputs[0], emit.inputs[0])
        tree.links.new(emit.outputs[0], out.inputs['Surface'])
        mat['r8_pbr_fallback'] = pbr.name
        changes.append({'material': mat.name, 'baseColorSourceNode': source.node.name,
                        'fallbackPrincipled': pbr.name,
                        'rule': 'multiply original Color by 0.60/0.82/1.00 lighting bands; no material index override',
                        'bandTransition': 'eased over .25-.40 and .65-.80' if soft_bands else 'hard thresholds .35/.75'})
    assert changes, 'No texture-connected anime material'
    return changes


def named_socket(sockets, *names):
    for name in names:
        if name in sockets:
            return sockets[name]
    raise RuntimeError(f'Expected socket {names}; actual: {[s.name for s in sockets]}')


def install_outline(scene):
    scene.render.film_transparent = True
    tree = bpy.data.node_groups.new('R8 2px silhouette outline (no hull)', 'CompositorNodeTree')
    scene.compositing_node_group = tree
    tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
    render = tree.nodes.new('CompositorNodeRLayers')
    dilate = tree.nodes.new('CompositorNodeDilateErode')
    dilate.label = 'Expand the actual visible silhouette by 2 px'
    if hasattr(dilate, 'mode'):
        dilate.mode = 'DISTANCE'
    for socket in dilate.inputs:
        print('R8 Dilate input', socket.name, socket.bl_idname, getattr(socket, 'default_value', None), flush=True)
    distance = next((s for s in dilate.inputs if s.name in ('Distance', 'Size', 'Radius')), None)
    if distance is not None:
        distance.default_value = 2
    elif hasattr(dilate, 'distance'):
        dilate.distance = 2
    else:
        raise RuntimeError('Cannot set precise 2-pixel outline dilation')
    tree.links.new(render.outputs['Alpha'], named_socket(dilate.inputs, 'Mask', 'Image', 'Value'))
    set_alpha = tree.nodes.new('CompositorNodeSetAlpha')
    if hasattr(set_alpha, 'mode'):
        set_alpha.mode = 'REPLACE_ALPHA'
    set_alpha.inputs['Image'].default_value = (.018, .009, .014, 1.)
    tree.links.new(dilate.outputs[0], set_alpha.inputs['Alpha'])
    under = tree.nodes.new('CompositorNodeAlphaOver')
    named_socket(under.inputs, 'Background').default_value = (.165, .17, .185, 1.)
    tree.links.new(set_alpha.outputs[0], named_socket(under.inputs, 'Foreground'))
    final = tree.nodes.new('CompositorNodeAlphaOver')
    tree.links.new(under.outputs[0], named_socket(final.inputs, 'Background'))
    tree.links.new(render.outputs['Image'], named_socket(final.inputs, 'Foreground'))
    group_out = tree.nodes.new('NodeGroupOutput')
    tree.links.new(final.outputs[0], group_out.inputs['Image'])
    return {'tree': tree.name, 'widthPixels': 2,
            'rule': 'dilate visible alpha and composite under actual textured foreground; interior texture strokes retained'}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--blend', type=Path, required=True)
    ap.add_argument('--expected-sha', required=True)
    ap.add_argument('--match-manifest', type=Path, required=True)
    ap.add_argument('--label', choices=['realistic', 'anime'], required=True)
    ap.add_argument('--patch', type=Path)
    ap.add_argument('--views', default='face_closeup')
    ap.add_argument('--before', action='store_true')
    ap.add_argument('--soft-bands', action='store_true', help='Preserve three plateaus with eased transitions to avoid hard facial shading patches')
    ap.add_argument('--channel-probe', type=Path, help='Read back saved asset and extract four-route material probe in same locked process')
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])
    assert cap.sha256_file(args.blend) == args.expected_sha
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False, use_scripts=False)
    bpy.context.view_layer.update()
    scene, cam, plans, meta = configure(args.match_manifest, args.label)
    plans = [p for p in plans if p['view'] in args.views.split(',')]
    files = []
    report = {**meta, 'source': str(args.blend), 'sourceSha256': args.expected_sha,
              'files': files, 'changes': []}
    recpath = args.out / 'repair.json'

    def record():
        recpath.write_text(json.dumps(report, indent=2), encoding='utf-8')

    def shot(tag):
        for plan in plans:
            files.append(render_pass(scene, cam, plan, args.out/f'{plan["view"]}_{tag}.png'))
            record()

    if args.before:
        shot('before')
    if args.label == 'realistic':
        if not args.patch:
            raise ValueError('Realistic repair requires the measured UV patch')
        report['changes'] = real_relink(args.patch)
        report['patchSha256'] = cap.sha256_file(args.patch)
        camera(cam, plans[0])
        dest = args.out / 'r8_03_realistic.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(dest), compress=True)
        report.update(outputBlend=str(dest), outputSha256=cap.sha256_file(dest))
        record()
        shot('after')
        states = [emission(m, 'unlit') for m in original_materials()]
        scene.view_settings.view_transform = 'Standard'
        shot('after_unlit')
        restore(states)
    else:
        report['changes'] = textured_toon(args.soft_bands)
        shot('after_nooutline')
        report['outline'] = install_outline(scene)
        camera(cam, plans[0])
        dest = args.out / 'r8_03_anime.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(dest), compress=True)
        report.update(outputBlend=str(dest), outputSha256=cap.sha256_file(dest))
        record()
        shot('after_outline')
    assert cap.sha256_file(args.blend) == args.expected_sha
    report['sourceAfterSha256'] = args.expected_sha
    record()
    if args.channel_probe:
        from r8_03_channels_blender import main as channel_probe
        channel_probe(['--blend', str(dest), '--out', str(args.channel_probe)], exit_process=False)
    print('R8-03_REPAIR_OK', flush=True)
    os._exit(0)


if __name__ == '__main__':
    main()
