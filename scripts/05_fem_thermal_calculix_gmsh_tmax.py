# -*- coding: utf-8 -*-
"""
05_fem_thermal_calculix_gmsh_tmax.py
FreeCAD 1.0.x / freecadcmd: Thermal FEM (CalculiX) with Gmsh volumetric mesh + Tmin/Tmax extraction.

Запуск:
"/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd" \
"/Users/sergejbarysnikov/Documents/lab/проектирование/scripts/05_fem_thermal_calculix_gmsh_tmax.py"

Требования:
- gmsh должен быть установлен и доступен как команда `gmsh` (в PATH).
- CalculiX ccx должен быть доступен FreeCAD FEM (иначе упадёт на run()).

Выход:
- models/generated/nic_shroud_fem.FCStd
- results/tables/fem_run_log.txt
"""

import os
import sys
import re
import shutil
import traceback

import FreeCAD as App
import ObjectsFem

from femmesh.gmshtools import GmshTools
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

LOG_PATH = os.path.join(OUT_TABLES, "fem_run_log.txt")

# Thermal parameters
P_total = 20.0            # W
Tamb_C = 25.0
Tamb_K = 273.15 + Tamb_C  # K

# Mesh size (meters)
H_MAX = 0.003  # 3 mm
H_MIN = 0.003

# Object name in FCStd (preferred)
PREFERRED_PART_NAME = "NIC_Shroud"


# -------------------------
# HELPERS
# -------------------------
def log_line(text: str) -> None:
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def fail(msg: str):
    raise RuntimeError(msg)


def find_part_object(doc):
    """Prefer object named NIC_Shroud; otherwise pick first object with a valid Shape."""
    obj = doc.getObject(PREFERRED_PART_NAME)
    if obj and hasattr(obj, "Shape") and obj.Shape and len(obj.Shape.Faces) > 0:
        return obj

    for o in doc.Objects:
        if hasattr(o, "Shape") and o.Shape and len(o.Shape.Faces) > 0:
            return o

    fail(f"Не найден объект с Shape (ожидается '{PREFERRED_PART_NAME}').")


