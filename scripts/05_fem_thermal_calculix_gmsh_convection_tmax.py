# -*- coding: utf-8 -*-
"""
05_fem_thermal_calculix_gmsh_convection_tmax.py
FreeCAD 1.0.2 / freecadcmd: Thermomech (solver enum) with:
- Initial temperature (required)
- Heat input as DFlux on a selected face (total power P_total)
- Convection on external faces via FilmCoef + AmbientTemp
- TemperatureBC only on a "contact face" (Face1) to anchor temperature
- FixedSupport on Face1 for thermomech prerequisites
- Gmsh 3D volumetric mesh
- Tmin/Tmax extraction after results load

Run:
"/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd" \
"/Users/sergejbarysnikov/Documents/lab/проектирование/scripts/05_fem_thermal_calculix_gmsh_convection_tmax.py"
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

PREFERRED_PART_NAME = "NIC_Shroud"

# Thermal parameters
P_total = 20.0            # W (total dissipation)
Tamb_C = 25.0
Tamb_K = 273.15 + Tamb_C  # K

# Convection coefficient (set per methodics / environment)
# Typical natural convection: 5..10 W/(m^2*K)
h_film = 10.0  # W/m^2/K

# Contact face (temperature anchor + fixed support)
CONTACT_FACE = "Face1"

# Mesh size (meters)
H_MAX = 0.003
H_MIN = 0.003


# -------------------------
# HELPERS
# -------------------------
def log_line(text: str) -> None:
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def fail(msg: str):
    raise RuntimeError(msg)


def find_part_object(doc):
    obj = doc.getObject(PREFERRED_PART_NAME)
    if obj and hasattr(obj, "Shape") and obj.Shape and len(obj.Shape.Faces) > 0:
        return obj
    for o in doc.Objects:
        if hasattr(o, "Shape") and o.Shape and len(o.Shape.Faces) > 0:
            return o
    fail(f"Не найден объект с Shape (ожидается '{PREFERRED_PART_NAME}').")


def pick_heatflux_face(part):
    # choose among faces with minimal Z center-of-mass, then largest area
    faces = part.Shape.Faces
    zs = [f.CenterOfMass.z for f in faces]
    min_z = min(zs)
    candidates = []
    for i, f in enumerate(faces):
        if abs(f.CenterOfMass.z - min_z) < 1e-9:
            candidates.append((i, f))
    idx, face = max(candidates, key=lambda t: t[1].Area)
    return idx, face


def choose_solver_analysis_type(solver):
    # Your enum: static, frequency, thermomech, check, buckling (seen earlier)
    if "AnalysisType" not in solver.PropertiesList:
        return None, []

    try:
        enum_vals = list(solver.getEnumerationsOfProperty("AnalysisType"))
    except Exception:
        enum_vals = []

    chosen = None
    for cand in enum_vals:
        c = str(cand).lower()
        if "therm" in c:
            chosen = cand
            break

    if chosen is not None:
        solver.AnalysisType = chosen

    return chosen, enum_vals


def set_initial_temperature(doc, analysis, part, all_faces, Tamb_K):
    # build-specific property name: 'initialTemperature'
    initT = None
    try:
        initT = ObjectsFem.makeConstraintInitialTemperature(doc, "InitialTemperature")
    except Exception:
        initT = doc.addObject("Fem::ConstraintInitialTemperature", "InitialTemperature")

    props = set(initT.PropertiesList)
    if "initialTemperature" in props:
        initT.initialTemperature = Tamb_K
    elif "Temperature" in props:
        initT.Temperature = Tamb_K
    elif "InitialTemperature" in props:
        initT.InitialTemperature = Tamb_K
    elif "T0" in props:
        initT.T0 = Tamb_K
    else:
        fail("InitialTemperature object has no known temperature property: " + str(initT.PropertiesList))

    # If it supports References, bind to all faces (safe fallback)
    if "References" in props:
        try:
            if not getattr(initT, "References", None):
                initT.References = [(part, all_faces)]
        except Exception:
            pass

    analysis.addObject(initT)
    log_line(f"InitialTemperature: {Tamb_K} K")
    return initT


def set_heat_input_dflux(doc, analysis, part, P_total):
    # Use Fem::ConstraintHeatflux with DFlux for heat input (your build)
    idx, face = pick_heatflux_face(part)
    heat_face_name = "Face{}".format(idx + 1)
    A_face = face.Area
    q = P_total / A_face  # W/m^2

    hf = doc.addObject("Fem::ConstraintHeatflux", "HeatInput")
    hf.References = [(part, [heat_face_name])]

    props = set(hf.PropertiesList)

    # ВАЖНО: принудительно пометить ограничение как DFlux,
    # иначе writer может не записать *DFLUX в inp.
    if "ConstraintType" in props:
        try:
            enum_vals = list(hf.getEnumerationsOfProperty("ConstraintType"))
            # обычно enum: ['DFlux', 'Convection', 'Radiation']
            if "DFlux" in enum_vals:
                hf.ConstraintType = "DFlux"
            else:
                # fallback: по подстроке
                for cand in enum_vals:
                    if str(cand).lower().find("dflux") >= 0:
                        hf.ConstraintType = cand
                        break
        except Exception:
            pass
    if "DFlux" in props:
        hf.DFlux = q
        used = "DFlux"
    elif "HeatFlux" in props:
        hf.HeatFlux = q
        used = "HeatFlux"
    elif "Flux" in props:
        hf.Flux = q
        used = "Flux"
    elif "Value" in props:
        hf.Value = q
        used = "Value"
    else:
        fail("Heat input constraint has no supported value property: " + str(hf.PropertiesList))

    # Ensure it is treated as “flux”, not convection: keep FilmCoef unset/0 if present
    if "FilmCoef" in props:
        try:
            hf.FilmCoef = 0.0
        except Exception:
            pass

    analysis.addObject(hf)

    if "ConstraintType" in props:
        log_line(f"HeatInput.ConstraintType = {getattr(hf, 'ConstraintType', '(n/a)')}")

    log_line(f"HeatInput: face={heat_face_name}, area={A_face} m^2, q={q} W/m^2, prop={used}, P_total={P_total} W")
    return hf, heat_face_name, A_face, q, used


def set_convection(doc, analysis, part, conv_faces, h_film, Tamb_K):
    # Convection via same Fem::ConstraintHeatflux object in your build:
    # PropertiesList earlier included AmbientTemp, FilmCoef.
    conv = doc.addObject("Fem::ConstraintHeatflux", "Convection")
    conv.References = [(part, conv_faces)]

    props = set(conv.PropertiesList)

    # Set ambient and film coefficient (critical)
    if "AmbientTemp" in props:
        conv.AmbientTemp = Tamb_K
    else:
        fail("Convection constraint has no AmbientTemp property: " + str(conv.PropertiesList))

    if "FilmCoef" in props:
        conv.FilmCoef = float(h_film)
    else:
        fail("Convection constraint has no FilmCoef property: " + str(conv.PropertiesList))

    # Make sure no direct flux is applied by this constraint
    if "DFlux" in props:
        conv.DFlux = 0.0

    # Some builds have ConstraintType enumeration; if present try set to convection-like value
    if "ConstraintType" in props:
        try:
            enum_vals = list(conv.getEnumerationsOfProperty("ConstraintType"))
            chosen = None
            for cand in enum_vals:
                c = str(cand).lower()
                if "conv" in c or "film" in c:
                    chosen = cand
                    break
            if chosen is not None:
                conv.ConstraintType = chosen
                log_line(f"Convection.ConstraintType set: {chosen} (enum={enum_vals})")
            else:
                log_line(f"Convection.ConstraintType not changed (enum={enum_vals})")
        except Exception:
            pass

    analysis.addObject(conv)
    log_line(f"Convection: faces={len(conv_faces)}, h={h_film} W/m^2/K, Tamb={Tamb_K} K")
    return conv


def extract_tmin_tmax_from_result_objects(doc):
    result_objs = [o for o in doc.Objects if getattr(o, "TypeId", "").startswith("Fem::FemResult")]
    if not result_objs:
        result_objs = [o for o in doc.Objects if "Result" in (getattr(o, "Name", "") + getattr(o, "Label", ""))]

    for ro in result_objs:
        props = set(getattr(ro, "PropertiesList", []))
        for key in ["Temperature", "Temperatures", "Temp", "NodalTemperature", "NodalTemperatures"]:
            if key in props:
                vals = getattr(ro, key)
                if isinstance(vals, (list, tuple)) and vals:
                    try:
                        return float(min(vals)), float(max(vals))
                    except Exception:
                        pass
    return None, None


def extract_tmin_tmax_from_dat(dat_path):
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
    gmsh_path = shutil.which("gmsh")
    if not gmsh_path:
        fail("Не найден gmsh в PATH. Установите gmsh и убедитесь, что команда `gmsh` доступна.")
    log_line(f"gmsh: {gmsh_path}")

    doc = App.openDocument(MODEL_PATH)
    part = find_part_object(doc)

    all_faces = ["Face{}".format(i + 1) for i in range(len(part.Shape.Faces))]
    conv_faces = [f for f in all_faces if f != CONTACT_FACE]

    log_line(f"MODEL: {MODEL_PATH}")
    log_line(f"PART: {part.Name}")
    log_line(f"P_total_W: {P_total}")
    log_line(f"Tamb_K: {Tamb_K}")
    log_line(f"h_film: {h_film} W/m^2/K")
    log_line(f"CONTACT_FACE: {CONTACT_FACE}")
    log_line(f"Mesh size H_MIN/H_MAX: {H_MIN}/{H_MAX} m")

    analysis = ObjectsFem.makeAnalysis(doc, "Analysis")

    # --- MaterialSolid (with mechanical props required by thermomech writer) ---
    mat = ObjectsFem.makeMaterialSolid(doc, "MaterialSolid")
    mat.Material = {
        "Name": "Aluminium (generic)",

        # Thermal
        "Density": "2700 kg/m^3",
        "ThermalConductivity": "205 W/m/K",
        "SpecificHeat": "900 J/kg/K",

        # Mechanical (writer requires in thermomech)
        "YoungsModulus": "69e9 Pa",
        "PoissonRatio": "0.33",

        # Optional for thermomech
        "ThermalExpansionCoefficient": "23e-6 1/K",
    }
    analysis.addObject(mat)
    log_line("MaterialSolid: Aluminium (generic) with mechanical props")

    # --- 3D volumetric mesh via Gmsh ---
    mesh_gmsh = ObjectsFem.makeMeshGmsh(doc, "FEMMeshGmsh")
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
    gm.dimension = "3"  # IMPORTANT for your build: string, not int
    gm.create_mesh()

    doc.recompute()
    log_line("Gmsh 3D mesh created and attached.")

    # --- Solver ---
    solver = ObjectsFem.makeSolverCalculiXCcxTools(doc)
    analysis.addObject(solver)

    chosen, enum_vals = choose_solver_analysis_type(solver)
    log_line(f"Solver AnalysisType enum: {enum_vals}")
    if chosen is not None:
        log_line(f"Solver AnalysisType set: {chosen}")

    # --- Mechanical BC (required for thermomech): FixedSupport on contact face ---
    fix = doc.addObject("Fem::ConstraintFixed", "FixedSupport")
    fix.References = [(part, [CONTACT_FACE])]
    analysis.addObject(fix)
    log_line(f"FixedSupport: {CONTACT_FACE}")

    # --- Thermal BC: Temperature only on contact face (anchor) ---
    tbc = doc.addObject("Fem::ConstraintTemperature", "TemperatureBC")
    tbc.References = [(part, [CONTACT_FACE])]
    tbc.Temperature = Tamb_K
    analysis.addObject(tbc)
    log_line(f"TemperatureBC: {CONTACT_FACE} at {Tamb_K} K")

    # --- Initial temperature (required by thermomech prerequisites) ---
    set_initial_temperature(doc, analysis, part, all_faces, Tamb_K)

    # --- Heat input (power) on selected face as DFlux ---
    set_heat_input_dflux(doc, analysis, part, P_total)

    # --- Convection on external faces (all except contact face) ---
    set_convection(doc, analysis, part, conv_faces, h_film, Tamb_K)

    doc.recompute()

    # --- Run CalculiX via ccxtools ---
    fea = ccxtools.CcxTools(solver)
    fea.update_objects()
    fea.setup_working_dir()
    fea.write_inp_file()

    workdir = getattr(fea, "working_dir", None) or getattr(fea, "directory", None)
    log_line(f"WORKDIR(after write_inp_file): {workdir if workdir else '(unknown)'}")

    fea.run()

    workdir = getattr(fea, "working_dir", None) or getattr(fea, "directory", None)
    log_line(f"WORKDIR(after run): {workdir if workdir else '(unknown)'}")
    fea.load_results()
    doc.recompute()

    # --- Extract Tmin/Tmax ---
    tmin, tmax = extract_tmin_tmax_from_result_objects(doc)
    if tmin is None or tmax is None:
        dat_path = None
        if workdir and os.path.isdir(workdir):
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

    # --- Save output ---
    out_fcstd = os.path.join(OUT_MODELS, "nic_shroud_fem_conv.FCStd")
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
