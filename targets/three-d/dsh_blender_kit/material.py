"""Procedural PBR materials using stable socket identifiers, never UI names.

Colours are linear RGB/RGBA. Every function returns a new native Material.
Image textures accept an existing image datablock/name; file I/O stays with the
path-controlled project/import layer. Nothing accesses bpy or disk on import.
"""

from math import isfinite

from ._context import positive


def _socket(sockets, identifier):
    """Resolve an RNA socket identifier independently of translated labels."""
    for socket in sockets:
        if socket.identifier == identifier:
            return socket
    raise ValueError("Required socket identifier is unavailable: " + identifier)


def _set(node, identifier, value):
    _socket(node.inputs, identifier).default_value = value


def _link(tree, source, output, target, input_identifier):
    tree.links.new(_socket(source.outputs, output), _socket(target.inputs, input_identifier))


def _unit(value, name):
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(name + " must be between 0 and 1") from error
    if not isfinite(value) or not 0 <= value <= 1:
        raise ValueError(name + " must be between 0 and 1")
    return value


def _positive(value, name, *, zero=False):
    try:
        return positive(value, name, zero=zero)
    except (TypeError, OverflowError) as error:
        raise ValueError(name + " must be a finite number") from error


def _rgba(color):
    try:
        color = tuple(float(value) for value in color)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("Colour must contain 3 or 4 finite non-negative values") from error
    if len(color) == 3:
        color += (1.0,)
    if len(color) != 4 or not all(isfinite(v) and v >= 0 for v in color):
        raise ValueError("Colour must contain 3 or 4 finite non-negative values")
    if color[3] > 1:
        raise ValueError("Alpha must be <=1")
    return color


def _principled(name, base_color, metallic, roughness):
    color, metallic, roughness = _rgba(base_color), _unit(metallic, "metallic"), _unit(roughness, "roughness")
    import bpy

    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material.diffuse_color = color
    tree = material.node_tree
    tree.nodes.clear()
    shader = tree.nodes.new("ShaderNodeBsdfPrincipled")
    shader.location = (200, 0)
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    output.location = (520, 0)
    _set(shader, "Base Color", color)
    _set(shader, "Metallic", metallic)
    _set(shader, "Roughness", roughness)
    _link(tree, shader, "BSDF", output, "Surface")
    return material, tree, shader


def _noise(tree, *, scale=6.0, stretch=(1, 1, 1), detail=3.0):
    coordinates = tree.nodes.new("ShaderNodeTexCoord")
    coordinates.location = (-1050, 0)
    mapping = tree.nodes.new("ShaderNodeMapping")
    mapping.location = (-850, 0)
    noise = tree.nodes.new("ShaderNodeTexNoise")
    noise.location = (-620, 0)
    _set(mapping, "Scale", stretch)
    _set(noise, "Scale", scale)
    _set(noise, "Detail", detail)
    _set(noise, "Roughness", 0.65)
    _link(tree, coordinates, "Generated", mapping, "Vector")
    _link(tree, mapping, "Vector", noise, "Vector")
    return noise


def _bump(tree, shader, source, *, strength=0.1, distance=0.02,
          output="Fac", normal=None, label="Surface relief"):
    bump = tree.nodes.new("ShaderNodeBump")
    bump.label = label
    bump.location = (-70, -200)
    _set(bump, "Strength", strength)
    _set(bump, "Distance", distance)
    _link(tree, source, output, bump, "Height")
    if normal is not None:
        _link(tree, normal, "Normal", bump, "Normal")
    _link(tree, bump, "Normal", shader, "Normal")
    return bump


def _mix(tree, first, second, *, factor=0.5, first_output="Fac",
         second_output="Fac", blend="MIX", label="Layer blend"):
    node = tree.nodes.new("ShaderNodeMixRGB")
    node.label = label
    node.blend_type = blend
    _set(node, "Fac", factor)
    _link(tree, first, first_output, node, "Color1")
    _link(tree, second, second_output, node, "Color2")
    return node


