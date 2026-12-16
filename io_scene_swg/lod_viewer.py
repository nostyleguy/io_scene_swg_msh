# MIT License
#
# Copyright (c) 2022 Nick Rafalski
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import bpy
from bpy.props import EnumProperty, IntProperty, FloatProperty, BoolProperty
from mathutils import Vector

from . import support


_in_update = False
_last_camera_signature = None


def _get_scope_root_layer_collection(context, scope):
    if scope == 'ACTIVE' and context.view_layer.active_layer_collection is not None:
        return context.view_layer.active_layer_collection
    return context.view_layer.layer_collection


def _get_lod_entries(lod_layer_col):
    """Return sorted list of (kind, item, distance) for a 'LODs*' LayerCollection.

    kind is 'OBJ' (item is bpy.types.Object) or 'COL' (item is bpy.types.LayerCollection).
    """
    entries = []
    col = lod_layer_col.collection

    for obj in col.objects:
        if obj.type != 'MESH':
            continue
        dist = float(obj['distance']) if 'distance' in obj else float('inf')
        entries.append(('OBJ', obj, dist, obj.name))

    for child_lc in lod_layer_col.children:
        if child_lc.exclude:
            continue
        child_col = child_lc.collection
        if support.is_cmp_collection(child_col) or support.is_lod_collection(child_col):
            dist = float(child_col['distance']) if 'distance' in child_col else float('inf')
            entries.append(('COL', child_lc, dist, child_col.name))

    entries.sort(key=lambda e: (e[2], e[3]))
    return [(kind, item, dist) for kind, item, dist, _ in entries]


def _collect_lod_stats(layer_col):
    """Return (group_count, max_level_index, max_finite_distance) under layer_col."""
    if layer_col.exclude:
        return (0, 0, 0.0)

    groups = 0
    max_level = 0
    max_dist = 0.0

    if layer_col.collection.name.startswith("LODs"):
        entries = _get_lod_entries(layer_col)
        if entries:
            groups += 1
            if len(entries) - 1 > max_level:
                max_level = len(entries) - 1
            for _, _, dist in entries:
                if dist != float('inf') and dist > max_dist:
                    max_dist = dist

    for child_lc in layer_col.children:
        cg, cl, cd = _collect_lod_stats(child_lc)
        groups += cg
        if cl > max_level:
            max_level = cl
        if cd > max_dist:
            max_dist = cd

    return (groups, max_level, max_dist)


def get_lod_stats(context):
    settings = context.scene.swg_lod_viewer
    root_lc = _get_scope_root_layer_collection(context, settings.scope)
    return _collect_lod_stats(root_lc)


def _apply_recursive(layer_col, mode, target_level, target_distance):
    if layer_col.exclude:
        return

    if layer_col.collection.name.startswith("LODs"):
        entries = _get_lod_entries(layer_col)
        if not entries:
            return

        if mode == 'ALL':
            for kind, item, _ in entries:
                if kind == 'OBJ':
                    item.hide_set(False)
                else:
                    item.hide_viewport = False
                    _apply_recursive(item, mode, target_level, target_distance)
            return

        if mode == 'LEVEL':
            active_idx = max(0, min(target_level, len(entries) - 1))
        else:  # 'DISTANCE'
            active_idx = -1
            for idx, (_, _, far_dist) in enumerate(entries):
                if target_distance <= far_dist:
                    active_idx = idx
                    break

        for idx, (kind, item, _) in enumerate(entries):
            visible = (idx == active_idx)
            if kind == 'OBJ':
                item.hide_set(not visible)
            else:
                item.hide_viewport = not visible
                if visible:
                    _apply_recursive(item, mode, target_level, target_distance)
        return

    for child_lc in layer_col.children:
        _apply_recursive(child_lc, mode, target_level, target_distance)


def apply_lod_visibility(context):
    settings = context.scene.swg_lod_viewer
    root_lc = _get_scope_root_layer_collection(context, settings.scope)
    _apply_recursive(root_lc, settings.mode, settings.level, settings.distance)