def pick_heatflux_face(part):
    """
    Stable face selection:
    among faces with minimal Z center-of-mass, take the largest area.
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


def extract_tmin_tmax_from_result_objects(doc):
    """
    Try multiple ways to extract Tmin/Tmax from FEM result objects after fea.load_results().
    Returns (tmin, tmax) or (None, None) if not found.
    """
    result_objs = [o for o in doc.Objects if getattr(o, "TypeId", "").startswith("Fem::FemResult")]
    if not result_objs:
        # Some builds use FeaturePython wrappers; try label-based fallback
        result_objs = [o for o in doc.Objects if "Result" in (getattr(o, "Name", "") + getattr(o, "Label", ""))]

    for ro in result_objs:
        props = set(getattr(ro, "PropertiesList", []))

        # Common property names seen across builds
        for key in ["Temperature", "Temperatures", "Temp", "NodalTemperature", "NodalTemperatures"]:
            if key in props:
                vals = getattr(ro, key)
                if isinstance(vals, (list, tuple)) and vals:
                    try:
                        tmin = float(min(vals))
                        tmax = float(max(vals))
                        return tmin, tmax
                    except Exception:
                        pass

        # Some builds store a dict-like ResultMesh or a data structure
        # Try: ro.ResultMesh or ro.Mesh
        for key in ["ResultMesh", "Mesh"]:
            if key in props:
                mesh = getattr(ro, key)
                # Attempt to get node scalar values if available
                for subkey in ["NodeValues", "ScalarValues", "Values"]:
                    if hasattr(mesh, subkey):
                        vals = getattr(mesh, subkey)
                        if isinstance(vals, (list, tuple)) and vals:
                            try:
                                tmin = float(min(vals))
                                tmax = float(max(vals))
                                return tmin, tmax
                            except Exception:
                                pass

    return None, None


def extract_tmin_tmax_from_dat(dat_path):
    """
    Fallback: parse .dat for temperatures.
    This is heuristic: we grab all floats on lines that look like temperature outputs.
    Returns (tmin, tmax) or (None, None).
    """
    if not dat_path or not os.path.exists(dat_path):
        return None, None

    floats = []
    temp_hint = re.compile(r"(TEMP|TEMPERATURE|NT)\b", re.IGNORECASE)

    with open(dat_path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if temp_hint.search(line):
                nums = re.findall(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", line)
                for n in nums:
                    try:
                        floats.append(float(n))
                    except Exception:
                        pass

    if not floats:
        return None, None

    return min(floats), max(floats)


# -------------------------
# MAIN
# -------------------------
with open(LOG_PATH, "w", encoding="utf-8") as f:
    f.write("FEM thermal batch run log\n")

try:
    # Prereq: gmsh exists
    gmsh_path = shutil.which("gmsh")
    if not gmsh_path:
        fail("Не найден gmsh в PATH. Установите gmsh и убедитесь, что команда `gmsh` доступна в терминале.")

    log_line(f"gmsh: {gmsh_path}")

    doc = App.openDocument(MODEL_PATH)
    part = find_part_object(doc)

    log_line(f"MODEL: {MODEL_PATH}")
    log_line(f"PART: {part.Name}")
    log_line(f"P_total_W: {P_total}")
    log_line(f"Tamb_C: {Tamb_C}")
    log_line(f"Tamb_K: {Tamb_K}")
    log_line(f"Mesh size H_MIN/H_MAX: {H_MIN}/{H_MAX} m")

    # --- Analysis ---
    analysis = ObjectsFem.makeAnalysis(doc, "Analysis")

    # --- MaterialSolid (FEM-recognized) ---
    mat = ObjectsFem.makeMaterialSolid(doc, "MaterialSolid")
    mat.Material = {
        "Name": "Aluminium (generic)",

        # Thermal
        "Density": "2700 kg/m^3",
        "ThermalConductivity": "205 W/m/K",
        "SpecificHeat": "900 J/kg/K",

        # Mechanical (required by CalculiX writer in thermomech/static modes)
        "YoungsModulus": "69e9 Pa",
        "PoissonRatio": "0.33",

        # Optional but commonly used in thermomech
        "ThermalExpansionCoefficient": "23e-6 1/K",
    }
    analysis.addObject(mat)
    log_line("MaterialSolid added (Aluminium generic)")

    # --- 3D volumetric mesh via Gmsh ---
    # Use Fem::FemMeshGmsh object created by ObjectsFem
    mesh_gmsh = ObjectsFem.makeMeshGmsh(doc, "FEMMeshGmsh")

    # Bind to part (property name varies)
    props = set(mesh_gmsh.PropertiesList)
    if "Shape" in props:
        mesh_gmsh.Shape = part
    elif "Part" in props:
        mesh_gmsh.Part = part
    else:
        fail("Gmsh mesh object has neither Shape nor Part property: " + str(mesh_gmsh.PropertiesList))

    analysis.addObject(mesh_gmsh)
    doc.recompute()

    gm = GmshTools(mesh_gmsh)
    gm.characteristic_length_min = H_MIN
    gm.characteristic_length_max = H_MAX
    gm.dimension = "3"  # critical: volumetric tetra mesh
    gm.create_mesh()

    doc.recompute()
    log_line("Gmsh 3D mesh created.")

    # --- Solver CalculiX ---
    solver = ObjectsFem.makeSolverCalculiXCcxTools(doc)
    analysis.addObject(solver)

    # --- Set solver AnalysisType (enumeration-safe) ---
    if "AnalysisType" in solver.PropertiesList:
        # Получаем допустимые значения перечисления
        try:
            enum_vals = list(solver.getEnumerationsOfProperty("AnalysisType"))
        except Exception:
            enum_vals = []

        log_line(f"Solver AnalysisType enum: {enum_vals}")

        # Выбираем наиболее подходящее значение для тепловой задачи:
        # 1) Если есть явное тепловое/therm, берём его
        # 2) Иначе НЕ трогаем AnalysisType (оставляем дефолт) и продолжаем
        chosen = None
        for cand in enum_vals:
            c = str(cand).lower()
            if ("heat" in c) or ("therm" in c):
                chosen = cand
                break

        if chosen is not None:
            solver.AnalysisType = chosen
            log_line(f"Solver AnalysisType set to: {chosen}")
        else:
            log_line("Solver AnalysisType not changed (no thermal-like enum value found).")


    # --- Temperature BC on ALL faces ---
    all_faces = ["Face{}".format(i + 1) for i in range(len(part.Shape.Faces))]
    tbc = doc.addObject("Fem::ConstraintTemperature", "TemperatureBC")
    tbc.References = [(part, all_faces)]
    tbc.Temperature = Tamb_K
    analysis.addObject(tbc)
    log_line(f"TemperatureBC: {len(all_faces)} faces at {Tamb_K} K")

    # --- Heat flux (total power -> flux q = P/A on selected face) ---
    idx, face = pick_heatflux_face(part)
    heat_face_name = "Face{}".format(idx + 1)
    A_face = face.Area
    q = P_total / A_face  # W/m^2

    hf = doc.addObject("Fem::ConstraintHeatflux", "HeatFlux")
    hf.References = [(part, [heat_face_name])]

    # In your build, the heat-flux magnitude is DFlux (seen in PropertiesList previously)
    hf_props = set(hf.PropertiesList)
    if "DFlux" in hf_props:
        hf.DFlux = q
        used_prop = "DFlux"
    elif "HeatFlux" in hf_props:
        hf.HeatFlux = q
        used_prop = "HeatFlux"
    elif "Flux" in hf_props:
        hf.Flux = q
        used_prop = "Flux"
    elif "Value" in hf_props:
        hf.Value = q
        used_prop = "Value"
    else:
        fail("Heatflux constraint has no supported value property. PropertiesList=" + str(hf.PropertiesList))

    analysis.addObject(hf)

    log_line(f"HeatFlux face: {heat_face_name}")
    log_line(f"HeatFlux face area: {A_face} m^2")
    log_line(f"HeatFlux q: {q} W/m^2")
    log_line(f"HeatFlux property used: {used_prop}")

    doc.recompute()

    # --- Initial temperature (required for thermomech) ---
    initT = None
    try:
        initT = ObjectsFem.makeConstraintInitialTemperature(doc, "InitialTemperature")
    except Exception:
        initT = doc.addObject("Fem::ConstraintInitialTemperature", "InitialTemperature")

    p = set(initT.PropertiesList)

    # В вашей сборке свойство называется 'initialTemperature' (см. PropertiesList в логе)
    if "initialTemperature" in p:
        initT.initialTemperature = Tamb_K
    elif "Temperature" in p:
        initT.Temperature = Tamb_K
    elif "InitialTemperature" in p:
        initT.InitialTemperature = Tamb_K
    elif "T0" in p:
        initT.T0 = Tamb_K
    else:
        raise RuntimeError("InitialTemperature object has no known temperature property: " + str(initT.PropertiesList))

    # На всякий случай: если References поддерживаются и пустые — привяжем ко всем граням
    if "References" in p:
        try:
            if not getattr(initT, "References", None):
                initT.References = [(part, all_faces)]
        except Exception:
            pass

    analysis.addObject(initT)
    log_line(f"InitialTemperature set: {Tamb_K} K")
    doc.recompute()

    # --- Fixed support (may be required for thermomech) ---
    fix = doc.addObject("Fem::ConstraintFixed", "FixedSupport")
    fix.References = [(part, ["Face1"])]
    analysis.addObject(fix)
    log_line("FixedSupport: Face1")
    doc.recompute()

    # --- Run CalculiX via ccxtools (batch-safe) ---
    fea = ccxtools.CcxTools(solver)
    fea.update_objects()
    fea.setup_working_dir()
    fea.write_inp_file()

    # Keep references to expected result files
    # (ccxtools changes dirs; these attributes exist in many builds, but not all)
    workdir = getattr(fea, "working_dir", None) or getattr(fea, "directory", None)
    log_line(f"WORKDIR: {workdir if workdir else '(unknown)'}")

    fea.run()
    fea.load_results()
    doc.recompute()

    # --- Extract Tmin/Tmax ---
    tmin, tmax = extract_tmin_tmax_from_result_objects(doc)
    if tmin is None or tmax is None:
        # Fallback: try parse .dat if we can locate it
        dat_path = None
        if workdir and os.path.isdir(workdir):
            # common names: .inp.dat or something.dat
            for fn in os.listdir(workdir):
                if fn.endswith(".dat"):
                    dat_path = os.path.join(workdir, fn)
                    break
        tmin2, tmax2 = extract_tmin_tmax_from_dat(dat_path) if dat_path else (None, None)
        if tmin2 is not None and tmax2 is not None:
            tmin, tmax = tmin2, tmax2

    if tmin is not None and tmax is not None:
        log_line(f"TMIN: {tmin}")
        log_line(f"TMAX: {tmax}")
        print(f"TMIN={tmin}  TMAX={tmax}")
    else:
        log_line("TMIN/TMAX: not extracted automatically (open FCStd in GUI and read from Results).")
        print("TMIN/TMAX not extracted automatically. See log for WORKDIR; open FCStd in GUI to read min/max.")

    # --- Save output document ---
    out_fcstd = os.path.join(OUT_MODELS, "nic_shroud_fem.FCStd")
    doc.saveAs(out_fcstd)
    log_line(f"SAVED: {out_fcstd}")
    log_line("STATUS: SUCCESS")

    print("OK: FEM thermal run finished.")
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
