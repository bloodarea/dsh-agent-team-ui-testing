"""Scoped operator context; imported without touching Blender state."""

from contextlib import contextmanager
from math import isfinite


def positive(value, name, *, zero=False):
    result = float(value)
    if not isfinite(result) or result < 0 or (not zero and result == 0):
        raise ValueError(name + " must be finite and " + ("non-negative" if zero else "positive"))
    return result


def count(value, name, minimum=3):
    result = int(value)
    if result != value or result < minimum:
        raise ValueError(name + " must be an integer >= " + str(minimum))
    return result


def objects_list(objs):
    if getattr(objs, "type", None) is not None:
        return [objs]
    return list(objs)


@contextmanager
def object_context(objs, *, active=None, mode="OBJECT"):
    """Temporarily select linked objects and restore selection, active and mode.

    Operators inside the yielded block run in an explicit temp_override.
    This helper requires objects linked to the active view layer and raises
    rather than silently operating on an unrelated selection.
    """
    import bpy

    objs = objects_list(objs)
    if not objs:
        raise ValueError("At least one object is required")
    view_layer = bpy.context.view_layer
    view_layer.update()
    active = active or objs[0]
    for obj in objs:
        if view_layer.objects.get(obj.name) != obj:
            raise ValueError("Object is not in the current view layer: " + obj.name)
        if obj.hide_get() or obj.hide_viewport:
            raise ValueError("Object is hidden: " + obj.name)
    selected = list(bpy.context.selected_objects)
    previous = view_layer.objects.active
    previous_mode = previous.mode if previous else "OBJECT"
    if previous and previous_mode != "OBJECT":
        with bpy.context.temp_override(object=previous, active_object=previous):
            bpy.ops.object.mode_set(mode="OBJECT")
    try:
        for obj in selected:
            obj.select_set(False)
        for obj in objs:
            obj.select_set(True)
        view_layer.objects.active = active
        with bpy.context.temp_override(
            object=active, active_object=active, selected_objects=objs,
            selected_editable_objects=objs,
        ):
            try:
                if mode != "OBJECT":
                    bpy.ops.object.mode_set(mode=mode)
                yield
            finally:
                if active.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
    finally:
        for obj in list(bpy.context.selected_objects):
            obj.select_set(False)
        for obj in selected:
            if view_layer.objects.get(obj.name) == obj:
                obj.select_set(True)
        view_layer.objects.active = previous
        if previous and previous_mode != "OBJECT":
            with bpy.context.temp_override(object=previous, active_object=previous):
                bpy.ops.object.mode_set(mode=previous_mode)


def apply_modifier(obj, modifier):
    import bpy

    with object_context([obj]):
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    return obj