def _variation(tree, source, shader, roughness, spread, *, output="Fac"):
    ramp = _ramp(tree, source, output,
                  (max(0, roughness - spread),) * 3,
                  (min(1, roughness + spread),) * 3)
    ramp.label = "Roughness distribution"
    _link(tree, ramp, "Color", shader, "Roughness")
    return ramp


def _tint(tree, source, shader, color, low, high, *, output="Fac"):
    ramp = _ramp(tree, source, output, tuple(c * low for c in color[:3]),
                  tuple(c * high for c in color[:3]))
    _link(tree, ramp, "Color", shader, "Base Color")
    return ramp


def _wave(tree, *, scale, direction="X", rings=False, distortion=0.0,
          stretch=(1, 1, 1), label="Directional structure"):
    coordinates = tree.nodes.new("ShaderNodeTexCoord")
    mapping = tree.nodes.new("ShaderNodeMapping")
    mapping.label = label + " mapping"
    _set(mapping, "Scale", stretch)
    wave = tree.nodes.new("ShaderNodeTexWave")
    wave.label = label
    wave.wave_type = "RINGS" if rings else "BANDS"
    if rings:
        wave.rings_direction = direction
    else:
        wave.bands_direction = direction
    _set(wave, "Scale", scale)
    _set(wave, "Distortion", distortion)
    _set(wave, "Detail", 3.0)
    _set(wave, "Detail Scale", 2.0)
    _link(tree, coordinates, "Generated", mapping, "Vector")
    _link(tree, mapping, "Vector", wave, "Vector")
    return wave


def _ramp(tree, source, output, first, second, *, position=(-350, 200)):
    ramp = tree.nodes.new("ShaderNodeValToRGB")
    ramp.location = position
    ramp.color_ramp.elements[0].color = _rgba(first)
    ramp.color_ramp.elements[1].color = _rgba(second)
    _link(tree, source, output, ramp, "Fac")
    return ramp


def pbr_metal(name="Metal", base_color=(0.65, 0.68, 0.72), metallic=1.0,
              roughness=0.25, *, micro_detail=0.08):
    """Brushed metal with long micro-scratches and mottled cast-metal relief.

    Low roughness favours brushing; rough finishes reveal more isotropic casting
    grain. Generated coordinates keep the finish independent of UV seams.
    """
    micro_detail = _unit(micro_detail, "micro_detail")
    roughness = _unit(roughness, "roughness")
    color = _rgba(base_color)
    material, tree, shader = _principled(name, color, metallic, roughness)
    _set(shader, "Anisotropic", 0.7 * (1 - roughness))
    patches = _noise(tree, scale=7.0, detail=4)
    patches.label = "Forged roughness patches"
    scratch_noise = _noise(tree, scale=85.0, stretch=(1, 0.2, 0.012), detail=2)
    scratch_noise.label = "Long brushed micro-scratches"
    scratches = _ramp(tree, scratch_noise, "Fac", (0, 0, 0), (1, 1, 1))
    scratches.label = "Contrasted brush grooves"
    scratches.color_ramp.elements[0].position = 0.38
    scratches.color_ramp.elements[1].position = 0.62
    cast = _noise(tree, scale=95.0, detail=3)
    cast.label = "Casting grain"
    finish = _mix(tree, scratches, cast, factor=roughness, first_output="Color",
                  label="Brushed to cast finish")
    distribution = _mix(tree, patches, finish, factor=0.6,
                        second_output="Color")
    _variation(tree, distribution, shader, roughness, 0.12, output="Color")
    _tint(tree, distribution, shader, color, 0.72, 1.1, output="Color")
    coarse = _bump(tree, shader, cast, strength=micro_detail * roughness,
                   distance=0.018, label="Cast micro-pitting")
    _bump(tree, shader, finish, output="Color", strength=min(1, micro_detail * 3),
          distance=0.022, normal=coarse, label="Brushed scratches")
    return material


