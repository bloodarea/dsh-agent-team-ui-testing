"""V5 Blender modelling recipes with no import-time Blender operations.

All Blender dependencies are imported inside functions, so discovery and pure
geometry tests can run in standard Python. Mutating functions require the live
Blender main thread and return native editable Blender objects/materials.
"""

from . import geo, character, material, uv, qa, gn, anim, physics, texture, lookdev
from . import mesh_asset, human_rig_motion, scene_spatial_ref, cloth_collision

__all__ = [
    "geo", "character", "material", "uv", "qa", "gn", "anim", "physics", "texture", "lookdev",
    "mesh_asset", "human_rig_motion", "scene_spatial_ref", "cloth_collision",
]
