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
import base64
import bmesh
import time, datetime, array, functools, math
from . import vector3D
from . import swg_types
from . import vertex_buffer_format
from . import data_types
from . import export_flr
from . import export_msh
from . import support
from . import extents

from mathutils import Matrix, Vector, Color
from bpy_extras import io_utils, node_shader_utils

from bpy_extras.wm_utils.progress_report import (
    ProgressReport,
    ProgressReportSubstep,
)

def mesh_triangulate(me):
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()

def save(context, filepath, *, flip_uv_vertical=False, export_children=True):
    collection = bpy.context.view_layer.active_layer_collection.collection
    if collection != None:
        dirname = os.path.dirname(filepath)
        fullpath = os.path.join(dirname, collection.name+".lod")
        extract_dir=context.preferences.addons[__package__].preferences.swg_root
        return export_one(fullpath, extract_dir, collection, flip_uv_vertical, export_children, write_apt=True)
    else:
        return {'CANCELLED'}

def export_one(fullpath, extract_dir, collection, flip_uv_vertical, export_children, write_apt=True):
    from . import export_cmp

    lodName = os.path.splitext(os.path.basename(fullpath))[0]
    print(f"LOD Name: {lodName}")

    appearanceDirname = os.path.dirname(os.path.dirname(fullpath))

    lodFile = swg_types.LodFile(fullpath)
    start = time.time()
    print(f'Exporting lod: {fullpath} Flip UV: {flip_uv_vertical}')
    
    meshCol = None
    hardpointsCol = None
    collisionCol = None
    floorCol = None
    rtwCol = None

    for child in collection.children:
        if child.name.startswith("LODs"):
            meshCol = child
        elif child.name.startswith("Hardpoints"):
            hardpointsCol = child
        elif child.name.startswith("Collision"):
            collisionCol = child
        elif child.name.startswith("Floor"):
            floorCol = child
        elif child.name.startswith("Radar/Test/Write"):
            rtwCol = child

    if meshCol == None:
        print("Error. No 'LODs' collection. Aborting!")
        return {'CANCELLED'}

    total_extents = get_extents(collection)
    if total_extents != None:
        lodFile.extents = total_extents
    else:
        lodFile.extents = extents.NullExtents()
        print(f"Error! Computed NO extents for LOD. Was there no geometry??")

    lod_items = []
    for child in meshCol.objects:
        if child.type != 'MESH':
            continue
        if not 'distance' in child:
            print(f"Error. LOD Child: {child.name} doesn't have 'distance' CustomProperty. Please set it!")
            return {'CANCELLED'}
        lod_items.append(('MSH', child, child['distance']))

    for child_col in meshCol.children:
        if support.is_cmp_collection(child_col):
            if not 'distance' in child_col:
                print(f"Error. LOD Child CMP: {child_col.name} doesn't have 'distance' CustomProperty. Please set it!")
                return {'CANCELLED'}
            lod_items.append(('CMP', child_col, child_col['distance']))
        elif support.is_lod_collection(child_col):
            if not 'distance' in child_col:
                print(f"Error. LOD Child LOD: {child_col.name} doesn't have 'distance' CustomProperty. Please set it!")
                return {'CANCELLED'}
            lod_items.append(('LOD', child_col, child_col['distance']))
        else:
            print(f"Warning: Skipping unhandled child collection in LODs: {child_col.name}")

    sorted_lod_items = sorted(lod_items, key=lambda x: x[2])
    
    last_min = 0
    current_lod_index = 0
    for kind, item, dist in sorted_lod_items:
        if kind == 'MSH':
            reference = f'mesh/{lodName}_l{current_lod_index}.msh'
            mshPath = os.path.join(appearanceDirname, reference)
            print(f"Should export {reference} with distance: {last_min} - {dist}")
            lodFile.lods[current_lod_index] = [last_min, dist, reference]
            if export_children:
                os.makedirs(os.path.dirname(mshPath), exist_ok=True)
                print(f"Exporting msh {item.name} to {mshPath}")
                res = export_msh.export_one(mshPath, extract_dir, item, flip_uv_vertical)
                if 'FINISHED' not in res:
                    return {'CANCELLED'}
        elif kind == 'CMP':
            reference = f'component/{lodName}_l{current_lod_index}.cmp'
            cmpPath = os.path.join(appearanceDirname, reference)
            print(f"Should export {reference} with distance: {last_min} - {dist}")
            lodFile.lods[current_lod_index] = [last_min, dist, reference]
            if export_children:
                os.makedirs(os.path.dirname(cmpPath), exist_ok=True)
                print(f"Exporting cmp {item.name} to {cmpPath}")
                res = export_cmp.export_one(cmpPath, extract_dir, item, flip_uv_vertical, export_children, write_apt=False)
                if 'FINISHED' not in res:
                    return {'CANCELLED'}
        elif kind == 'LOD':
            reference = f'lod/{lodName}_l{current_lod_index}.lod'
            nestedLodPath = os.path.join(appearanceDirname, reference)
            print(f"Should export {reference} with distance: {last_min} - {dist}")
            lodFile.lods[current_lod_index] = [last_min, dist, reference]
            if export_children:
                os.makedirs(os.path.dirname(nestedLodPath), exist_ok=True)
                print(f"Exporting nested lod {item.name} to {nestedLodPath}")
                res = export_one(nestedLodPath, extract_dir, item, flip_uv_vertical, export_children, write_apt=False)
                if 'FINISHED' not in res:
                    return {'CANCELLED'}

        last_min = dist
        current_lod_index += 1

    if collisionCol:
        lodFile.collision = support.create_extents_from_collection(collisionCol)
    else:
        lodFile.collision = extents.NullExtents()
        
    parent_transform_obj = support.get_part_transform_obj(collection)
    if hardpointsCol:
        for ob in hardpointsCol.all_objects:
            if ob.type == 'EMPTY' and ob.empty_display_type == "ARROWS":
                lodFile.hardpoints.append(support.hardpoint_from_obj(ob, parent_transform_obj))

    if floorCol != None and len(floorCol.all_objects) > 0:
        if len(floorCol.all_objects) > 1:
            print(f"Warning! Floor Collection ({floorCol.name}) has more than 1 object. Will only export the first MESH-type object as the floor!")
        
        floor = None
        for obj in floorCol.all_objects:
            if obj.type == "MESH":
                floor = obj
                print(f"Floor is: {obj.name}")
                break

        if floor == None:
            print(f"Error! None of the objects in Floor Collection ({floorCol.name}) are meshes. No floor will be exported!")
        else:
            lodFile.floor = f'appearance/collision/{floor.name}.flr'
            print(f"Dirname: {appearanceDirname}")
            floorPath = f'{appearanceDirname}/collision/{floor.name}.flr'
            if not os.path.exists(os.path.dirname(floorPath)):
                os.makedirs(os.path.dirname(floorPath))
            print(f"Exporting floor {floor.name} to {floorPath}")
            export_flr.export_one(floorPath, floor, [])

    if rtwCol != None:
        for obj in rtwCol.all_objects:
            if obj.type == "MESH" and obj.name.startswith("Radar"):
                lodFile.radar = support.obj_to_idtl(obj)
            if obj.type == "MESH" and obj.name.startswith("Test"):
                lodFile.testshape = support.obj_to_idtl(obj)
            if obj.type == "MESH" and obj.name.startswith("Write"):
                lodFile.writeshape = support.obj_to_idtl(obj)
    else:
        print(f"Warning! No 'Radar/Test/Write' collection. Won't have any of those.")

    print(f"Assembling final IFF ... ")
    os.makedirs(os.path.dirname(fullpath) or '.', exist_ok=True)
    lodFile.write(fullpath)
    now = time.time()
    print(f"Successfully wrote: {fullpath} Duration: " + str(datetime.timedelta(seconds=(now-start))))
    
    if write_apt:
        apt = swg_types.AptFile(f"{appearanceDirname}/{lodName}.apt", f"appearance/lod/{lodName}.lod")
        apt.write()

    return {'FINISHED'}

