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

"""SWG Face Zones — replacement for removed Blender Face Maps using BOOLEAN FACE attributes.

Used for:
  - Floor (.flr) "fallthrough" triangles
  - Animated Mesh (.mgn) occlusion zones (OZC)

Because Blender 4.0+ automatically converts legacy Face Maps from older .blend files
into BOOLEAN FACE-domain mesh attributes with the same names, this module is naturally
compatible with upgraded .blend files as well as freshly imported SWG assets.
"""

import bpy
import bmesh
from bpy.props import StringProperty

INTERNAL_FACE_BOOL_ATTRS = frozenset({"sharp_face"})


def is_face_zone_attribute(attr):
    """Return True if `attr` is a user-defined BOOLEAN FACE attribute usable as an SWG face zone."""
    if attr is None:
        return False
    if attr.domain != 'FACE' or attr.data_type != 'BOOLEAN':
        return False
    if attr.name.startswith(".") or attr.name in INTERNAL_FACE_BOOL_ATTRS:
        return False
    return True


def get_face_zone_attributes(mesh):
    """Return all SWG face zone attributes on `mesh`."""
    if mesh is None:
        return []
    return [attr for attr in mesh.attributes if is_face_zone_attribute(attr)]


def find_face_zone_attribute(mesh, name, case_insensitive=False):
    """Find a face zone attribute by name on `mesh`, or return None."""
    if mesh is None:
        return None
    if not case_insensitive:
        attr = mesh.attributes.get(name)
        return attr if is_face_zone_attribute(attr) else None

    target = name.lower()
    for attr in mesh.attributes:
        if is_face_zone_attribute(attr) and attr.name.lower() == target:
            return attr
    return None


def set_face_zone(mesh, name, face_indices):
    """Create or update a BOOLEAN FACE attribute named `name` with True on `face_indices`."""
    attr = find_face_zone_attribute(mesh, name)
    if attr is None:
        attr = mesh.attributes.new(name=name, type='BOOLEAN', domain='FACE')

    poly_count = len(mesh.polygons)
    if poly_count == 0:
        return attr

    values = [False] * poly_count
    for idx in face_indices:
        if 0 <= idx < poly_count:
            values[idx] = True
    attr.data.foreach_set("value", values)
    return attr


def get_face_zone_indices(mesh, name, case_insensitive=False):
    """Return a set of polygon indices marked True in face zone `name`, or None if absent."""
    attr = find_face_zone_attribute(mesh, name, case_insensitive=case_insensitive)
    if attr is None:
        return None

    poly_count = len(mesh.polygons)
    if poly_count == 0 or len(attr.data) == 0:
        return set()

    values = [False] * len(attr.data)
    attr.data.foreach_get("value", values)
    return {i for i, val in enumerate(values) if val}


def get_all_face_zones(mesh):
    """Return a list of (zone_name, [face_index, ...]) for every SWG face zone attribute on `mesh`."""
    result = []
    if mesh is None:
        return result

    for attr in get_face_zone_attributes(mesh):
        count = len(attr.data)
        if count == 0:
            result.append((attr.name, []))
            continue
        values = [False] * count
        attr.data.foreach_get("value", values)
        indices = [i for i, val in enumerate(values) if val]
        result.append((attr.name, indices))
    return result


def get_active_face_zone(mesh):
    """Return the currently selected SWG face zone attribute on `mesh`, or None."""
    if mesh is None:
        return None
    attr = mesh.attributes.active
    return attr if is_face_zone_attribute(attr) else None


def _select_first_face_zone(mesh):
    for attr in mesh.attributes:
        if is_face_zone_attribute(attr):
            mesh.attributes.active = attr
            return


class SWG_UL_face_zones(bpy.types.UIList):
    """UIList displaying only SWG-compatible BOOLEAN FACE attributes."""

    def filter_items(self, context, data, propname):
        attributes = getattr(data, propname)
        flt_flags = []
        filter_name = self.filter_name.lower() if self.filter_name else ""
        for attr in attributes:
            if is_face_zone_attribute(attr):
                if not filter_name or filter_name in attr.name.lower():
                    flt_flags.append(self.bitflag_filter_item)
                else:
                    flt_flags.append(0)
            else:
                flt_flags.append(0)
        return flt_flags, []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            layout.prop(item, "name", text="", emboss=False, icon='FACESEL')
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text="", icon='FACESEL')