def pbr_wood(name="Wood", base_color=(0.25, 0.09, 0.025), roughness=0.45,
             *, grain_scale=5.0, bump_strength=0.18):
    """Z-axis timber fibres with normal-selected end grain and fine vessels.

    End faces (local normal near Z) expose growth rings, while side faces show
    lengthwise fibres. Apply object transforms before baking for stable grain.
    """
    color = _rgba(base_color)
    grain_scale = _positive(grain_scale, "grain_scale")
    roughness = _unit(roughness, "roughness")
    bump_strength = _unit(bump_strength, "bump_strength")
    material, tree, shader = _principled(name, color, 0, roughness)
    fibres = _noise(tree, scale=grain_scale, stretch=(4.0, 4.0, 0.12), detail=4)
    fibres.label = "Longitudinal wood fibres"
    vessels = _noise(tree, scale=grain_scale * 14, stretch=(2, 2, 0.04), detail=2)
    vessels.label = "Fine wood vessels"
    side = _mix(tree, fibres, vessels, factor=0.28)
    rings = _wave(tree, scale=grain_scale * 0.7, direction="Z", rings=True,
                  distortion=4.5, label="End-grain growth rings")
    coordinates = tree.nodes.new("ShaderNodeTexCoord")
    separate = tree.nodes.new("ShaderNodeSeparateXYZ")
    absolute = tree.nodes.new("ShaderNodeMath")
    absolute.operation = "ABSOLUTE"
    _link(tree, coordinates, "Normal", separate, "Vector")
    _link(tree, separate, "Z", absolute, "Value")
    selector = _ramp(tree, absolute, "Value", (0, 0, 0), (1, 1, 1))
    selector.label = "Local Z end-face selection"
    selector.color_ramp.elements[0].position = 0.55
    selector.color_ramp.elements[1].position = 0.90
    grain = _mix(tree, side, rings, first_output="Color",
                 label="Side fibres / exposed end grain")
    _link(tree, selector, "Color", grain, "Fac")
    _tint(tree, grain, shader, color, 0.35, 1.6, output="Color")
    _variation(tree, grain, shader, roughness, 0.14, output="Color")
    coarse = _bump(tree, shader, grain, output="Color", strength=bump_strength,
                   distance=0.018, label="Growth-grain relief")
    _bump(tree, shader, vessels, strength=bump_strength * 0.55,
          distance=0.007, normal=coarse, label="Open longitudinal vessels")
    return material


def pbr_fabric(name="Fabric", base_color=(0.15, 0.22, 0.32), roughness=0.8,
               *, weave_scale=140.0, bump_strength=0.12):
    """Crossed warp/weft thread normals, dye variation and grazing-angle sheen.

    Two independently mapped wave families give actual directional relief, not
    a checker image; low-frequency dye and fibre noise break regular repetition.
    """
    weave_scale = _positive(weave_scale, "weave_scale")
    bump_strength = _unit(bump_strength, "bump_strength")
    roughness = _unit(roughness, "roughness")
    color = _rgba(base_color)
    material, tree, shader = _principled(name, color, 0, roughness)
    _set(shader, "Sheen Weight", 0.45)
    _set(shader, "Sheen Roughness", 0.65)
    warp = _wave(tree, scale=weave_scale / 8, direction="X", distortion=0.7,
                 label="Warp threads")
    weft = _wave(tree, scale=weave_scale / 8, direction="Y", distortion=0.7,
                 stretch=(1, 1.035, 1), label="Weft threads")
    weave = _mix(tree, warp, weft, factor=1, blend="MULTIPLY",
                 label="Crossed weave height")
    dye = _noise(tree, scale=5, detail=3)
    dye.label = "Uneven yarn dye"
    fibre = _noise(tree, scale=weave_scale * 1.4, detail=2)
    yarn = _mix(tree, dye, weave, factor=0.32, second_output="Color")
    _tint(tree, yarn, shader, color, 0.68, 1.2, output="Color")
    _variation(tree, yarn, shader, roughness, 0.12, output="Color")
    first = _bump(tree, shader, warp, strength=bump_strength, distance=0.009,
                  label="Warp normal")
    second = _bump(tree, shader, weft, strength=bump_strength, distance=0.009,
                   normal=first, label="Weft normal")
    _bump(tree, shader, fibre, strength=bump_strength * 0.3, distance=0.002,
          normal=second, label="Yarn micro-fibres")
    return material


