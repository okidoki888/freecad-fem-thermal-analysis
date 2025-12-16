# -*- coding: utf-8 -*-
"""
05_fem_thermal_calculix_batch.py
FreeCAD 1.0.x / freecadcmd: FEM thermal analysis (CalculiX) in batch mode.

Особенности под вашу реальность:
- Без GUI-модулей (под freecadcmd).
- Без ObjectsFem.makeConstraint* (в вашей сборке их нет).
- Материал через App::MaterialObjectPython (так как Fem::MaterialSolid отсутствует).
- ГУ конвекции не используем (часто недоступно/нестабильно через API) -> вместо этого:
  TemperatureBC на всех гранях T = 298.15 K (25 °C) как устойчивое упрощение.
- Тепловая нагрузка задаётся как Heat flux на выбранной грани.
  Имя свойства теплового потока в разных сборках различается, поэтому выбираем автоматически.

Запуск:
"/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd" \
"/Users/sergejbarysnikov/Documents/lab/проектирование/scripts/05_fem_thermal_calculix_batch.py"

Выход:
- models/generated/nic_shroud_fem.FCStd
- results/tables/fem_run_log.txt
"""

import os
import sys
import traceback

import FreeCAD as App
import MeshPart
import Fem
import ObjectsFem
from femtools import ccxtools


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
P_total = 20.0            # W (total heat dissipation applied as heat flux)
Tamb_C = 25.0
Tamb_K = 273.15 + Tamb_C  # K

# Mesh parameters (meters)
LINEAR_DEFLECTION = 0.003   # ~3 mm
ANGULAR_DEFLECTION = 0.5

LOG_PATH = os.path.join(OUT_TABLES, "fem_run_log.txt")


# -------------------------
# HELPERS
# -------------------------
def log_line(text: str) -> None:
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def find_part_object(doc):
    """Prefer object named NIC_Shroud; otherwise pick first object with Shape."""
    obj = doc.getObject("NIC_Shroud")
    if obj and hasattr(obj, "Shape") and obj.Shape and len(obj.Shape.Faces) > 0:
        return obj

    for o in doc.Objects:
        if hasattr(o, "Shape") and o.Shape and len(o.Shape.Faces) > 0:
            return o

    raise RuntimeError("Не найден объект с Shape (ожидается 'NIC_Shroud').")


def build_femmesh_from_mesh(mesh) -> Fem.FemMesh:
    """
    Convert Mesh-like object (from MeshPart.meshFromShape) into Fem.FemMesh:
    - Nodes from mesh.Points
    - Triangles from mesh.Facets
    """
    fem_mesh = Fem.FemMesh()

    pts = mesh.Points
    # Nodes
    for i, p in enumerate(pts):
        fem_mesh.addNode(p.x, p.y, p.z, i + 1)

    # Faces (triangles)
    for fac in mesh.Facets:
        idx = getattr(fac, "PointIndices", None)
        if idx is None:
            # Fallback: derive indices by matching points (slower but robust)
            tri_pts = fac.Points
            idx = tuple(pts.index(tp) for tp in tri_pts)

        n1, n2, n3 = idx[0] + 1, idx[1] + 1, idx[2] + 1
        fem_mesh.addFace(n1, n2, n3)

    return fem_mesh


def pick_heatflux_face(part):
    """
    Stable face selection for heat input:
    choose among faces with minimal Z center-of-mass, then take the largest area.
    """
    faces = part.Shape.Faces
    zs = [f.CenterOfMass.z for f in faces]
    min_z = min(zs)

    candidates = []
    for i, f in enumerate(faces):
        if abs(f.CenterOfMass.z - min_z) < 1e-9:
            candidates.append((i, f))

    idx, face = max(candidates, key=lambda t: t[1].Area)
    return idx, face


def set_heatflux_value(hf_obj, q_value) -> str:
    props = set(hf_obj.PropertiesList)

    # В вашей сборке значение теплового потока задаётся через DFlux
    if "DFlux" in props:
        hf_obj.DFlux = q_value
        return "DFlux"

    if "HeatFlux" in props:
        hf_obj.HeatFlux = q_value
        return "HeatFlux"
    if "Flux" in props:
        hf_obj.Flux = q_value
        return "Flux"
    if "Value" in props:
        hf_obj.Value = q_value
        return "Value"

    raise RuntimeError("Не найдено свойство для задания теплового потока. PropertiesList=" + str(hf_obj.PropertiesList))



