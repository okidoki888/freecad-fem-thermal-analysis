# -*- coding: utf-8 -*-
"""
05_fem_thermal_calculix_batch.py
FreeCAD 1.0.x / freecadcmd: FEM thermal analysis (CalculiX) WITHOUT GUI and WITHOUT ObjectsFem factories.

Постановка (steady-state, simplified for robust batch run):
- Temperature boundary on ALL faces: T = 298.15 K (25 °C)
- Heat flux applied to one "reference face" (selected automatically) with total power P_total.

Запуск:
/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd \
/Users/sergejbarysnikov/Documents/lab/проектирование/scripts/05_fem_thermal_calculix_batch.py

Выход:
- models/generated/nic_shroud_fem.FCStd
- results/tables/fem_run_log.txt
"""

import os
import sys
import traceback

import FreeCAD as App
import MeshPart
import Mesh
import Fem
import ObjectsFem  # только для makeAnalysis/makeSolver (они у вас работают)

# -------------------------
# CONFIG
# -------------------------
PROJECT_ROOT = "/Users/sergejbarysnikov/Documents/lab/проектирование"
MODEL_PATH = os.path.join(PROJECT_ROOT, "models", "generated", "nic_shroud.FCStd")

OUT_MODELS = os.path.join(PROJECT_ROOT, "models", "generated")
OUT_TABLES = os.path.join(PROJECT_ROOT, "results", "tables")
os.makedirs(OUT_MODELS, exist_ok=True)
os.makedirs(OUT_TABLES, exist_ok=True)

# Thermal parameters
P_total = 20.0         # W (total heat dissipation applied as heat flux)
Tamb_C = 25.0
Tamb_K = 273.15 + Tamb_C

# Mesh parameters (meters)
LINEAR_DEFLECTION = 0.003   # ~ 3 mm
ANGULAR_DEFLECTION = 0.5

# -------------------------
# HELPERS
# -------------------------
def find_part_object(doc):
    """Find the solid object to analyze. Prefer exact name NIC_Shroud."""
    obj = doc.getObject("NIC_Shroud")
    if obj:
        return obj
    # fallback: first Part::Feature or PartDesign::Body with Shape
    for o in doc.Objects:
        if hasattr(o, "Shape") and o.Shape and len(o.Shape.Faces) > 0:
            return o
    raise RuntimeError("Не найден объект с Shape. Проверьте модель и имя объекта (ожидается 'NIC_Shroud').")

def build_femmesh_from_mesh(mesh):
    """Convert Mesh.MeshObject -> Fem.FemMesh (surface triangles)."""
    fem_mesh = Fem.FemMesh()

    # nodes
    pts = mesh.Points
    for i, p in enumerate(pts):
        fem_mesh.addNode(p.x, p.y, p.z, i + 1)

    # faces/triangles
    # Mesh.Facets are triangles
    for fac in mesh.Facets:
        idx = getattr(fac, "PointIndices", None)
        if idx is None:
            # ultra-safe fallback: derive indices by matching points
            tri_pts = fac.Points
            idx = tuple(pts.index(tp) for tp in tri_pts)
        n1, n2, n3 = idx[0] + 1, idx[1] + 1, idx[2] + 1
        fem_mesh.addFace(n1, n2, n3)

    return fem_mesh

def pick_heatflux_face(part):
    """
    Select a stable face for heat flux:
    choose among faces with minimal Z center-of-mass, then take the largest area there.
    """
    faces = part.Shape.Faces
    zs = [f.CenterOfMass.z for f in faces]
    min_z = min(zs)
    # faces close to the minimal Z
    candidates = [(i, faces[i]) for i in range(len(faces)) if abs(zs[i] - min_z) < 1e-9]
    # choose max area among candidates
    idx, face = max(candidates, key=lambda t: t[1].Area)
    return idx, face

def log_to_file(path, text):
    with open(path, "a", encoding="utf-8") as f:
        f.write(text + "\n")

# -------------------------
# MAIN
# -------------------------
log_path = os.path.join(OUT_TABLES, "fem_run_log.txt")
# reset log
with open(log_path, "w", encoding="utf-8") as f:
    f.write("FEM thermal batch run log\n")