def pbr_ceramic(name="Ceramic", base_color=(0.46, 0.67, 0.64), roughness=0.2,
                *, glaze=0.85, glaze_scale=7.0, micro_detail=0.12):
    """Glazed ceramic with pooled pigment, varying clearcoat and fired relief.

    Colour, roughness and normal retain the fired surface when baked. The coat
    lobe additionally needs an exporter/baker that preserves Coat inputs.
    """
    color = _rgba(base_color)
    roughness = _unit(roughness, "roughness")
    glaze = _unit(glaze, "glaze")
    glaze_scale = _positive(glaze_scale, "glaze_scale")
    micro_detail = _unit(micro_detail, "micro_detail")
    material, tree, shader = _principled(name, color, 0, roughness)
    pooled = _noise(tree, scale=glaze_scale, detail=4)
    pooled.label = "Pooled glaze pigment"
    fired = _noise(tree, scale=85, detail=3)
    fired.label = "Fired ceramic micro-relief"
    pigment = _tint(tree, pooled, shader, color, 0.5, 1.25)
    pigment.color_ramp.elements[0].position = 0.25
    pigment.color_ramp.elements[1].position = 0.75
    distribution = _mix(tree, pooled, fired, factor=0.22)
    _variation(tree, distribution, shader, roughness, 0.14, output="Color")
    coat = _ramp(tree, pooled, "Fac", (glaze * 0.25,) * 3, (glaze,) * 3)
    coat.label = "Clearcoat glaze gradient"
    _link(tree, coat, "Color", shader, "Coat Weight")
    polish = _ramp(tree, fired, "Fac", (0.05,) * 3, (0.16,) * 3)
    polish.label = "Micro clearcoat polish"
    _link(tree, polish, "Color", shader, "Coat Roughness")
    relief = _bump(tree, shader, fired, strength=micro_detail, distance=0.006,
                   label="Fired glaze normal")
    _link(tree, relief, "Normal", shader, "Coat Normal")
    return material


def pbr_stone(name="Stone", base_color=(0.32, 0.30, 0.26), roughness=0.78,
              *, weathering=0.55, pore_scale=95.0, bump_strength=0.35):
    """Weathered stone with mineral clouds, fractured grains and recessed pores."""
    color = _rgba(base_color)
    roughness = _unit(roughness, "roughness")
    weathering = _unit(weathering, "weathering")
    pore_scale = _positive(pore_scale, "pore_scale")
    bump_strength = _unit(bump_strength, "bump_strength")
    material, tree, shader = _principled(name, color, 0, roughness)
    clouds = _noise(tree, scale=3.2, detail=5)
    clouds.label = "Mineral weathering clouds"
    grains = _noise(tree, scale=28, detail=3)
    grains.label = "Fractured stone grains"
    pores = tree.nodes.new("ShaderNodeTexVoronoi")
    pores.label = "Recessed mineral pores"
    pores.distance = "EUCLIDEAN"
    coordinates = tree.nodes.new("ShaderNodeTexCoord")
    _set(pores, "Scale", pore_scale)
    _link(tree, coordinates, "Generated", pores, "Vector")
    pits = _ramp(tree, pores, "Distance", (0, 0, 0), (1, 1, 1))
    pits.label = "Small pore cavities"
    pits.color_ramp.elements[0].position = 0.08
    pits.color_ramp.elements[1].position = 0.24
    strata = _mix(tree, clouds, grains, factor=0.38)
    minerals = _mix(tree, strata, pits, factor=0.22 * weathering,
                    first_output="Color", second_output="Color", blend="MULTIPLY")
    _tint(tree, minerals, shader, color, 1 - 0.8 * weathering,
          1 + 0.65 * weathering, output="Color")
    _variation(tree, grains, shader, roughness, 0.18)
    relief = _bump(tree, shader, clouds, strength=bump_strength * weathering,
                   distance=0.065, label="Weathered stone undulation")
    grain = _bump(tree, shader, grains, strength=bump_strength,
                  distance=0.024, normal=relief, label="Broken mineral grain")
    _bump(tree, shader, pits, output="Color", strength=bump_strength,
          distance=0.012, normal=grain, label="Recessed pinholes")
    return material