# -------------------------
# MAIN
# -------------------------
# reset log
with open(LOG_PATH, "w", encoding="utf-8") as f:
    f.write("FEM thermal batch run log\n")

try:
    # --- Open model ---
    doc = App.openDocument(MODEL_PATH)
    part = find_part_object(doc)

    log_line(f"MODEL: {MODEL_PATH}")
    log_line(f"PART: {part.Name}")
    log_line(f"P_total_W: {P_total}")
    log_line(f"Tamb_C: {Tamb_C}")
    log_line(f"Tamb_K: {Tamb_K}")
    log_line(f"Mesh LinearDeflection: {LINEAR_DEFLECTION} m")
    log_line(f"Mesh AngularDeflection: {ANGULAR_DEFLECTION}")

    # --- Create analysis ---
    analysis = ObjectsFem.makeAnalysis(doc, "Analysis")

    # --- Material (portable) ---
    mat = doc.addObject("App::MaterialObjectPython", "Material")
    mat.Material = {
        "Name": "Aluminium (generic)",
        "Density": "2700 kg/m^3",
        "ThermalConductivity": "205 W/m/K",
        "SpecificHeat": "900 J/kg/K",
    }
    analysis.addObject(mat)
    log_line("Material: App::MaterialObjectPython (Aluminium generic)")

    # --- Mesh: Shape -> surface mesh -> FemMesh ---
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

    log_line(f"Surface mesh nodes: {len(surface_mesh.Points)}")
    log_line(f"Surface mesh facets: {len(surface_mesh.Facets)}")

    # --- Solver (CalculiX) ---
    solver = ObjectsFem.makeSolverCalculiXCcxTools(doc)
    analysis.addObject(solver)
    log_line("Solver: CalculiX (makeSolverCalculiXCcxTools)")

    # --- Boundary condition: Temperature on ALL faces (robust replacement for convection) ---
    all_faces = ["Face{}".format(i + 1) for i in range(len(part.Shape.Faces))]

    tbc = doc.addObject("Fem::ConstraintTemperature", "TemperatureBC")
    tbc.References = [(part, all_faces)]
    tbc.Temperature = Tamb_K
    analysis.addObject(tbc)

    log_line(f"TemperatureBC: {len(all_faces)} faces at {Tamb_K} K")

    # --- Heat flux: select face and apply q = P / A_face ---
    idx, face = pick_heatflux_face(part)
    heat_face_name = "Face{}".format(idx + 1)
    A_face = face.Area
    q = P_total / A_face  # W/m^2

    hf = doc.addObject("Fem::ConstraintHeatflux", "HeatFlux")
    hf.References = [(part, [heat_face_name])]
    used_prop = set_heatflux_value(hf, q)
    analysis.addObject(hf)

    log_line(f"HeatFlux face: {heat_face_name}")
    log_line(f"HeatFlux face area: {A_face} m^2")
    log_line(f"HeatFlux q: {q} W/m^2")
    log_line(f"HeatFlux property used: {used_prop}")

    doc.recompute()

    # --- Run solver ---
    # --- Run CalculiX via ccxtools (batch-safe) ---
    fea = ccxtools.CcxTools(solver)
    fea.update_objects()   # подготовка входных данных
    fea.setup_working_dir()
    fea.write_inp_file()
    fea.run()              # запуск ccx
    fea.load_results()     # загрузка результатов обратно в документ

    doc.recompute()

    # --- Save output ---
    out_fcstd = os.path.join(OUT_MODELS, "nic_shroud_fem.FCStd")
    doc.saveAs(out_fcstd)

    log_line(f"SAVED: {out_fcstd}")
    log_line("STATUS: SUCCESS")

    print("OK: FEM thermal batch run finished.")
    print("Saved:", out_fcstd)
    print("Log:", LOG_PATH)

except Exception as e:
    log_line("STATUS: FAILED")
    log_line(f"ERROR: {repr(e)}")
    log_line("TRACEBACK:")
    log_line(traceback.format_exc())

    print("FAILED:", repr(e))
    print("See log:", LOG_PATH)
    sys.exit(1)
