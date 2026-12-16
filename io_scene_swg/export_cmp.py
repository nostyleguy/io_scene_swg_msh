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

import os
import bpy
import time, datetime

from mathutils import Vector

from . import swg_types
from . import export_flr
from . import export_msh
from . import support
from . import extents


def _relative_swg_transform(obj, parent_transform_obj=None):
    if obj is None:
        return [
            1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
        ]
    mat = obj.matrix_world
    if parent_transform_obj is not None:
        mat = parent_transform_obj.matrix_world.inverted() @ mat
    return support.blender_matrix_to_swg_transform(mat)


def save(context, filepath, *, flip_uv_vertical=False, export_children=True):
    collection = bpy.context.view_layer.active_layer_collection.collection
    if collection is not None:
        dirname = os.path.dirname(filepath)
        fullpath = os.path.join(dirname, collection.name + ".cmp")
        extract_dir = context.preferences.addons[__package__].preferences.swg_root
        return export_one(fullpath, extract_dir, collection, flip_uv_vertical, export_children, write_apt=True)
    else:
        return {'CANCELLED'}


def export_one(fullpath, extract_dir, collection, flip_uv_vertical, export_children, write_apt=True):
    from . import export_lod

    cmpName = os.path.splitext(os.path.basename(fullpath))[0]
    print(f"CMP Name: {cmpName}")

    appearanceDirname = os.path.dirname(os.path.dirname(fullpath))

    cmpFile = swg_types.CmpFile(fullpath)
    start = time.time()
    print(f'Exporting cmp: {fullpath} Flip UV: {flip_uv_vertical}')

    partsCol = None
    hardpointsCol = None
    collisionCol = None
    floorCol = None
    radarCol = None

    for child in collection.children:
        if child.name.startswith("Parts"):
            partsCol = child
        elif child.name.startswith("Hardpoints"):
            hardpointsCol = child
        elif child.name.startswith("Collision"):
            collisionCol = child
        elif child.name.startswith("Floor"):
            floorCol = child
        elif child.name.startswith("Radar"):
            radarCol = child

    if partsCol is None:
        print("Error. No 'Parts' collection. Aborting!")
        return {'CANCELLED'}

    parent_transform_obj = support.get_part_transform_obj(collection)
    total_extents = None
    part_idx = 0

    for child_col in partsCol.children:
        if support.is_lod_collection(child_col):
            reference = f'lod/{cmpName}_c{part_idx}.lod'
            lodPath = os.path.join(appearanceDirname, reference)
            child_t_obj = support.get_part_transform_obj(child_col)
            swg_transform = _relative_swg_transform(child_t_obj, parent_transform_obj)
            cmpFile.parts.append(swg_types.CmpPart(reference, swg_transform))

            child_ext = export_lod.get_extents(child_col)
            child_ext = support.transform_box_extents(child_ext, swg_transform)
            if child_ext is not None:
                if total_extents is None:
                    total_extents = child_ext
                else:
                    total_extents.expand(child_ext)

            if export_children:
                os.makedirs(os.path.dirname(lodPath), exist_ok=True)
                print(f"Exporting CMP child LOD {child_col.name} to {lodPath}")
                res = export_lod.export_one(lodPath, extract_dir, child_col, flip_uv_vertical, export_children, write_apt=False)
                if 'FINISHED' not in res:
                    print(f"Error exporting CMP child LOD: {child_col.name}")
                    return {'CANCELLED'}
            part_idx += 1

        elif support.is_cmp_collection(child_col):
            reference = f'component/{cmpName}_c{part_idx}.cmp'
            childCmpPath = os.path.join(appearanceDirname, reference)
            child_t_obj = support.get_part_transform_obj(child_col)
            swg_transform = _relative_swg_transform(child_t_obj, parent_transform_obj)
            cmpFile.parts.append(swg_types.CmpPart(reference, swg_transform))

            child_ext = get_extents(child_col)
            child_ext = support.transform_box_extents(child_ext, swg_transform)
            if child_ext is not None:
                if total_extents is None:
                    total_extents = child_ext
                else:
                    total_extents.expand(child_ext)

            if export_children:
                os.makedirs(os.path.dirname(childCmpPath), exist_ok=True)
                print(f"Exporting nested CMP {child_col.name} to {childCmpPath}")
                res = export_one(childCmpPath, extract_dir, child_col, flip_uv_vertical, export_children, write_apt=False)
                if 'FINISHED' not in res:
                    print(f"Error exporting nested CMP: {child_col.name}")
                    return {'CANCELLED'}
            part_idx += 1

        else:
            print(f"Warning: Unhandled child collection in CMP Parts: {child_col.name}")

    for obj in partsCol.objects:
        if obj.type == 'MESH':
            reference = f'mesh/{cmpName}_c{part_idx}.msh'
            mshPath = os.path.join(appearanceDirname, reference)
            swg_transform = _relative_swg_transform(obj, parent_transform_obj)
            cmpFile.parts.append(swg_types.CmpPart(reference, swg_transform))

            obj_ext = export_msh.get_extents(obj)
            obj_ext = support.transform_box_extents(obj_ext, swg_transform)
            if obj_ext is not None:
                if total_extents is None:
                    total_extents = obj_ext
                else:
                    total_extents.expand(obj_ext)

            if export_children:
                os.makedirs(os.path.dirname(mshPath), exist_ok=True)
                print(f"Exporting CMP child MSH {obj.name} to {mshPath}")
                res = export_msh.export_one(mshPath, extract_dir, obj, flip_uv_vertical)
                if 'FINISHED' not in res:
                    print(f"Error exporting CMP child MSH: {obj.name}")
                    return {'CANCELLED'}
            part_idx += 1

        elif obj.type == 'EMPTY' and 'part_path' in obj:
            reference = obj['part_path']
            swg_transform = _relative_swg_transform(obj, parent_transform_obj)
            cmpFile.parts.append(swg_types.CmpPart(reference, swg_transform))

    if total_extents is not None:
        cmpFile.extents = total_extents
    else:
        cmpFile.extents = extents.NullExtents()
        print(f"Warning! Computed NO extents for CMP {cmpName}.")

    if collisionCol:
        cmpFile.collision = support.create_extents_from_collection(collisionCol)
    else:
        cmpFile.collision = extents.NullExtents()

    if hardpointsCol:
        for ob in hardpointsCol.all_objects:
            if ob.type == 'EMPTY' and ob.empty_display_type == "ARROWS":
                cmpFile.hardpoints.append(support.hardpoint_from_obj(ob, parent_transform_obj))

    if floorCol is not None and len(floorCol.all_objects) > 0:
        if len(floorCol.all_objects) > 1:
            print(f"Warning! Floor Collection ({floorCol.name}) has more than 1 object. Will only export the first MESH-type object as the floor!")

        floor = None
        for obj in floorCol.all_objects:
            if obj.type == "MESH":
                floor = obj
                print(f"Floor is: {obj.name}")
                break

        if floor is None:
            print(f"Error! None of the objects in Floor Collection ({floorCol.name}) are meshes. No floor will be exported!")
        else:
            cmpFile.floor = f'appearance/collision/{floor.name}.flr'
            floorPath = os.path.join(appearanceDirname, 'collision', f'{floor.name}.flr')
            os.makedirs(os.path.dirname(floorPath), exist_ok=True)
            print(f"Exporting floor {floor.name} to {floorPath}")
            export_flr.export_one(floorPath, floor, [])

    if radarCol is not None:
        for obj in radarCol.all_objects:
            if obj.type == "MESH" and obj.name.startswith("Radar"):
                cmpFile.radar = support.obj_to_idtl(obj)
                break

    print(f"Assembling final CMP IFF ... ")
    os.makedirs(os.path.dirname(fullpath) or '.', exist_ok=True)
    cmpFile.write(fullpath)
    now = time.time()
    print(f"Successfully wrote: {fullpath} Duration: " + str(datetime.timedelta(seconds=(now - start))))

    if write_apt:
        apt = swg_types.AptFile(f"{appearanceDirname}/{cmpName}.apt", f"appearance/component/{cmpName}.cmp")
        apt.write()

    return {'FINISHED'}