def pbr_glass(name="Glass", base_color=(0.94, 0.98, 1.0), roughness=0.05,
              ior=1.45, transmission=1.0):
    """Transmitted glass; EEVEE also needs scene-level raytracing enabled.

    The material opts into raytraced refraction without changing scene settings.
    Cycles uses the same Principled IOR and transmission inputs directly.
    """
    ior = positive(ior, "ior")
    transmission = _unit(transmission, "transmission")
    material, tree, shader = _principled(name, base_color, 0, roughness)
    _set(shader, "IOR", ior)
    _set(shader, "Transmission Weight", transmission)
    material.use_raytrace_refraction = True
    return material


def pbr_skin(name="Skin", base_color=(0.55, 0.28, 0.18), roughness=0.48,
             *, subsurface=0.18, pore_scale=180.0):
    """Create skin with subsurface scattering and subtle pore micro-normal."""
    subsurface, pore_scale = _unit(subsurface, "subsurface"), positive(pore_scale, "pore_scale")
    material, tree, shader = _principled(name, base_color, 0, roughness)
    _set(shader, "Subsurface Weight", subsurface)
    _set(shader, "Subsurface Radius", (1.0, 0.45, 0.2))
    noise = _noise(tree, scale=pore_scale, detail=2)
    _bump(tree, shader, noise, strength=0.07, distance=0.002)
    return material


def pbr_painted(name="Painted", base_color=(0.18, 0.3, 0.55), metallic=0.0,
                roughness=0.3, *, coat=0.3, wear=0.15):
    """Coated paint with orange peel, pigment variation and fine scuff relief.

    Wear uses procedural noise in both engines rather than engine-dependent
    mesh pointiness. It describes surface scuffs, not geometric edge chipping.
    """
    coat, wear = _unit(coat, "coat"), _unit(wear, "wear")
    roughness = _unit(roughness, "roughness")
    color = _rgba(base_color)
    material, tree, shader = _principled(name, color, metallic, roughness)
    _set(shader, "Coat Weight", coat)
    _set(shader, "Coat Roughness", 0.15)
    pigment = _noise(tree, scale=6, detail=4)
    pigment.label = "Paint pigment variation"
    peel = _noise(tree, scale=65, detail=3)
    peel.label = "Sprayed orange peel"
    scuffs = _noise(tree, scale=130, stretch=(1, 0.08, 1), detail=2)
    scuffs.label = "Fine directional scuffs"
    surface = _mix(tree, peel, scuffs, factor=wear, label="Paint wear distribution")
    _variation(tree, surface, shader, roughness, 0.1, output="Color")
    pigment_ramp = _tint(tree, pigment, shader, color, 0.64 - wear * 0.2, 1.2)
    pigment_ramp.color_ramp.elements[0].position = 0.28
    pigment_ramp.color_ramp.elements[1].position = 0.72
    first = _bump(tree, shader, peel, strength=0.25, distance=0.012,
                  label="Orange-peel normal")
    _bump(tree, shader, scuffs, strength=wear * 0.3, distance=0.004,
          normal=first, label="Scuffed coat normal")
    return material


def pbr_emissive(name="Emissive", base_color=(1, 1, 1), emission_color=None,
                 emission_strength=5.0, roughness=0.35):
    """Create a Principled emissive surface with explicit radiance strength."""
    color = _rgba(emission_color if emission_color is not None else base_color)
    strength = positive(emission_strength, "emission_strength", zero=True)
    material, tree, shader = _principled(name, base_color, 0, roughness)
    _set(shader, "Emission Color", color)
    _set(shader, "Emission Strength", strength)
    return material