def _find_active_view3d_area(context):
    """Find the primary 3D Viewport area and its RegionView3D."""
    space = getattr(context, "space_data", None)
    if space is not None and space.type == 'VIEW_3D' and space.region_3d is not None:
        return (getattr(context, "area", None), space.region_3d)

    wm = getattr(context, "window_manager", None)
    if wm is None:
        return (None, None)

    best_area = None
    best_r3d = None
    best_pixels = -1
    for win in wm.windows:
        if win.screen is None:
            continue
        for area in win.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            r3d = area.spaces.active.region_3d if area.spaces and area.spaces.active else None
            if r3d is None:
                continue
            pixels = area.width * area.height
            if pixels > best_pixels:
                best_pixels = pixels
                best_area = area
                best_r3d = r3d
    return (best_area, best_r3d)


def _compute_scope_bounds_center(root_lc):
    min_v = Vector((float('inf'), float('inf'), float('inf')))
    max_v = Vector((float('-inf'), float('-inf'), float('-inf')))
    found = False
    for obj in root_lc.collection.all_objects:
        if obj.type != 'MESH':
            continue
        for corner in obj.bound_box:
            wc = obj.matrix_world @ Vector(corner)
            if wc.x < min_v.x: min_v.x = wc.x
            if wc.y < min_v.y: min_v.y = wc.y
            if wc.z < min_v.z: min_v.z = wc.z
            if wc.x > max_v.x: max_v.x = wc.x
            if wc.y > max_v.y: max_v.y = wc.y
            if wc.z > max_v.z: max_v.z = wc.z
            found = True
    if not found:
        return Vector((0.0, 0.0, 0.0))
    return (min_v + max_v) * 0.5


def compute_viewport_camera_distance(context, r3d=None):
    """Compute distance in meters from the 3D Viewport camera to the scoped LOD bounds center."""
    if r3d is None:
        _, r3d = _find_active_view3d_area(context)
    if r3d is None:
        return None

    settings = context.scene.swg_lod_viewer
    root_lc = _get_scope_root_layer_collection(context, settings.scope)
    center = _compute_scope_bounds_center(root_lc)

    if r3d.is_perspective:
        cam_pos = r3d.view_matrix.inverted().translation
        return (cam_pos - center).length
    else:
        # In orthographic mode, view_matrix translation sits at clip offset; use view_distance + pivot offset.
        return r3d.view_distance + (r3d.view_location - center).length


def _sync_distance_from_camera(context, force=False):
    global _in_update, _last_camera_signature

    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "swg_lod_viewer"):
        return False
    settings = scene.swg_lod_viewer
    if settings.mode != 'DISTANCE' or not settings.live_camera:
        return False

    area, r3d = _find_active_view3d_area(context)
    if r3d is None:
        return True  # Keep timer alive until a 3D view is available

    if r3d.is_perspective:
        t = r3d.view_matrix.inverted().translation
        sig = (True, round(t.x, 3), round(t.y, 3), round(t.z, 3), settings.scope)
    else:
        vl = r3d.view_location
        sig = (False, round(r3d.view_distance, 3), round(vl.x, 3), round(vl.y, 3), round(vl.z, 3), settings.scope)

    if not force and sig == _last_camera_signature:
        return True

    _last_camera_signature = sig
    dist = compute_viewport_camera_distance(context, r3d)
    if dist is None:
        return True

    _in_update = True
    try:
        if abs(settings.distance - dist) > 0.01 or force:
            settings.distance = dist
            apply_lod_visibility(context)
            if area is not None:
                area.tag_redraw()
    finally:
        _in_update = False

    return True


def _camera_timer_callback():
    try:
        keep_running = _sync_distance_from_camera(bpy.context, force=False)
    except Exception:
        return None
    return 0.05 if keep_running else None


def start_camera_timer():
    global _last_camera_signature
    _last_camera_signature = None
    if not bpy.app.timers.is_registered(_camera_timer_callback):
        bpy.app.timers.register(_camera_timer_callback, first_interval=0.05, persistent=False)