try:
    doc = App.openDocument(MODEL_PATH)
    part = find_part_object(doc)

    log_to_file(log_path, f"MODEL: {MODEL_PATH}")
    log_to_file(log_path, f"PART: {part.Name}")
    log_to_file(log_path, f"P_total_W: {P_total}")
    log_to_file(log_path, f"Tamb_C: {Tamb_C}")
    log_to_file(log_path, f"Tamb_K: {Tamb_K}")
    log_to_file(log_path, f"Mesh LinearDeflection: {LINEAR_DEFLECTION} m")

    # --- Analysis ---
    analysis = ObjectsFem.makeAnalysis(doc, "Analysis")

    # --- Material (Aluminium generic) ---
    mat = doc.addObject("Fem::MaterialSolid", "Material")
    mat.Material = {
        "Name": "Aluminium (generic)",
        "Density": "2700 kg/m^3",
        "ThermalConductivity": "205 W/m/K",
        "SpecificHeat": "900 J/kg/K",
    }
    analysis.addObject(mat)

    # --- Mesh: shape -> Mesh -> FemMesh ---
    mesh_obj = doc.addObject("Fem::FemMeshObject", "FEMMesh")
    analysis.addObject(mesh_obj)

    surface_mesh = MeshPart.meshFromShape(
        Shape=part.Shape,
        LinearDeflection=LINEAR_DEFLECTION,
        AngularDeflection=ANGULAR_DEFLECTION,
        Relative=False
    )

    fem_mesh = build_femmesh_from_mesh(surface_mesh)
    mesh_obj.FemMesh = fem_mesh

    log_to_file(log_path, f"Mesh nodes: {len(surface_mesh.Points)}")
    log_to_file(log_path, f"Mesh facets: {len(surface_mesh.Facets)}")

    # --- Solver CalculiX ---
    solver = ObjectsFem.makeSolverCalculiXCcxTools(doc)
    analysis.addObject(solver)

    # --- Boundary condition: Temperature on ALL faces (robust replacement for convection) ---
    all_faces = ["Face{}".format(i + 1) for i in range(len(part.Shape.Faces))]
    tbc = doc.addObject("Fem::ConstraintTemperature", "TemperatureBC")
    tbc.References = [(part, all_faces)]
    tbc.Temperature = Tamb_K
    analysis.addObject(tbc)

    log_to_file(log_path, f"TemperatureBC faces: {len(all_faces)} at {Tamb_K} K")

    # --- Heat flux: select reference face and apply q = P / A_face ---
    idx, face = pick_heatflux_face(part)
    heat_face_name = "Face{}".format(idx + 1)
    A_face = face.Area
    q = P_total / A_face  # W/m^2

    hf = doc.addObject("Fem::ConstraintHeatflux", "HeatFlux")
    hf.References = [(part, [heat_face_name])]
    hf.HeatFlux = q
    analysis.addObject(hf)

    log_to_file(log_path, f"HeatFlux face: {heat_face_name}")
    log_to_file(log_path, f"HeatFlux face area: {A_face} m^2")
    log_to_file(log_path, f"HeatFlux q: {q} W/m^2")

    doc.recompute()

    # --- Run solver ---
    # If ccx is not configured/available, this will raise. We keep the error message for troubleshooting.
    solver.run()
    doc.recompute()

    # --- Save output ---
    out_fcstd = os.path.join(OUT_MODELS, "nic_shroud_fem.FCStd")
    doc.saveAs(out_fcstd)

    log_to_file(log_path, f"SAVED: {out_fcstd}")
    log_to_file(log_path, "STATUS: SUCCESS")

    print("OK: FEM thermal batch run finished.")
    print("Saved:", out_fcstd)
    print("Log:", log_path)

except Exception as e:
    log_to_file(log_path, "STATUS: FAILED")
    log_to_file(log_path, f"ERROR: {repr(e)}")
    log_to_file(log_path, "TRACEBACK:")
    log_to_file(log_path, traceback.format_exc())

    print("FAILED:", repr(e))
    print("See log:", log_path)
    # Make sure the process returns non-zero
    sys.exit(1)