def get_extents(collection):
    from . import export_cmp

    meshCol = None
    for child in collection.children:
        if child.name.startswith("LODs"):
            meshCol = child
            break

    if meshCol == None:
        print("Error. No 'LODs' collection. Aborting!")
        return None

    total_extents = None
    for obj in meshCol.objects:
        if obj.type != 'MESH':
            continue
        print(f"Getting extents for: {obj.name}")
        obj_extents = export_msh.get_extents(obj)
        if obj_extents is None:
            continue
        if total_extents == None:
            total_extents = obj_extents
        else:
            print(f'Expanding with extents from {obj.name} {obj_extents.min} to {obj_extents.max}')
            total_extents.expand(obj_extents)

    for child_col in meshCol.children:
        child_extents = None
        if support.is_cmp_collection(child_col):
            child_extents = export_cmp.get_extents(child_col)
        elif support.is_lod_collection(child_col):
            child_extents = get_extents(child_col)
        if child_extents is None:
            continue
        if total_extents == None:
            total_extents = child_extents
        else:
            total_extents.expand(child_extents)

    return total_extents

def avg_vert_position_in_blender(collection):
    from . import export_cmp

    meshCol = None
    for child in collection.children:
        if child.name.startswith("LODs"):
            meshCol = child
            break

    if meshCol == None:
        print("Error. No 'LODs' collection. Aborting!")
        return None

    positions = []
    for obj in meshCol.objects:
        if obj.type == 'MESH':
            pos = export_msh.avg_vert_position_in_blender(obj)
            if pos is not None:
                positions.append(pos)

    for child_col in meshCol.children:
        pos = None
        if support.is_cmp_collection(child_col):
            pos = export_cmp.avg_vert_position_in_blender(child_col)
        elif support.is_lod_collection(child_col):
            pos = avg_vert_position_in_blender(child_col)
        if pos is not None:
            positions.append(pos)

    if len(positions) > 0:
        total = Vector((0.0, 0.0, 0.0))
        for p in positions:
            total += p
        return total / len(positions)
    else:
        return None