def stop_camera_timer():
    global _last_camera_signature
    _last_camera_signature = None
    if bpy.app.timers.is_registered(_camera_timer_callback):
        bpy.app.timers.unregister(_camera_timer_callback)


def _update_timer_state(settings, context):
    if settings.mode == 'DISTANCE' and settings.live_camera:
        _sync_distance_from_camera(context, force=True)
        start_camera_timer()
    else:
        stop_camera_timer()


def _on_scope_or_mode_update(self, context):
    global _in_update
    if _in_update:
        return
    _in_update = True
    try:
        if self.mode == 'DISTANCE' and self.live_camera:
            pass  # handled below by _update_timer_state
        else:
            apply_lod_visibility(context)
    finally:
        _in_update = False
    _update_timer_state(self, context)


def _on_live_camera_update(self, context):
    global _in_update
    if _in_update:
        return
    if self.live_camera and self.mode != 'DISTANCE':
        _in_update = True
        try:
            self.mode = 'DISTANCE'
        finally:
            _in_update = False
    _update_timer_state(self, context)


def _on_level_update(self, context):
    global _in_update
    if _in_update:
        return
    _in_update = True
    try:
        if self.mode != 'LEVEL':
            self.mode = 'LEVEL'
        apply_lod_visibility(context)
    finally:
        _in_update = False
    stop_camera_timer()


def _on_distance_update(self, context):
    global _in_update
    if _in_update:
        return
    _in_update = True
    try:
        # Manually dragging the distance slider hands control off from live camera tracking
        if self.live_camera:
            self.live_camera = False
        if self.mode != 'DISTANCE':
            self.mode = 'DISTANCE'
        apply_lod_visibility(context)
    finally:
        _in_update = False
    stop_camera_timer()


class SWGLodViewerSettings(bpy.types.PropertyGroup):
    scope: EnumProperty(
        name="Scope",
        description="Which LODs to control",
        items=(
            ('SCENE', "Scene", "Apply to all LODs in the scene"),
            ('ACTIVE', "Active", "Apply only to the active collection and its children"),
        ),
        default='SCENE',
        update=_on_scope_or_mode_update,
    )
    mode: EnumProperty(
        name="Mode",
        description="How LOD visibility is selected",
        items=(
            ('ALL', "All", "Show all LOD levels"),
            ('LEVEL', "Level", "Show a specific LOD level (L0, L1, ...)"),
            ('DISTANCE', "Distance", "Show the LOD level active at a given distance"),
        ),
        default='ALL',
        update=_on_scope_or_mode_update,
    )
    level: IntProperty(
        name="LOD Level",
        description="LOD index to display (0 = highest detail)",
        min=0,
        max=20,
        default=0,
        update=_on_level_update,
    )
    distance: FloatProperty(
        name="Distance",
        description="Simulated camera distance in meters for LOD switching (drag manually to override Live Camera)",
        min=0.0,
        soft_max=500.0,
        step=100,
        precision=1,
        unit='LENGTH',
        default=10.0,
        update=_on_distance_update,
    )
    live_camera: BoolProperty(
        name="Live Camera Distance",
        description="Automatically update LOD distance as you zoom, orbit, or move the 3D Viewport camera",
        default=True,
        update=_on_live_camera_update,
    )


class SWG_OT_lod_level_step(bpy.types.Operator):
    bl_idname = "object.swg_lod_level_step"
    bl_label = "Step LOD Level"
    bl_description = "Step visible LOD level up or down across all LODs in scope"
    bl_options = {'REGISTER', 'UNDO'}

    delta: IntProperty(name="Delta", default=1)

    def execute(self, context):
        settings = context.scene.swg_lod_viewer
        groups, max_level, _ = get_lod_stats(context)
        if groups == 0:
            self.report({'INFO'}, "No SWG LOD collections found in scope")
            return {'CANCELLED'}

        if settings.mode != 'LEVEL':
            new_level = 0 if self.delta > 0 else max_level
        else:
            new_level = max(0, min(max_level, settings.level + self.delta))

        global _in_update
        _in_update = True
        try:
            settings.mode = 'LEVEL'
            settings.level = new_level
            apply_lod_visibility(context)
        finally:
            _in_update = False
        stop_camera_timer()

        return {'FINISHED'}


