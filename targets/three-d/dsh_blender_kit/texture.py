"""Bake procedural shaders to in-memory images for export-friendly PBR materials."""

ALLOWED_CHANNELS = frozenset({"BASE_COLOR", "ROUGHNESS", "NORMAL"})
MAX_IMAGE_SIZE = 8192


def _normalize_channels(channels):
    if isinstance(channels, str):
        channels = (channels,)
    result = tuple(str(channel).upper() for channel in channels)
    if not result or len(set(result)) != len(result):
        raise ValueError("channels must be a non-empty sequence without duplicates")
    invalid = sorted(set(result) - ALLOWED_CHANNELS)
    if invalid:
        raise ValueError("Unsupported bake channel(s): " + ", ".join(invalid))
    return result


def _linear_to_srgb(value):
    value = float(value)
    if value <= 0.0031308:
        return value * 12.92
    return 1.055 * (value ** (1.0 / 2.4)) - 0.055


def _write_constant_base_color(image, color, size):
    """Fill an sRGB base-color image from an unlinked linear socket value."""
    from array import array

    color = tuple(float(component) for component in color)
    if len(color) == 3:
        color += (1.0,)
    encoded = tuple(_linear_to_srgb(component) for component in color[:3]) + (color[3],)
    image.pixels.foreach_set(array("f", encoded) * (size * size))
    image.update()