def get_extents(collection):
    from . import export_lod

    partsCol = None
    for child in collection.children:
        if child.name.startswith("Parts"):
            partsCol = child
            break

    if partsCol is None:
        print(f"Error. No 'Parts' collection in CMP {collection.name}.")
        return None

    parent_transform_obj = support.get_part_transform_obj(collection)
    total_extents = None

    for child_col in partsCol.children:
        child_t_obj = support.get_part_transform_obj(child_col)
        swg_transform = _relative_swg_transform(child_t_obj, parent_transform_obj)
        child_ext = None
        if support.is_lod_collection(child_col):
            child_ext = export_lod.get_extents(child_col)
        elif support.is_cmp_collection(child_col):
            child_ext = get_extents(child_col)
        child_ext = support.transform_box_extents(child_ext, swg_transform)
        if child_ext is not None:
            if total_extents is None:
                total_extents = child_ext
            else:
                total_extents.expand(child_ext)

    for obj in partsCol.objects:
        if obj.type == 'MESH':
            swg_transform = _relative_swg_transform(obj, parent_transform_obj)
            obj_ext = export_msh.get_extents(obj)
            obj_ext = support.transform_box_extents(obj_ext, swg_transform)
            if obj_ext is not None:
                if total_extents is None:
                    total_extents = obj_ext
                else:
                    total_extents.expand(obj_ext)

    return total_extents


def avg_vert_position_in_blender(collection):
    from . import export_lod

    partsCol = None
    for child in collection.children:
        if child.name.startswith("Parts"):
            partsCol = child
            break

    if partsCol is None:
        print(f"Error. No 'Parts' collection in CMP {collection.name}.")
        return None

    positions = []
    for child_col in partsCol.children:
        pos = None
        if support.is_lod_collection(child_col):
            pos = export_lod.avg_vert_position_in_blender(child_col)
        elif support.is_cmp_collection(child_col):
            pos = avg_vert_position_in_blender(child_col)
        if pos is not None:
            child_t_obj = support.get_part_transform_obj(child_col)
            if child_t_obj is not None:
                pos = child_t_obj.matrix_world @ pos
            positions.append(pos)

    for obj in partsCol.objects:
        if obj.type == 'MESH':
            pos = export_msh.avg_vert_position_in_blender(obj)
            if pos is not None:
                positions.append(obj.matrix_world @ pos)

    if len(positions) > 0:
        total = Vector((0.0, 0.0, 0.0))
        for p in positions:
            total += p
        return total / len(positions)
    return None