class SWG_OT_lod_set_level(bpy.types.Operator):
    bl_idname = "object.swg_lod_set_level"
    bl_label = "Set LOD Level"
    bl_description = "Show only the specified LOD level across all LODs in scope"
    bl_options = {'REGISTER', 'UNDO'}

    level: IntProperty(name="Level", min=0, max=20, default=0)

    def execute(self, context):
        settings = context.scene.swg_lod_viewer
        global _in_update
        _in_update = True
        try:
            settings.mode = 'LEVEL'
            settings.level = self.level
            apply_lod_visibility(context)
        finally:
            _in_update = False
        stop_camera_timer()
        return {'FINISHED'}


class SWG_OT_lod_show_all(bpy.types.Operator):
    bl_idname = "object.swg_lod_show_all"
    bl_label = "Show All LODs"
    bl_description = "Restore visibility for all LOD levels in scope"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.swg_lod_viewer
        global _in_update
        _in_update = True
        try:
            settings.mode = 'ALL'
            apply_lod_visibility(context)
        finally:
            _in_update = False
        stop_camera_timer()
        return {'FINISHED'}


class VIEW3D_PT_SWG_lod_viewer(bpy.types.Panel):
    bl_label = "LOD Viewer"
    bl_idname = "VIEW3D_PT_SWG_lod_viewer"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'SWG'

    def draw(self, context):
        layout = self.layout
        settings = context.scene.swg_lod_viewer
        groups, max_level, max_dist = get_lod_stats(context)

        row = layout.row(align=True)
        row.prop(settings, "scope", expand=True)

        row = layout.row(align=True)
        row.prop(settings, "mode", expand=True)

        if groups == 0:
            layout.label(text="No LODs found in scope", icon='INFO')
            return

        if settings.mode in ('ALL', 'LEVEL'):
            box = layout.box()
            row = box.row(align=True)
            op_prev = row.operator(SWG_OT_lod_level_step.bl_idname, text="", icon='REMOVE')
            op_prev.delta = -1
            if settings.mode == 'LEVEL':
                row.prop(settings, "level", text="LOD")
            else:
                row.operator(SWG_OT_lod_set_level.bl_idname, text="Showing All (click for L0)").level = 0
            op_next = row.operator(SWG_OT_lod_level_step.bl_idname, text="", icon='ADD')
            op_next.delta = 1

            # Quick-jump buttons: All, L0, L1, ...
            qrow = box.row(align=True)
            qrow.operator(
                SWG_OT_lod_show_all.bl_idname,
                text="All",
                depress=(settings.mode == 'ALL'),
            )
            btn_count = min(max_level + 1, 8)
            for lvl in range(btn_count):
                op = qrow.operator(
                    SWG_OT_lod_set_level.bl_idname,
                    text=f"L{lvl}",
                    depress=(settings.mode == 'LEVEL' and settings.level == lvl),
                )
                op.level = lvl

        else:  # 'DISTANCE'
            box = layout.box()
            row = box.row(align=True)
            row.prop(settings, "live_camera", toggle=True, icon='VIEW_CAMERA')
            row = box.row(align=True)
            row.prop(settings, "distance", slider=True)

        info = f"{groups} LOD group{'s' if groups != 1 else ''} (L0-L{max_level}"
        if max_dist > 0.0:
            info += f", max {max_dist:.0f}m"
        info += ")"
        layout.label(text=info)


classes = (
    SWGLodViewerSettings,
    SWG_OT_lod_level_step,
    SWG_OT_lod_set_level,
    SWG_OT_lod_show_all,
    VIEW3D_PT_SWG_lod_viewer,
)
