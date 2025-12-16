# -*- coding: utf-8 -*-
"""
06_fem_h_sweep_batch.py
FreeCAD 1.0.2 / freecadcmd: batch sweep over convection coefficient h.
Creates a fresh FEM setup per run, saves FCStd per h, writes CSV table.

Run:
"/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd" \
"/Users/sergejbarysnikov/Documents/lab/проектирование/scripts/06_fem_h_sweep_batch.py"
"""

import os
import sys
import re
import csv
import shutil
import traceback
import subprocess

import FreeCAD as App
import ObjectsFem

from femmesh.gmshtools import GmshTools
from femtools import ccxtools

# Import VTU export function
sys.path.insert(0, os.path.dirname(__file__))
from export_fem_to_vtu import export_temperature_to_vtu


# -------------------------
# CONFIG
# -------------------------
PROJECT_ROOT = "/Users/sergejbarysnikov/Documents/lab/проектирование"
MODEL_PATH = os.path.join(PROJECT_ROOT, "models", "generated", "nic_shroud.FCStd")

OUT_MODELS = os.path.join(PROJECT_ROOT, "models", "generated")
OUT_TABLES = os.path.join(PROJECT_ROOT, "results", "tables")
OUT_VTU = os.path.join(PROJECT_ROOT, "results", "vtu")
OUT_FIG = os.path.join(PROJECT_ROOT, "results", "figures")
os.makedirs(OUT_MODELS, exist_ok=True)
os.makedirs(OUT_TABLES, exist_ok=True)
os.makedirs(OUT_VTU, exist_ok=True)
os.makedirs(OUT_FIG, exist_ok=True)

LOG_PATH = os.path.join(OUT_TABLES, "fem_run_log.txt")
CSV_PATH = os.path.join(OUT_TABLES, "h_sweep.csv")

# Python interpreter with pyvista/vtk/meshio (for rendering)
RENDER_PYTHON = os.path.join(PROJECT_ROOT, "venv", "bin", "python3")

PREFERRED_PART_NAME = "NIC_Shroud"

# Batch values of convection coefficient
H_LIST = [5.0, 10.0, 20.0]  # W/m^2/K

# Thermal parameters
P_total = 20.0            # W total dissipation
Tamb_C = 25.0
Tamb_K = 273.15 + Tamb_C  # K

# Contact face: anchor temperature + fixed support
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
    # minimal Z CoM, then largest area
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
    # Your enum typically: static, frequency, thermomech, check, buckling
    if "AnalysisType" not in solver.PropertiesList:
        return None, []
    try:
        enum_vals = list(solver.getEnumerationsOfProperty("AnalysisType"))
    except Exception:
        enum_vals = []
    chosen = None
    for cand in enum_vals:
        if "therm" in str(cand).lower():
            chosen = cand
            break
    if chosen is not None:
        solver.AnalysisType = chosen
    return chosen, enum_vals


def set_initial_temperature(doc, analysis, part, all_faces, Tamb_K):
    # In your build: property 'initialTemperature'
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
        fail("InitialTemperature has no known temperature property: " + str(initT.PropertiesList))

    if "References" in props:
        try:
            if not getattr(initT, "References", None):
                initT.References = [(part, all_faces)]
        except Exception:
            pass

    analysis.addObject(initT)
    return initT


def set_heat_input_dflux(doc, analysis, part, P_total):
    idx, face = pick_heatflux_face(part)
    heat_face_name = "Face{}".format(idx + 1)
    A_face = face.Area
    q = P_total / A_face  # W/m^2

    hf = doc.addObject("Fem::ConstraintHeatflux", "HeatInput")
    hf.References = [(part, [heat_face_name])]
    props = set(hf.PropertiesList)

    # Force ConstraintType = DFlux if available (critical)
    if "ConstraintType" in props:
        try:
            enum_vals = list(hf.getEnumerationsOfProperty("ConstraintType"))
            if "DFlux" in enum_vals:
                hf.ConstraintType = "DFlux"
            else:
                for cand in enum_vals:
                    if "dflux" in str(cand).lower():
                        hf.ConstraintType = cand
                        break
        except Exception:
            pass

    # Set flux magnitude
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
        fail("HeatInput has no supported magnitude property: " + str(hf.PropertiesList))

    # Ensure not treated as convection
    if "FilmCoef" in props:
        try:
            hf.FilmCoef = 0.0
        except Exception:
            pass

    analysis.addObject(hf)
    return hf, heat_face_name, A_face, q, used


