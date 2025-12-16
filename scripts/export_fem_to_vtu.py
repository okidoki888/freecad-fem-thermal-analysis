# -*- coding: utf-8 -*-
"""
export_fem_to_vtu.py
Export FreeCAD FEM temperature results to VTU format (ParaView-compatible).

Headless export (no GUI): extracts nodes, cells (tetra preferred), and Temperature field
from CCX_Results objects after FEM solve.
"""

import os
import sys
import numpy as np

try:
    import meshio
except ImportError:
    raise ImportError("meshio not installed. Install with: pip install meshio numpy")


def export_temperature_to_vtu(doc, out_vtu_path: str, csv_nodes=None) -> dict:
    """
    Export CCX temperature field to VTU.
    
    Args:
        doc: FreeCAD document with FEM results loaded
        out_vtu_path: Path to output .vtu file
        csv_nodes: Optional path to CSV with node coordinates (for debugging)
    
    Returns:
        dict with keys: n_points, n_cells, tmin, tmax, result_obj_name, 
                       mesh_obj_name, cell_type, error (if any)
    """
    result = {
        "n_points": 0,
        "n_cells": 0,
        "tmin": None,
        "tmax": None,
        "result_obj_name": None,
        "mesh_obj_name": None,
        "cell_type": None,
        "error": None,
    }
    
    try:
        # Find result object
        result_obj = None
        for name_try in ["CCX_Results001", "CCX_Results", "CCX_Results002", "CCX_Results003"]:
            result_obj = doc.getObject(name_try)
            if result_obj:
                break
        
        if not result_obj:
            # Fallback: search by TypeId
            for obj in doc.Objects:
                type_id = getattr(obj, "TypeId", "")
                if "Fem::Result" in type_id or "Fem::FemResult" in type_id:
                    result_obj = obj
                    break
        
        if not result_obj:
            raise RuntimeError("No FEM result object found in document. Check that fea.load_results() was called.")
        
        result["result_obj_name"] = result_obj.Name
        
        # Extract temperature array
        props = set(getattr(result_obj, "PropertiesList", []))
        temp_array = None
        temp_prop_name = None
        
        for key in ["Temperature", "NodalTemperature", "Temperatures", "Temp"]:
            if key in props:
                temp_array = getattr(result_obj, key)
                if isinstance(temp_array, (list, tuple)) and len(temp_array) > 0:
                    temp_prop_name = key
                    break
        
        if temp_array is None:
            raise RuntimeError(f"Temperature not found in result object. Available properties: {list(props)}")
        
        temp_array = np.array(temp_array, dtype=float)
        result["tmin"] = float(np.min(temp_array))
        result["tmax"] = float(np.max(temp_array))
        
        # Find mesh object
        mesh_obj = None
        
        # Try property reference first
        if "Mesh" in props:
            mesh_ref = getattr(result_obj, "Mesh", None)
            if mesh_ref:
                if isinstance(mesh_ref, str):
                    mesh_obj = doc.getObject(mesh_ref)
                else:
                    mesh_obj = mesh_ref
        
        if not mesh_obj:
            # Try common names
            for name_try in ["CCX_Results_Mesh001", "CCX_Results_Mesh", "Results_Mesh001", "Results_Mesh"]:
                mesh_obj = doc.getObject(name_try)
                if mesh_obj:
                    break
        
        if not mesh_obj:
            # Fallback: search by TypeId or name
            for obj in doc.Objects:
                type_id = getattr(obj, "TypeId", "")
                name = getattr(obj, "Name", "")
                if ("Fem::FemMeshObject" in type_id or "FemMesh" in type_id or 
                    "Results_Mesh" in name):
                    mesh_obj = obj
                    break
        
        if not mesh_obj:
            raise RuntimeError("No FEM mesh object found. Check that results were loaded correctly.")
        
        result["mesh_obj_name"] = mesh_obj.Name
        
        # Extract nodes
        femmesh = mesh_obj.FemMesh
        
        # Get nodes: usually dict id->Vector
        nodes_dict = getattr(femmesh, "Nodes", None)
        if nodes_dict is None:
            # Try alternative API
            nodes_dict = getattr(femmesh, "getNodes", lambda: {})()
        
        if not nodes_dict:
            raise RuntimeError("FemMesh has no Nodes. Available attributes: " + str([a for a in dir(femmesh) if not a.startswith("_")]))
        
        # Sort node IDs for stable ordering
        node_ids = sorted(nodes_dict.keys())
        n_points = len(node_ids)
        result["n_points"] = n_points
        
        # Convert to numpy array (N, 3)
        points = np.zeros((n_points, 3))
        node_id_to_index = {}
        for idx, node_id in enumerate(node_ids):
            vec = nodes_dict[node_id]
            # Handle FreeCAD Vector type
            if hasattr(vec, "x"):
                points[idx, 0] = float(vec.x)
                points[idx, 1] = float(vec.y)
                points[idx, 2] = float(vec.z)
            elif isinstance(vec, (list, tuple)) and len(vec) >= 3:
                points[idx, :] = [float(vec[0]), float(vec[1]), float(vec[2])]
            node_id_to_index[node_id] = idx
        
        # Check temperature array length
        if len(temp_array) != n_points:
            # Try to map by node IDs if possible
            raise RuntimeError(f"Temperature array length ({len(temp_array)}) != number of nodes ({n_points}). "
                             f"Result object may have different node ordering.")
        
        # Extract cells (prefer tetra)
        cells = None
        cell_type = None
        
        # Try using getElementNodes API (more reliable than direct Volumes access)
        getElementNodes = getattr(femmesh, "getElementNodes", None)
        tetra_count = getattr(femmesh, "TetraCount", 0)
        
        if getElementNodes and tetra_count > 0:
            try:
                tetra_list = []
                # Volumes are typically indexed starting from 1
                for vol_id in range(1, tetra_count + 1):
                    try:
                        node_list = getElementNodes(vol_id)
                        if isinstance(node_list, (list, tuple)) and len(node_list) >= 4:
                            # Convert node IDs to indices
                            try:
                                tetra_indices = [node_id_to_index[nid] for nid in node_list[:4]]
                                tetra_list.append(tetra_indices)
                            except KeyError:
                                continue
                    except (IndexError, AttributeError, TypeError):
                        continue
                
                if tetra_list:
                    cells = {"tetra": np.array(tetra_list, dtype=int)}
                    cell_type = "tetra"
                    result["n_cells"] = len(tetra_list)
            except Exception as e:
                print(f"Warning: Failed to extract tetra via getElementNodes: {e}")
        
        # Fallback: try Volumes as dict/tuple
        if cells is None:
            volumes = getattr(femmesh, "Volumes", None)
            if volumes:
                try:
                    # Volumes might be dict, tuple, or list
                    tetra_list = []
                    if isinstance(volumes, dict):
                        for vol_id, node_list in volumes.items():
                            if isinstance(node_list, (list, tuple)) and len(node_list) >= 4:
                                try:
                                    tetra_indices = [node_id_to_index[nid] for nid in node_list[:4]]
                                    tetra_list.append(tetra_indices)
                                except KeyError:
                                    continue
                    elif isinstance(volumes, (list, tuple)):
                        # If it's a list/tuple, iterate directly
                        for node_list in volumes:
                            if isinstance(node_list, (list, tuple)) and len(node_list) >= 4:
                                try:
                                    tetra_indices = [node_id_to_index[nid] for nid in node_list[:4]]
                                    tetra_list.append(tetra_indices)
                                except KeyError:
                                    continue
                    
                    if tetra_list:
                        cells = {"tetra": np.array(tetra_list, dtype=int)}
                        cell_type = "tetra"
                        result["n_cells"] = len(tetra_list)
                except Exception as e:
                    print(f"Warning: Failed to extract tetra from Volumes: {e}")
        
        # Fallback: try getElementNodes
        if cells is None:
            getElementNodes = getattr(femmesh, "getElementNodes", None)
            if getElementNodes:
                try:
                    # Try to get element IDs (may vary by API)
                    element_ids = getattr(femmesh, "ElementCount", None)
                    if element_ids is None:
                        # Try to find elements via introspection
                        all_attrs = [a for a in dir(femmesh) if not a.startswith("_")]
                        print(f"Debug: FemMesh attributes: {all_attrs}")
                        raise RuntimeError("Cannot find element enumeration method. Available: " + str(all_attrs))
                    
                    # This is a fallback that may not work in all builds
                    raise RuntimeError("getElementNodes API needs specific implementation for this FreeCAD build.")
                except Exception as e:
                    result["error"] = f"Cannot extract tetra cells. Tried Volumes, Elements, getElementNodes. Error: {e}. " \
                                    f"FemMesh attributes: {[a for a in dir(femmesh) if not a.startswith('_')]}"
        
        # If still no cells, try triangle surface as last resort
        if cells is None:
            faces_dict = getattr(femmesh, "Faces", None)
            if faces_dict:
                try:
                    triangle_list = []
                    for face_id, node_list in faces_dict.items():
                        if isinstance(node_list, (list, tuple)) and len(node_list) >= 3:
                            try:
                                tri_indices = [node_id_to_index[nid] for nid in node_list[:3]]
                                triangle_list.append(tri_indices)
                            except KeyError:
                                continue
                    
                    if triangle_list:
                        cells = {"triangle": np.array(triangle_list, dtype=int)}
                        cell_type = "triangle"
                        result["n_cells"] = len(triangle_list)
                        result["error"] = "Warning: Using triangle surface mesh instead of tetra volume mesh"
                except Exception as e:
                    result["error"] = f"Failed to extract even triangle cells: {e}"
        
        if cells is None:
            raise RuntimeError(f"Cannot extract cells from FemMesh. {result.get('error', 'Unknown error')}")
        
        result["cell_type"] = cell_type
        
        # Write VTU via meshio
        mesh = meshio.Mesh(points, cells, point_data={"Temperature": temp_array})
        meshio.write(out_vtu_path, mesh)
        
        # Optionally write CSV with node coordinates
        if csv_nodes:
            with open(csv_nodes, "w", encoding="utf-8") as f:
                f.write("x,y,z,Temperature\n")
                for i in range(n_points):
                    f.write(f"{points[i,0]},{points[i,1]},{points[i,2]},{temp_array[i]}\n")
        
        return result
        
    except Exception as e:
        result["error"] = str(e)
        raise


if __name__ == "__main__":
    # Test mode: can be called with doc path
    print("export_fem_to_vtu.py: Use as module, not standalone")
    sys.exit(1)

