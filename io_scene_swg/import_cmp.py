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

import os, bpy

from . import import_msh
from . import import_flr
from . import swg_types
from . import support


def _resolve_part_file(part_filename, swg_root):
    part_file = support.find_file(part_filename, swg_root)
    if part_file is None:
        part_file = support.find_file(os.path.join("appearance", part_filename), swg_root)
    if part_file and part_file.lower().endswith(".apt"):
        apt = swg_types.AptFile(part_file)
        apt.load()
        part_file = apt.get_reference_fullpath(swg_root)
    return part_file


def load_new(context,
             filepath,
             *,
             parent=None,
             flip_uv_vertical=False,
             remove_duplicate_verts=True,
             do_floor=True,
             do_collision=True,
             visited=None
             ):
    from . import import_lod

    s = context.preferences.addons[__package__].preferences.swg_root

    norm_path = os.path.normcase(os.path.abspath(filepath))
    if visited is None:
        visited = frozenset()
    if norm_path in visited:
        print(f"Warning: Detected cyclic CMP reference, skipping: {filepath}")
        return ('CANCELLED', None)
    next_visited = visited | {norm_path}

    cmpFile = swg_types.CmpFile(filepath)
    if not cmpFile.load(filepath):
        return ('CANCELLED', None)

    name = os.path.basename(filepath).rsplit(".", 1)[0]
    print(f'Imported cmp: {filepath} Flip UV: {flip_uv_vertical}')

    if parent is None:
        parent = bpy.context.scene.collection

    collection = bpy.data.collections.new(name)
    parent.children.link(collection)

    parts = bpy.data.collections.new("Parts")
    collection.children.link(parts)

    hardpoints = bpy.data.collections.new("Hardpoints")
    collection.children.link(hardpoints)

    if do_floor or cmpFile.floor is not None:
        floorCol = bpy.data.collections.new("Floor")
        collection.children.link(floorCol)
        if cmpFile.floor is not None:
            floor_path = support.find_file(cmpFile.floor, s)
            if floor_path:
                import_flr.import_flr(context, floor_path, collection=floorCol)
            else:
                print(f"Didn't find floor_file: {cmpFile.floor}")

    radarCol = bpy.data.collections.new("Radar")
    collection.children.link(radarCol)
    if cmpFile.radar:
        support.add_rtw_mesh(radarCol, cmpFile.radar, "Radar")

    if do_collision or cmpFile.collision is not None:
        collision = bpy.data.collections.new("Collision")
        collection.children.link(collision)
        if cmpFile.collision is not None:
            support.add_collision_to_collection(collision, cmpFile.collision)

    for hpnts in cmpFile.hardpoints:
        support.create_hardpoint_obj(hpnts[12], hpnts[0:12], collection=hardpoints)

    for part in cmpFile.parts:
        part_matrix = support.swg_transform_to_blender_matrix(part.transform)
        is_identity = support.is_identity_swg_transform(part.transform)
        part_file = _resolve_part_file(part.filename, s)

        if part_file and part_file.lower().endswith(".lod"):
            print(f"Importing CMP LOD part: {part.filename} from {part_file}")
            res = import_lod.load_new(
                context,
                part_file,
                parent=parts,
                flip_uv_vertical=flip_uv_vertical,
                remove_duplicate_verts=remove_duplicate_verts,
                do_floor=True,
                do_collision=True,
            )
            if isinstance(res, tuple) and res[0] == 'SUCCESS':
                if not is_identity:
                    support.apply_part_transform_to_collection(res[1], part_matrix)
            else:
                print(f"Warning: Failed to import CMP LOD part: {part_file}")

        elif part_file and part_file.lower().endswith(".cmp"):
            print(f"Importing nested CMP part: {part.filename} from {part_file}")
            res = load_new(
                context,
                part_file,
                parent=parts,
                flip_uv_vertical=flip_uv_vertical,
                remove_duplicate_verts=remove_duplicate_verts,
                do_floor=True,
                do_collision=True,
                visited=next_visited,
            )
            if isinstance(res, tuple) and res[0] == 'SUCCESS':
                if not is_identity:
                    support.apply_part_transform_to_collection(res[1], part_matrix)
            else:
                print(f"Warning: Failed to import nested CMP part: {part_file}")

        elif part_file and part_file.lower().endswith(".msh"):
            print(f"Importing CMP MSH part: {part.filename} from {part_file}")
            obj = import_msh.import_msh(
                context,
                part_file,
                parts,
                flip_uv_vertical,
                remove_duplicate_verts,
                False,
            )
            if obj and not isinstance(obj, set) and not is_identity:
                obj.matrix_world = part_matrix

        else:
            # External non-mesh part (e.g., .prt particle, .spr sprite) or missing file:
            # preserve as an Empty with 'part_path' so re-exporting keeps it intact.
            part_name = os.path.basename(part.filename) or part.filename
            print(f"Importing external CMP part as Empty: {part.filename}")
            empty = bpy.data.objects.new(name=part_name, object_data=None)
            empty.empty_display_type = 'PLAIN_AXES'
            empty['part_path'] = part.filename
            empty.matrix_world = part_matrix
            parts.objects.link(empty)

    return ('SUCCESS', collection)