def set_convection(doc, analysis, part, conv_faces, h_film, Tamb_K):
    conv = doc.addObject("Fem::ConstraintHeatflux", "Convection")
    conv.References = [(part, conv_faces)]
    props = set(conv.PropertiesList)

    if "AmbientTemp" not in props or "FilmCoef" not in props:
        fail("Convection object misses AmbientTemp/FilmCoef: " + str(conv.PropertiesList))

    conv.AmbientTemp = Tamb_K
    conv.FilmCoef = float(h_film)

    # Make sure no direct DFlux is applied by this constraint
    if "DFlux" in props:
        conv.DFlux = 0.0

    # Try to set ConstraintType to Convection if supported
    if "ConstraintType" in props:
        try:
            enum_vals = list(conv.getEnumerationsOfProperty("ConstraintType"))
            if "Convection" in enum_vals:
                conv.ConstraintType = "Convection"
            else:
                for cand in enum_vals:
                    if "conv" in str(cand).lower() or "film" in str(cand).lower():
                        conv.ConstraintType = cand
                        break
        except Exception:
            pass

    analysis.addObject(conv)
    return conv


def extract_tmin_tmax_from_result_objects(doc):
    result_objs = [o for o in doc.Objects if getattr(o, "TypeId", "").startswith("Fem::FemResult")]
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


def extract_tmin_tmax_from_dat(workdir):
    if not workdir or not os.path.isdir(workdir):
        return None, None
    dat_path = None
    for fn in os.listdir(workdir):
        if fn.endswith(".dat"):
            dat_path = os.path.join(workdir, fn)
            break
    if not dat_path:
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


def one_run(h_value: float):
    """
    Returns dict with run results.
    """
    doc = App.openDocument(MODEL_PATH)
    part = find_part_object(doc)

    all_faces = ["Face{}".format(i + 1) for i in range(len(part.Shape.Faces))]
    conv_faces = list(all_faces)

    analysis = ObjectsFem.makeAnalysis(doc, "Analysis")

    # MaterialSolid (thermal + mech for thermomech writer)
    mat = ObjectsFem.makeMaterialSolid(doc, "MaterialSolid")
    mat.Material = {
        "Name": "Aluminium (generic)",
        "Density": "2700 kg/m^3",
        "ThermalConductivity": "205 W/m/K",
        "SpecificHeat": "900 J/kg/K",
        "YoungsModulus": "69e9 Pa",
        "PoissonRatio": "0.33",
        "ThermalExpansionCoefficient": "23e-6 1/K",
    }
    analysis.addObject(mat)

    # 3D mesh (Gmsh)
    mesh_gmsh = ObjectsFem.makeMeshGmsh(doc, "FEMMeshGmsh")
    props = set(mesh_gmsh.PropertiesList)
    if "Shape" in props:
        mesh_gmsh.Shape = part
    elif "Part" in props:
        mesh_gmsh.Part = part
    else:
        fail("MeshGmsh has neither Shape nor Part property: " + str(mesh_gmsh.PropertiesList))
    analysis.addObject(mesh_gmsh)
    doc.recompute()

    gm = GmshTools(mesh_gmsh)
    gm.characteristic_length_min = H_MIN
    gm.characteristic_length_max = H_MAX
    gm.dimension = "3"
    gm.create_mesh()
    doc.recompute()

    # Solver
    solver = ObjectsFem.makeSolverCalculiXCcxTools(doc)
    analysis.addObject(solver)
    chosen, enum_vals = choose_solver_analysis_type(solver)

    # Fixed support on contact face (thermomech prerequisite)
    fix = doc.addObject("Fem::ConstraintFixed", "FixedSupport")
    fix.References = [(part, [CONTACT_FACE])]
    analysis.addObject(fix)

    # TemperatureBC removed: it was fixing temperature at CONTACT_FACE and "killing" sensitivity to h.
    # Now convection on all faces (including CONTACT_FACE) provides natural heat exchange.

    # Initial temperature
    initT = set_initial_temperature(doc, analysis, part, all_faces, Tamb_K)

    # Heat input (DFlux)
    hf, heat_face_name, A_face, q, used_prop = set_heat_input_dflux(doc, analysis, part, P_total)

    # Convection on the rest of faces
    conv = set_convection(doc, analysis, part, conv_faces, h_value, Tamb_K)

    doc.recompute()

    fea = ccxtools.CcxTools(solver)
    fea.update_objects()
    fea.setup_working_dir()
    fea.write_inp_file()
    workdir = getattr(fea, "working_dir", None) or getattr(fea, "directory", None)

    fea.run()
    fea.load_results()
    doc.recompute()

    tmin, tmax = extract_tmin_tmax_from_result_objects(doc)
    if tmin is None or tmax is None:
        tmin2, tmax2 = extract_tmin_tmax_from_dat(workdir)
        if tmin2 is not None and tmax2 is not None:
            tmin, tmax = tmin2, tmax2

    # Export VTU (temperature field)
    export_meta = None
    vtu_path = None
    png_path = None
    
    if tmin is not None and tmax is not None:
        try:
            vtu_path = os.path.join(OUT_VTU, f"nic_shroud_h_{int(h_value)}.vtu")
            csv_nodes = os.path.join(OUT_VTU, f"nic_shroud_h_{int(h_value)}_nodes.csv")
            
            export_meta = export_temperature_to_vtu(doc, vtu_path, csv_nodes=csv_nodes)
            log_line(f"Exported VTU: {vtu_path} (n_points={export_meta['n_points']}, n_cells={export_meta['n_cells']}, cell_type={export_meta['cell_type']})")
            if export_meta.get("error"):
                log_line(f"VTU export warning: {export_meta['error']}")
        except Exception as e:
            log_line(f"VTU export failed: {repr(e)}")
            export_meta = {"error": str(e)}
    
    # Render PNG from VTU (headless via separate python)
    if vtu_path and os.path.exists(vtu_path) and tmin is not None and tmax is not None:
        try:
            png_path = os.path.join(OUT_FIG, f"nic_shroud_h_{int(h_value)}_temperature.png")
            render_script = os.path.join(os.path.dirname(__file__), "render_vtu_pyvista.py")
            
            subprocess.check_call([
                RENDER_PYTHON,
                render_script,
                "--input", vtu_path,
                "--output", png_path,
                "--h", str(h_value),
                "--tmin", str(tmin),
                "--tmax", str(tmax),
            ])
            log_line(f"Rendered PNG: {png_path}")
        except Exception as e:
            log_line(f"PNG render failed: {repr(e)}")
            png_path = None

    # Save per-h result
    out_fcstd = os.path.join(OUT_MODELS, f"nic_shroud_fem_h_{int(h_value)}.FCStd")
    doc.saveAs(out_fcstd)

    # Close doc to avoid accumulation
    name = doc.Name
    App.closeDocument(name)

    return {
        "h": h_value,
        "Tmin_K": tmin,
        "Tmax_K": tmax,
        "dT_K": (tmax - tmin) if (tmin is not None and tmax is not None) else None,
        "heat_face": heat_face_name,
        "heat_area_m2": A_face,
        "q_W_m2": q,
        "workdir": workdir,
        "solver_type": str(chosen) if chosen is not None else None,
        "solver_enum": enum_vals,
        "fcstd": out_fcstd,
        "flux_prop": used_prop,
        "vtu": vtu_path,
        "png": png_path,
        "export_meta": export_meta,
    }