class SWG_OT_face_zone_add(bpy.types.Operator):
    """Add a new SWG Face Zone (BOOLEAN FACE attribute) to the active mesh"""
    bl_idname = "mesh.swg_face_zone_add"
    bl_label = "Add SWG Face Zone"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(
        name="Name",
        description="Name for the new face zone attribute (leave empty for automatic default)",
        default="",
    )

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == 'MESH'

    def execute(self, context):
        obj = context.object
        mesh = obj.data

        zone_name = self.name.strip()
        if not zone_name:
            if obj.name.lower().startswith("floor") and find_face_zone_attribute(mesh, "fallthrough", case_insensitive=True) is None:
                zone_name = "fallthrough"
            else:
                zone_name = "FaceZone"

        attr = mesh.attributes.new(name=zone_name, type='BOOLEAN', domain='FACE')
        mesh.attributes.active = attr
        if obj.mode == 'EDIT':
            bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class SWG_OT_face_zone_remove(bpy.types.Operator):
    """Remove the active SWG Face Zone attribute from the mesh"""
    bl_idname = "mesh.swg_face_zone_remove"
    bl_label = "Remove SWG Face Zone"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == 'MESH' and get_active_face_zone(obj.data) is not None

    def execute(self, context):
        obj = context.object
        mesh = obj.data
        attr = get_active_face_zone(mesh)
        if attr is None:
            return {'CANCELLED'}

        mesh.attributes.remove(attr)
        _select_first_face_zone(mesh)
        if obj.mode == 'EDIT':
            bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class SWG_OT_face_zone_assign(bpy.types.Operator):
    """Assign selected faces to the active SWG Face Zone"""
    bl_idname = "mesh.swg_face_zone_assign"
    bl_label = "Assign"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (
            obj is not None
            and obj.type == 'MESH'
            and obj.mode == 'EDIT'
            and get_active_face_zone(obj.data) is not None
        )

    def execute(self, context):
        mesh = context.object.data
        attr = get_active_face_zone(mesh)
        if attr is None:
            return {'CANCELLED'}

        bm = bmesh.from_edit_mesh(mesh)
        layer = bm.faces.layers.bool.get(attr.name)
        if layer is None:
            layer = bm.faces.layers.bool.new(attr.name)

        for face in bm.faces:
            if face.select:
                face[layer] = True

        bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class SWG_OT_face_zone_remove_faces(bpy.types.Operator):
    """Remove selected faces from the active SWG Face Zone"""
    bl_idname = "mesh.swg_face_zone_remove_faces"
    bl_label = "Remove"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (
            obj is not None
            and obj.type == 'MESH'
            and obj.mode == 'EDIT'
            and get_active_face_zone(obj.data) is not None
        )

    def execute(self, context):
        mesh = context.object.data
        attr = get_active_face_zone(mesh)
        if attr is None:
            return {'CANCELLED'}

        bm = bmesh.from_edit_mesh(mesh)
        layer = bm.faces.layers.bool.get(attr.name)
        if layer is not None:
            for face in bm.faces:
                if face.select:
                    face[layer] = False
            bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class SWG_OT_face_zone_select(bpy.types.Operator):
    """Select all faces belonging to the active SWG Face Zone"""
    bl_idname = "mesh.swg_face_zone_select"
    bl_label = "Select"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (
            obj is not None
            and obj.type == 'MESH'
            and obj.mode == 'EDIT'
            and get_active_face_zone(obj.data) is not None
        )

    def execute(self, context):
        mesh = context.object.data
        attr = get_active_face_zone(mesh)
        if attr is None:
            return {'CANCELLED'}

        bm = bmesh.from_edit_mesh(mesh)
        layer = bm.faces.layers.bool.get(attr.name)
        if layer is not None:
            for face in bm.faces:
                if face[layer]:
                    face.select_set(True)
            bm.select_flush_mode()
            bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class SWG_OT_face_zone_deselect(bpy.types.Operator):
    """Deselect all faces belonging to the active SWG Face Zone"""
    bl_idname = "mesh.swg_face_zone_deselect"
    bl_label = "Deselect"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (
            obj is not None
            and obj.type == 'MESH'
            and obj.mode == 'EDIT'
            and get_active_face_zone(obj.data) is not None
        )

    def execute(self, context):
        mesh = context.object.data
        attr = get_active_face_zone(mesh)
        if attr is None:
            return {'CANCELLED'}

        bm = bmesh.from_edit_mesh(mesh)
        layer = bm.faces.layers.bool.get(attr.name)
        if layer is not None:
            for face in bm.faces:
                if face[layer]:
                    face.select_set(False)
            bm.select_flush_mode()
            bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class SWG_OT_face_zone_clear(bpy.types.Operator):
    """Clear all faces from the active SWG Face Zone"""
    bl_idname = "mesh.swg_face_zone_clear"
    bl_label = "Clear Active Zone"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == 'MESH' and get_active_face_zone(obj.data) is not None

    def execute(self, context):
        obj = context.object
        mesh = obj.data
        attr = get_active_face_zone(mesh)
        if attr is None:
            return {'CANCELLED'}

        if obj.mode == 'EDIT':
            bm = bmesh.from_edit_mesh(mesh)
            layer = bm.faces.layers.bool.get(attr.name)
            if layer is not None:
                for face in bm.faces:
                    face[layer] = False
                bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        else:
            count = len(mesh.polygons)
            if count > 0:
                attr.data.foreach_set("value", [False] * count)
        return {'FINISHED'}