def bake_procedural_pbr(obj, size=1024, channels=("BASE_COLOR", "ROUGHNESS", "NORMAL")):
    """Bake requested PBR channels to generated in-memory images, then reconnect.

    No path I/O is performed. Blender's bake operator requires an active image
    node, so those nodes are installed temporarily and become the final channel
    nodes only after every requested bake succeeds. Existing Principled values
    and unbaked lobe connections are retained; only the requested PBR inputs are
    replaced by their baked image connections.
    """
    if int(size) != size or not 16 <= size <= MAX_IMAGE_SIZE:
        raise ValueError("size must be an integer between 16 and " + str(MAX_IMAGE_SIZE))
    size = int(size)
    channels = _normalize_channels(channels)
    if getattr(obj, "type", None) != "MESH":
        raise ValueError("procedural PBR bake requires a mesh object")
    import bpy
    from .uv import ensure_uv_layer
    from ._context import object_context

    ensure_uv_layer(obj)
    materials = [slot.material for slot in obj.material_slots if slot.material is not None]
    if not materials:
        material = bpy.data.materials.new("DSH Baked PBR")
        material.use_nodes = True
        obj.data.materials.append(material)
        materials = [material]

    socket_names = {"BASE_COLOR": "Base Color", "ROUGHNESS": "Roughness", "NORMAL": "Normal"}
    images = {}
    shaders = {}
    original_channel_links = {}
    editor_state = {}
    created_nodes = {}
    target_nodes = {}

    def bake(bake_type, options, channel):
        with object_context([obj]):
            result = bpy.ops.object.bake(type=bake_type, use_clear=True, **options)
        try:
            finished = "FINISHED" in result
        except TypeError:
            finished = False
        if not finished:
            names = ", ".join(repr(material.name) for material in materials)
            raise RuntimeError(
                "Bake did not finish (status=" + repr(result) + ") for object " +
                repr(obj.name) + ", material(s) [" + names + "], channel " + repr(channel)
            )
        return result

    def bake_base_color_emit():
        surface_records = []
        emission_nodes = []
        try:
            for material in materials:
                tree = material.node_tree
                shader = shaders[material]
                base_color = shader.inputs.get("Base Color")
                if base_color is None:
                    raise RuntimeError("Material has no Principled Base Color socket: " + material.name)
                emission = tree.nodes.new("ShaderNodeEmission")
                created_nodes[material].append(emission)
                emission_nodes.append((material, tree, emission))
                color_input = emission.inputs.get("Color")
                strength_input = emission.inputs.get("Strength")
                base_links = list(base_color.links)
                if base_links:
                    tree.links.new(base_links[0].from_socket, color_input)
                else:
                    color_input.default_value = base_color.default_value
                strength_input.default_value = 1.0

                outputs = [node for node in tree.nodes
                           if node.bl_idname == "ShaderNodeOutputMaterial"
                           and getattr(node, "is_active_output", True)]
                if not outputs:
                    outputs = [node for node in tree.nodes
                               if node.bl_idname == "ShaderNodeOutputMaterial"]
                if not outputs:
                    raise RuntimeError("Material has no Material Output node: " + material.name)
                for output in outputs:
                    surface = output.inputs.get("Surface")
                    if surface is None:
                        raise RuntimeError("Material Output has no Surface socket: " + material.name)
                    previous_links = [(link.from_socket, link.to_socket) for link in surface.links]
                    surface_records.append((tree, surface, previous_links))
                    for link in list(surface.links):
                        tree.links.remove(link)
                    tree.links.new(emission.outputs.get("Emission"), surface)

            bake("EMIT", {}, "BASE_COLOR")
        finally:
            for tree, surface, previous_links in reversed(surface_records):
                for link in list(surface.links):
                    tree.links.remove(link)
                for from_socket, to_socket in previous_links:
                    tree.links.new(from_socket, to_socket)
            for material, tree, emission in reversed(emission_nodes):
                # RNA wrappers are not stable Python identities; == compares the underlying Blender node.
                if any(current == emission for current in tree.nodes):
                    tree.nodes.remove(emission)
                if emission in created_nodes.get(material, []):
                    created_nodes[material].remove(emission)

    try:
        for material in materials:
            material.use_nodes = True
            tree = material.node_tree
            if tree is None:
                raise RuntimeError("Material has no node tree: " + material.name)
            principled = [node for node in tree.nodes if node.bl_idname == "ShaderNodeBsdfPrincipled"]
            if not principled:
                raise RuntimeError("Material has no Principled BSDF node: " + material.name)
            shader = principled[0]
            shaders[material] = shader
            editor_state[material] = (tree.nodes.active, [(node, bool(node.select)) for node in tree.nodes])
            created_nodes[material] = []
            original_channel_links[material] = {}
            for channel in channels:
                socket = shader.inputs.get(socket_names[channel])
                if socket is None:
                    raise RuntimeError("Principled socket is unavailable: " + socket_names[channel] + " on " + material.name)
                original_channel_links[material][channel] = [(link.from_socket, link.to_socket) for link in socket.links]

        for channel in channels:
            image = bpy.data.images.new(
                "DSH_" + obj.name + "_" + channel,
                width=size, height=size, alpha=(channel == "BASE_COLOR"),
                float_buffer=(channel == "NORMAL"),
            )
            images[channel] = image
            image.generated_type = "BLANK"
            if channel != "BASE_COLOR":
                image.colorspace_settings.name = "Non-Color"

            for material in materials:
                tree = material.node_tree
                target = tree.nodes.new("ShaderNodeTexImage")
                created_nodes[material].append(target)
                target.image = image
                target.select = True
                tree.nodes.active = target
                target_nodes[(material, channel)] = target

            if channel == "BASE_COLOR":
                color_sockets = [shaders[material].inputs.get("Base Color") for material in materials]
                has_linked_color = any(socket.is_linked for socket in color_sockets)
                if not has_linked_color and len(materials) == 1:
                    _write_constant_base_color(image, color_sockets[0].default_value, size)
                else:
                    # A shared image may cover several material slots. Route each
                    # slot through its input color, using the socket constant when
                    # that one slot is unlinked.
                    bake_base_color_emit()
            elif channel == "ROUGHNESS":
                bake("ROUGHNESS", {}, channel)
            else:
                bake("NORMAL", {"normal_space": "TANGENT"}, channel)

        for material in materials:
            tree = material.node_tree
            shader = shaders[material]
            # Keep the original Principled and unbaked lobe graph. Replacing
            # the whole tree would reset Metallic/Anisotropy/Sheen/Coat and
            # destroy linked lobes which the three-channel contract cannot bake.
            for channel, image in images.items():
                socket = shader.inputs.get(socket_names[channel])
                for link in list(socket.links):
                    tree.links.remove(link)
                texture = target_nodes[(material, channel)]
                if channel == "BASE_COLOR":
                    tree.links.new(texture.outputs.get("Color"), shader.inputs.get("Base Color"))
                elif channel == "ROUGHNESS":
                    separate = tree.nodes.new("ShaderNodeSeparateColor")
                    created_nodes[material].append(separate)
                    separate.mode = "RGB"
                    tree.links.new(texture.outputs.get("Color"), separate.inputs.get("Color"))
                    tree.links.new(separate.outputs.get("Red"), shader.inputs.get("Roughness"))
                else:
                    normal = tree.nodes.new("ShaderNodeNormalMap")
                    created_nodes[material].append(normal)
                    tree.links.new(texture.outputs.get("Color"), normal.inputs.get("Color"))
                    tree.links.new(normal.outputs.get("Normal"), shader.inputs.get("Normal"))

        return {"images": images, "channels": list(channels), "size": size,
                "materials": [material.name for material in materials]}
    except Exception:
        for material in materials:
            shader = shaders.get(material)
            tree = getattr(material, "node_tree", None)
            if shader is not None and tree is not None:
                for channel, previous_links in original_channel_links.get(material, {}).items():
                    socket = shader.inputs.get(socket_names[channel])
                    if socket is None:
                        continue
                    for link in list(socket.links):
                        tree.links.remove(link)
                    for from_socket, to_socket in previous_links:
                        tree.links.new(from_socket, to_socket)
        for material in materials:
            tree = getattr(material, "node_tree", None)
            if tree is None:
                continue
            for node in reversed(created_nodes.get(material, [])):
                if any(current == node for current in tree.nodes):
                    tree.nodes.remove(node)
        for image in images.values():
            try:
                bpy.data.images.remove(image)
            except Exception:
                pass
        raise
    finally:
        for material, (active, selection) in editor_state.items():
            tree = material.node_tree
            for node, selected in selection:
                if any(current == node for current in tree.nodes):
                    node.select = selected
            for node in created_nodes.get(material, []):
                if any(current == node for current in tree.nodes):
                    node.select = False
            tree.nodes.active = active if active is not None and any(current == active for current in tree.nodes) else None