# -------------------------
# MAIN
# -------------------------
with open(LOG_PATH, "w", encoding="utf-8") as f:
    f.write("FEM thermal batch run log (h sweep)\n")

try:
    gmsh_path = shutil.which("gmsh")
    if not gmsh_path:
        fail("Не найден gmsh в PATH. Установите gmsh и убедитесь, что команда `gmsh` доступна.")
    log_line(f"gmsh: {gmsh_path}")
    log_line(f"MODEL: {MODEL_PATH}")
    log_line(f"P_total_W: {P_total}, Tamb_K: {Tamb_K}, CONTACT_FACE: {CONTACT_FACE}")
    log_line(f"H_LIST: {H_LIST}")

    rows = []
    for h in H_LIST:
        log_line("")
        log_line(f"=== RUN h={h} W/m^2/K ===")
        res = one_run(h)
        rows.append(res)

        log_line(f"Result h={h}: Tmin={res['Tmin_K']} K, Tmax={res['Tmax_K']} K, dT={res['dT_K']} K")
        log_line(f"Saved FCStd: {res['fcstd']}")
        if res.get('vtu'):
            log_line(f"Exported VTU: {res['vtu']}")
        if res.get('png'):
            log_line(f"Rendered PNG: {res['png']}")
        log_line(f"Workdir: {res['workdir']}")
        # Print without unicode paths to avoid encoding errors
        try:
            print(f"h={h} -> Tmin={res['Tmin_K']} Tmax={res['Tmax_K']} dT={res['dT_K']}")
            if res.get('vtu'):
                print(f"  VTU: exported")
            if res.get('png'):
                print(f"  PNG: rendered")
        except UnicodeEncodeError:
            # Fallback: print only ASCII-safe info
            print(f"h={h} -> Tmin={res['Tmin_K']} Tmax={res['Tmax_K']} dT={res['dT_K']} OK")

    # Write CSV
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=",")
        w.writerow(["h_W_m2K", "Tmin_K", "Tmax_K", "dT_K", "P_total_W", "Tamb_K", "heat_face", "heat_area_m2", "q_W_m2", "fcstd"])
        for r in rows:
            w.writerow([
                r["h"],
                r["Tmin_K"],
                r["Tmax_K"],
                r["dT_K"],
                P_total,
                Tamb_K,
                r["heat_face"],
                r["heat_area_m2"],
                r["q_W_m2"],
                r["fcstd"],
            ])

    log_line("")
    log_line("STATUS: SUCCESS")
    log_line(f"CSV: {CSV_PATH}")
    print("OK: h sweep finished.")
    print("CSV:", CSV_PATH)
    print("Log:", LOG_PATH)

except Exception as e:
    log_line("STATUS: FAILED")
    log_line(f"ERROR: {repr(e)}")
    log_line("TRACEBACK:")
    log_line(traceback.format_exc())
    print("FAILED:", repr(e))
    print("See log:", LOG_PATH)
    sys.exit(1)