def from_image_texture(image, name="ImageTexture", base_color=(1, 1, 1),
                        roughness=0.5, metallic=0.0, *, use_alpha=True):
    """Create a UV-image PBR material from a datablock or registered image name.

    No file path is loaded by this recipe; use controlled project/import tools
    to register an image first. Texture output links override base_color.
    """
    import bpy

    if isinstance(image, str):
        image = bpy.data.images.get(image)
    if image is None or not isinstance(image, bpy.types.Image):
        raise ValueError("image must be an existing Image datablock or registered image name")
    material, tree, shader = _principled(name, base_color, metallic, roughness)
    coordinates = tree.nodes.new("ShaderNodeTexCoord")
    coordinates.location = (-650, 0)
    texture = tree.nodes.new("ShaderNodeTexImage")
    texture.location = (-400, 0)
    texture.image = image
    _link(tree, coordinates, "UV", texture, "Vector")
    _link(tree, texture, "Color", shader, "Base Color")
    if use_alpha:
        _link(tree, texture, "Alpha", shader, "Alpha")
    return material


def pbr_pbr_maps(albedo_img, roughness_img=None, normal_img=None, name="PBR Maps",
                 metallic=0.0, roughness=0.5, *, base_color=(1, 1, 1), use_alpha=False):
    """Create a multi-channel PBR material from registered Image datablocks.

    Inputs may be existing ``bpy.types.Image`` objects or datablock names. Names
    are resolved only through ``bpy.data.images``; filesystem paths are never
    loaded. Returns a Principled material with albedo, scalar roughness and
    tangent-space normal maps connected where provided.
    """
    def validate_reference(image, label):
        if isinstance(image, str) and any(separator in image for separator in ("/", "\\\\", ":")):
            raise ValueError(label + " accepts a datablock name, not a filesystem path")
        if image is not None and not isinstance(image, str) and hasattr(image, "__fspath__"):
            raise ValueError(label + " accepts an Image datablock or name, not a filesystem path")

    validate_reference(albedo_img, "albedo_img")
    validate_reference(roughness_img, "roughness_img")
    validate_reference(normal_img, "normal_img")
    import bpy

    def resolve(image, required, label):
        if image is None and not required:
            return None
        if isinstance(image, str):
            image = bpy.data.images.get(image)
        if image is None or not isinstance(image, bpy.types.Image):
            raise ValueError(label + " must be an existing Image datablock or registered image name")
        return image

    albedo = resolve(albedo_img, True, "albedo_img")
    roughness_image = resolve(roughness_img, False, "roughness_img")
    normal_image = resolve(normal_img, False, "normal_img")
    material, tree, shader = _principled(name, base_color, metallic, roughness)
    coordinates = tree.nodes.new("ShaderNodeTexCoord")
    coordinates.location = (-950, 0)

    def image_node(image, label, x, y):
        node = tree.nodes.new("ShaderNodeTexImage")
        node.label = label
        node.image = image
        node.location = (x, y)
        _link(tree, coordinates, "UV", node, "Vector")
        return node

    albedo_node = image_node(albedo, "Albedo", -700, 300)
    _link(tree, albedo_node, "Color", shader, "Base Color")
    if use_alpha:
        _link(tree, albedo_node, "Alpha", shader, "Alpha")
    if roughness_image is not None:
        roughness_image.colorspace_settings.name = "Non-Color"
        roughness_node = image_node(roughness_image, "Roughness", -700, 0)
        separate = tree.nodes.new("ShaderNodeSeparateColor")
        separate.mode = "RGB"
        separate.location = (-400, 0)
        _link(tree, roughness_node, "Color", separate, "Color")
        _link(tree, separate, "Red", shader, "Roughness")
    if normal_image is not None:
        normal_image.colorspace_settings.name = "Non-Color"
        normal_node = image_node(normal_image, "Tangent Normal", -700, -300)
        normal_map = tree.nodes.new("ShaderNodeNormalMap")
        normal_map.location = (-400, -300)
        _link(tree, normal_node, "Color", normal_map, "Color")
        _link(tree, normal_map, "Normal", shader, "Normal")
    return material