class SWG_OT_face_zone_sync_from_ozn(bpy.types.Operator):
    """Create missing face zone attributes matching this object's OZN_* custom properties"""
    bl_idname = "mesh.swg_face_zone_sync_from_ozn"
    bl_label = "Create Zones from OZN_* Properties"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == 'MESH'

    def execute(self, context):
        obj = context.object
        mesh = obj.data
        created = 0
        last_attr = None

        for key in obj.keys():
            if key.startswith("OZN_"):
                zone_name = key[4:]
                if zone_name and find_face_zone_attribute(mesh, zone_name) is None:
                    last_attr = mesh.attributes.new(name=zone_name, type='BOOLEAN', domain='FACE')
                    created += 1

        if last_attr is not None:
            mesh.attributes.active = last_attr
            if obj.mode == 'EDIT':
                bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)

        self.report({'INFO'}, f"Created {created} face zone(s) from OZN_* properties")
        return {'FINISHED'}


class SWG_MT_face_zone_specials(bpy.types.Menu):
    bl_label = "SWG Face Zone Specials"
    bl_idname = "SWG_MT_face_zone_specials"

    def draw(self, context):
        layout = self.layout
        op = layout.operator(SWG_OT_face_zone_add.bl_idname, text="Add 'fallthrough' Zone", icon='ADD')
        op.name = "fallthrough"
        layout.operator(SWG_OT_face_zone_sync_from_ozn.bl_idname, icon='IMPORT')
        layout.separator()
        layout.operator(SWG_OT_face_zone_clear.bl_idname, icon='X')


class DATA_PT_swg_face_zones(bpy.types.Panel):
    """Object Data Properties panel for editing SWG face zones (MGN occlusion zones & FLR fallthroughs)."""
    bl_label = "SWG Face Zones"
    bl_idname = "DATA_PT_swg_face_zones"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'data'

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == 'MESH'

    def draw(self, context):
        layout = self.layout
        obj = context.object
        mesh = obj.data

        row = layout.row()
        row.template_list(
            "SWG_UL_face_zones",
            "",
            mesh,
            "attributes",
            mesh.attributes,
            "active_index",
            rows=4,
        )

        col = row.column(align=True)
        col.operator(SWG_OT_face_zone_add.bl_idname, icon='ADD', text="")
        col.operator(SWG_OT_face_zone_remove.bl_idname, icon='REMOVE', text="")
        col.separator()
        col.menu(SWG_MT_face_zone_specials.bl_idname, icon='DOWNARROW_HLT', text="")

        if obj.mode == 'EDIT':
            row = layout.row(align=True)
            row.operator(SWG_OT_face_zone_assign.bl_idname, text="Assign")
            row.operator(SWG_OT_face_zone_remove_faces.bl_idname, text="Remove")

            row = layout.row(align=True)
            row.operator(SWG_OT_face_zone_select.bl_idname, text="Select")
            row.operator(SWG_OT_face_zone_deselect.bl_idname, text="Deselect")
        elif get_face_zone_attributes(mesh):
            layout.label(text="Enter Edit Mode to assign or select faces", icon='INFO')


classes = (
    SWG_UL_face_zones,
    SWG_OT_face_zone_add,
    SWG_OT_face_zone_remove,
    SWG_OT_face_zone_assign,
    SWG_OT_face_zone_remove_faces,
    SWG_OT_face_zone_select,
    SWG_OT_face_zone_deselect,
    SWG_OT_face_zone_clear,
    SWG_OT_face_zone_sync_from_ozn,
    SWG_MT_face_zone_specials,
    DATA_PT_swg_face_zones,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
