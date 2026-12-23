"""
OpenFOAM v2512 8-Core MPI Non-Newtonian Pulsatile Arterial Hemodynamics Solver:
  - Genuine `blockMesh` structured 3D boundary-layer O-grid hexahedral mesh smoothly morphed to 5 clinical arterial geometries:
      1. carotid_bulb_plaque    (Carotid Sinus Bulb + Eccentric Lipid Plaque — classic atherogenic low-TAWSS/high-OSI pocket)
      2. eccentric_stenosis     (Severe Eccentric Arterial Stenosis — post-stenotic shear separation & oscillating wake)
      3. fusiform_aaa           (Abdominal Aortic Aneurysm — recirculating vortex & high-RRT mural thrombus zone)
      4. coronary_s_curve       (Tortuous S-Curved Coronary Artery + Focal Plaque — alternating Dean vortices)
      5. tandem_stent_restenosis(Dual Tandem Stenosis / In-Stent Restenosis — inter-lesion disturbed oscillatory shear)
  - Genuine OpenFOAM v2512 Non-Newtonian Blood Rheology Models:
      BirdCarreau (Cho & Kensey 1991) | Casson (Yield-Stress) | HerschelBulkley | Newtonian
  - Genuine Transient Pulsatile `pimpleFoam` over a physiologic cardiac cycle -> exact time-integrated wall biomarkers:
      TAWSS (Pa), OSI (0..0.5), RRT (Pa^-1), ECAP (Pa^-1), Peak_WSS (Pa), Apparent Viscosity mu (mPa*s)
  - Emits Binary-ZLib VTPs (`wall.vtp`, `slice_long.vtp`, `slice_cross.vtp`, `streamlines.vtp`) + axial/temporal curves.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

OPENFOAM_BASHRC_CANDIDATES = [
    os.environ.get("OPENFOAM_BASHRC", ""),
    "/usr/lib/openfoam/openfoam2512/etc/bashrc",
    "/usr/lib/openfoam/openfoam2412/etc/bashrc",
    "/opt/openfoam2512/etc/bashrc",
]

N_PROCS = min(8, os.cpu_count() or 1)
BLOOD_RHO = 1060.0  # kg/m^3
PA_TO_MMHG = 1.0 / 133.322

VALID_GEOMETRIES = (
    "carotid_bulb_plaque",
    "eccentric_stenosis",
    "fusiform_aaa",
    "coronary_s_curve",
    "tandem_stent_restenosis",
    "saccular_berry_aneurysm",
    "aortic_arch_coarctation",
    "helical_swirl_artery",
    "post_stenotic_aneurysm",
    "tortuous_aaa_ectasia",
    "renal_ostial_plaque",
    "popliteal_entrapment_bend",
    "femoral_stent_overlap",
    "vertebrobasilar_dolichoectasia",
    "graft_anastomosis_hood",
    "carotid_web_shelf",
    "fmd_string_of_beads",
    "subclavian_artery_kink",
    "iliac_kissing_stents",
    "av_fistula_swing_segment",
    "mycotic_saccular_bleb",
)

VALID_RHEOLOGIES = ("BirdCarreau", "Casson", "HerschelBulkley", "Newtonian")


@dataclass(frozen=True)
class VascularWssParams:
    geometry: str = "carotid_bulb_plaque"
    rheology: str = "BirdCarreau"
    diameter_mm: float = 6.5
    severity_pct: float = 55.0
    mean_flow_ml_min: float = 360.0
    heart_rate_bpm: float = 75.0
    pulsatility_index: float = 1.2

    def normalized(self) -> "VascularWssParams":
        g_raw = str(self.geometry).lower().strip()
        geom = g_raw if g_raw in VALID_GEOMETRIES else "carotid_bulb_plaque"
        r_map = {r.lower(): r for r in VALID_RHEOLOGIES}
        rheo = r_map.get(str(self.rheology).lower().strip(), "BirdCarreau")
        d = round(min(max(float(self.diameter_mm), 2.5), 24.0), 1)
        max_sev = 90.0 if geom in ("fusiform_aaa", "saccular_berry_aneurysm", "tortuous_aaa_ectasia", "vertebrobasilar_dolichoectasia") else 70.0
        sev = float(round(min(max(float(self.severity_pct), 0.0), max_sev)))
        q = float(round(min(max(float(self.mean_flow_ml_min), 40.0), 4500.0)))
        hr = float(round(min(max(float(self.heart_rate_bpm), 50.0), 120.0)))
        pi = round(min(max(float(self.pulsatility_index), 0.4), 2.2), 2)
        return VascularWssParams(
            geometry=geom,
            rheology=rheo,
            diameter_mm=d,
            severity_pct=sev,
            mean_flow_ml_min=q,
            heart_rate_bpm=hr,
            pulsatility_index=pi,
        )

    def case_key(self) -> str:
        p = self.normalized()
        canonical = (
            f"ofwss1|g={p.geometry}|r={p.rheology}|d={p.diameter_mm:.1f}|"
            f"s={p.severity_pct:.0f}|q={p.mean_flow_ml_min:.0f}|hr={p.heart_rate_bpm:.0f}|pi={p.pulsatility_index:.2f}"
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _find_bashrc() -> Optional[str]:
    for cand in OPENFOAM_BASHRC_CANDIDATES:
        if cand and os.path.isfile(cand):
            return cand
    return None


def _run_foam(case_dir: Path, cmd: str, timeout: int = 240) -> str:
    bashrc = _find_bashrc()
    full_cmd = f"source '{bashrc}' >/dev/null 2>&1 || true; {cmd}" if bashrc else cmd
    proc = subprocess.run(
        ["bash", "-lc", full_cmd],
        cwd=str(case_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        tail = "\n".join(proc.stdout.splitlines()[-30:])
        raise RuntimeError(f"OpenFOAM failed ({cmd}):\n{tail}")
    return proc.stdout


def _poly_to_vtp(poly) -> str:
    import vtk

    if poly is None or poly.GetNumberOfPoints() == 0:
        return ""
    w = vtk.vtkXMLPolyDataWriter()
    w.SetWriteToOutputString(True)
    w.SetInputData(poly)
    w.SetDataModeToBinary()
    w.SetCompressorTypeToZLib()
    w.SetHeaderTypeToUInt32()
    if hasattr(w, "SetIdTypeToInt32"):
        w.SetIdTypeToInt32()
    if w.Write() != 1:
        raise RuntimeError("Failed serializing binary-zlib VTP")
    return w.GetOutputString()


def _keep_only(poly, keep: Tuple[str, ...]):
    import vtk

    out = vtk.vtkPolyData()
    out.DeepCopy(poly)
    out.GetCellData().Initialize()
    out.GetFieldData().Initialize()
    pd = out.GetPointData()
    for name in [pd.GetArrayName(i) for i in range(pd.GetNumberOfArrays())]:
        if name not in keep:
            pd.RemoveArray(name)
    if keep and pd.GetArray(keep[0]) is not None:
        pd.SetActiveScalars(keep[0])
    return out


def _pulsatile_waveform(phase: np.ndarray, pi: float) -> np.ndarray:
    """
    Physiologic carotid/arterial pulsatile inflow multiplier f(phi) with mean(f) == 1.0.
    Captures sharp systolic peak (phi ~ 0.17), dicrotic notch (0.37), diastolic wave (0.48),
    and end-diastolic runoff. Scaled cleanly by pulsatility_index PI = (Qmax - Qmin) / Qmean.
    """
    s1 = 1.35 * np.exp(-((phase - 0.17) / 0.075) ** 2)
    s2 = 0.42 * np.exp(-((phase - 0.31) / 0.065) ** 2)
    notch = -0.22 * np.exp(-((phase - 0.39) / 0.040) ** 2)
    diast = 0.34 * np.exp(-((phase - 0.50) / 0.105) ** 2)
    raw = s1 + s2 + notch + diast
    raw = raw - float(np.mean(raw))
    span = float(np.max(raw) - np.min(raw))
    scaled = 1.0 + (pi / max(span, 1e-6)) * raw
    # Ensure flow stays modestly positive or mild retrograde (physiological diastolic minimum >= 0.18)
    scaled = np.maximum(scaled, 0.18)
    scaled = scaled / float(np.mean(scaled))
    return scaled


def _build_unit_ogrid_blockmesh(nx: int = 56, nr: int = 8, nt: int = 10) -> str:
    """Build clean unit-cylinder O-grid (x in [0,1], r in [0,1]) with boundary-layer wall grading."""
    a = 0.36
    c = 1.0 / math.sqrt(2.0)
    pts2d = [(-a, -a), (+a, -a), (+a, +a), (-a, +a), (-c, -c), (+c, -c), (+c, +c), (-c, +c)]
    v_lines = [
        f"    ({xv:.8g} {yv:.8g} {zv:.8g}) // {s*8+i}"
        for s, xv in enumerate((0.0, 1.0))
        for i, (yv, zv) in enumerate(pts2d)
    ]
    arcs = []
    for s, xv in enumerate((0.0, 1.0)):
        o = s * 8
        arcs += [
            f"    arc {o+4} {o+5} ({xv:.8g} 0 -1)",
            f"    arc {o+5} {o+6} ({xv:.8g} 1 0)",
            f"    arc {o+6} {o+7} ({xv:.8g} 0 1)",
            f"    arc {o+7} {o+4} ({xv:.8g} -1 0)",
        ]
    g_w = 0.35
    return f"""FoamFile
{{
    version 2.0; format ascii; class dictionary; object blockMeshDict;
}}
scale 1.0;
vertices
(
{chr(10).join(v_lines)}
);
blocks
(
    hex (0 1 2 3 8 9 10 11)   ({nt} {nt} {nx}) simpleGrading (1 1 1)
    hex (4 5 1 0 12 13 9 8)   ({nt} {nr} {nx}) simpleGrading (1 {1.0/g_w:.4g} 1)
    hex (5 6 2 1 13 14 10 9)  ({nt} {nr} {nx}) simpleGrading (1 {1.0/g_w:.4g} 1)
    hex (6 7 3 2 14 15 11 10) ({nt} {nr} {nx}) simpleGrading (1 {1.0/g_w:.4g} 1)
    hex (7 4 0 3 15 12 8 11)  ({nt} {nr} {nx}) simpleGrading (1 {1.0/g_w:.4g} 1)
);
edges
(
{chr(10).join(arcs)}
);
boundary
(
    inlet
    {{
        type patch;
        faces ( (0 3 2 1) (4 0 1 5) (5 1 2 6) (6 2 3 7) (7 3 0 4) );
    }}
    outlet
    {{
        type patch;
        faces ( (8 9 10 11) (12 13 9 8) (13 14 10 9) (14 15 11 10) (15 12 8 11) );
    }}
    wall
    {{
        type wall;
        faces ( (4 5 13 12) (5 6 14 13) (6 7 15 14) (7 4 12 15) );
    }}
);
mergePatchPairs ();
"""


def _artery_centerline_and_radius(
    u: np.ndarray,
    theta: np.ndarray,
    p: VascularWssParams,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]:
    """
    Map unit axial u in [0, 1] and circumferential angle theta to:
      centerline (cx, cy, cz), local tangent (tx, ty, tz), local radius R(u, theta) [m], and L_tot [m].
    """
    D0 = p.diameter_mm * 1e-3
    R0 = 0.5 * D0
    sev = p.severity_pct / 100.0
    n = len(u)

    L_tot = 10.0 * D0 if p.geometry in ("femoral_stent_overlap", "vertebrobasilar_dolichoectasia", "fmd_string_of_beads", "subclavian_artery_kink") else (9.0 * D0 if p.geometry in ("coronary_s_curve", "tandem_stent_restenosis", "tortuous_aaa_ectasia", "popliteal_entrapment_bend", "graft_anastomosis_hood", "iliac_kissing_stents", "av_fistula_swing_segment") else 8.0 * D0)
    s = u * L_tot
    cx = s.copy()
    cy = np.zeros(n, dtype=np.float64)
    cz = np.zeros(n, dtype=np.float64)
    rad = np.full(n, R0, dtype=np.float64)

    if p.geometry == "carotid_bulb_plaque":
        # Carotid sinus bulb dilation on outer (+y) wall + eccentric lipid plaque on opposite (-y) wall!
        s_bulb = 0.36 * L_tot
        w_bulb = 1.45 * D0
        b_bulb = np.where(np.abs(s - s_bulb) <= w_bulb, 0.5 * (1.0 + np.cos(math.pi * (s - s_bulb) / w_bulb)), 0.0)
        s_plq = 0.48 * L_tot
        w_plq = 1.25 * D0
        b_plq = np.where(np.abs(s - s_plq) <= w_plq, 0.5 * (1.0 + np.cos(math.pi * (s - s_plq) / w_plq)), 0.0)
        # Asymmetric outer-wall sinus bulge (+cos(theta)) and inner-wall eccentric plaque (-cos(theta))
        sinus_lobe = 0.5 * (1.0 + np.cos(theta))
        plaque_lobe = 0.5 * (1.0 - np.cos(theta))
        cy = 0.22 * R0 * b_bulb + 0.28 * sev * R0 * b_plq
        rad = R0 * (1.0 + 0.38 * b_bulb * (0.4 + 0.6 * sinus_lobe) - 0.88 * sev * b_plq * (0.35 + 0.65 * plaque_lobe))
        rad = np.maximum(rad, 0.26 * R0)
    elif p.geometry == "eccentric_stenosis":
        s_c = 0.40 * L_tot
        w_s = 1.25 * D0
        bell = np.where(np.abs(s - s_c) <= w_s, 0.5 * (1.0 + np.cos(math.pi * (s - s_c) / w_s)), 0.0)
        cy = 0.42 * sev * R0 * bell
        rad = R0 * (1.0 - 0.92 * sev * bell)
        rad = np.maximum(rad, 0.24 * R0)
    elif p.geometry == "fusiform_aaa":
        s_c = 0.46 * L_tot
        w_a = 1.85 * D0
        bell = np.where(np.abs(s - s_c) <= w_a, 0.5 * (1.0 + np.cos(math.pi * (s - s_c) / w_a)), 0.0)
        # Mild anterior eccentricity (typical infrarenal AAA bulging anteriorly away from spine!)
        cy = 0.24 * sev * R0 * bell
        rad = R0 * (1.0 + 0.96 * sev * bell)
    elif p.geometry == "coronary_s_curve":
        # Smooth S-curved epicardial coronary artery with focal mid-segment stenosis
        env = np.sin(math.pi * u) ** 2
        cy = 1.15 * D0 * np.sin(2.0 * math.pi * u) * env
        s_c = 0.50 * L_tot
        w_s = 1.20 * D0
        bell = np.where(np.abs(s - s_c) <= w_s, 0.5 * (1.0 + np.cos(math.pi * (s - s_c) / w_s)), 0.0)
        rad = R0 * (1.0 - 0.90 * sev * bell)
        rad = np.maximum(rad, 0.26 * R0)
    elif p.geometry == "tandem_stent_restenosis":
        # Dual tandem in-stent restenosis constrictions separated by inter-lesion disturbed pocket
        s1, s2 = 0.30 * L_tot, 0.62 * L_tot
        w1, w2 = 1.05 * D0, 1.05 * D0
        b1 = np.where(np.abs(s - s1) <= w1, 0.5 * (1.0 + np.cos(math.pi * (s - s1) / w1)), 0.0)
        b2 = np.where(np.abs(s - s2) <= w2, 0.5 * (1.0 + np.cos(math.pi * (s - s2) / w2)), 0.0)
        cy = 0.16 * sev * R0 * (b1 - 0.85 * b2)
        rad = R0 * (1.0 - 0.90 * sev * np.maximum(b1, 0.90 * b2))
        rad = np.maximum(rad, 0.26 * R0)
    elif p.geometry == "saccular_berry_aneurysm":
        # Intracranial lateral saccular berry aneurysm dome -> deep low-TAWSS / high-RRT/ECAP stagnation dome!
        s_c = 0.46 * L_tot
        w_a = 1.30 * D0
        bell = np.where(np.abs(s - s_c) <= w_a, 0.5 * (1.0 + np.cos(math.pi * (s - s_c) / w_a)), 0.0)
        dome_lobe = 0.5 * (1.0 + np.cos(theta))
        cy = 0.62 * sev * R0 * bell
        rad = R0 * (1.0 + 0.95 * sev * bell * (0.35 + 0.65 * dome_lobe))
    elif p.geometry == "aortic_arch_coarctation":
        # Pulsatile curved aortic arch isthmus coarctation + post-stenotic dilated descending aorta!
        env = np.sin(math.pi * u)
        cy = 0.95 * D0 * env
        s_coa = 0.42 * L_tot
        w_coa = 0.95 * D0
        b_coa = np.where(np.abs(s - s_coa) <= w_coa, 0.5 * (1.0 + np.cos(math.pi * (s - s_coa) / w_coa)), 0.0)
        s_post = 0.68 * L_tot
        w_post = 1.65 * D0
        b_post = np.where(np.abs(s - s_post) <= w_post, 0.5 * (1.0 + np.cos(math.pi * (s - s_post) / w_post)), 0.0)
        rad = R0 * (1.0 - 0.82 * sev * b_coa + 0.34 * sev * b_post)
        rad = np.maximum(rad, 0.28 * R0)
    elif p.geometry == "helical_swirl_artery":
        # Genuine 3D out-of-plane helical torsion artery (Caro 1996 swirling flow suppressing low-TAWSS/high-OSI!)
        env = np.sin(math.pi * u) ** 2
        cy = 0.88 * D0 * np.sin(2.0 * math.pi * u) * env
        cz = 0.78 * D0 * np.cos(2.0 * math.pi * u) * env
        s_c = 0.48 * L_tot
        w_s = 1.25 * D0
        bell = np.where(np.abs(s - s_c) <= w_s, 0.5 * (1.0 + np.cos(math.pi * (s - s_c) / w_s)), 0.0)
        rad = R0 * (1.0 - 0.82 * sev * bell)
        rad = np.maximum(rad, 0.28 * R0)
    elif p.geometry == "post_stenotic_aneurysm":
        # Focal arterial stenosis (0.34L) transitioning immediately into eccentric post-stenotic aneurysm sac (0.62L)
        s_st, s_an = 0.34 * L_tot, 0.62 * L_tot
        w_st, w_an = 1.05 * D0, 1.65 * D0
        bst = np.where(np.abs(s - s_st) <= w_st, 0.5 * (1.0 + np.cos(math.pi * (s - s_st) / w_st)), 0.0)
        ban = np.where(np.abs(s - s_an) <= w_an, 0.5 * (1.0 + np.cos(math.pi * (s - s_an) / w_an)), 0.0)
        cy = 0.16 * sev * R0 * bst - 0.36 * sev * R0 * ban
        rad = R0 * (1.0 - 0.86 * sev * bst + 0.82 * sev * ban)
        rad = np.maximum(rad, 0.26 * R0)
    elif p.geometry == "tortuous_aaa_ectasia":
        # 3D Tortuous S-Curved Abdominal Aortic Aneurysm (out-of-plane torsion + asymmetric fusiform AAA sac)
        env = np.sin(math.pi * u) ** 2
        cy = 0.85 * D0 * np.sin(2.0 * math.pi * u) * env
        cz = 0.45 * D0 * env
        s_c = 0.50 * L_tot
        w_a = 1.95 * D0
        bell = np.where(np.abs(s - s_c) <= w_a, 0.5 * (1.0 + np.cos(math.pi * (s - s_c) / w_a)), 0.0)
        outer_lobe = 0.5 * (1.0 + np.cos(theta))
        rad = R0 * (1.0 + 0.92 * sev * bell * (0.65 + 0.35 * outer_lobe))
    elif p.geometry == "renal_ostial_plaque":
        # Curved Aorto-Renal Ostial Atherosclerotic Plaque (proximal curved takeoff + eccentric ostial lip + distal flare)
        cy = 0.80 * D0 * (np.sin(math.pi * u) ** 2) * (1.0 - 0.55 * u)
        s_ost, s_fl = 0.30 * L_tot, 0.56 * L_tot
        w_ost, w_fl = 1.05 * D0, 1.45 * D0
        b_ost = np.where(np.abs(s - s_ost) <= w_ost, 0.5 * (1.0 + np.cos(math.pi * (s - s_ost) / w_ost)), 0.0)
        b_fl = np.where(np.abs(s - s_fl) <= w_fl, 0.5 * (1.0 + np.cos(math.pi * (s - s_fl) / w_fl)), 0.0)
        plaque_lobe = 0.5 * (1.0 - np.cos(theta))
        rad = R0 * (1.0 - 0.88 * sev * b_ost * (0.35 + 0.65 * plaque_lobe) + 0.24 * sev * b_fl)
        rad = np.maximum(rad, 0.26 * R0)
    elif p.geometry == "popliteal_entrapment_bend":
        # Popliteal Artery Entrapment Syndrome (PAES): sharp knee-flexion arch + apex muscular compression + post-bend ectasia
        cy = 1.45 * D0 * (np.sin(math.pi * u) ** 2)
        s_c, s_ec = 0.48 * L_tot, 0.72 * L_tot
        w_c, w_ec = 1.05 * D0, 1.35 * D0
        b_c = np.where(np.abs(s - s_c) <= w_c, 0.5 * (1.0 + np.cos(math.pi * (s - s_c) / w_c)), 0.0)
        b_ec = np.where(np.abs(s - s_ec) <= w_ec, 0.5 * (1.0 + np.cos(math.pi * (s - s_ec) / w_ec)), 0.0)
        inner_lobe = 0.5 * (1.0 - np.cos(theta))
        rad = R0 * (1.0 - 0.86 * sev * b_c * (0.35 + 0.65 * inner_lobe) + 0.22 * sev * b_ec)
        rad = np.maximum(rad, 0.26 * R0)
    elif p.geometry == "femoral_stent_overlap":
        # Superficial Femoral Artery (SFA) Candy-Wrapper Stent-Edge Restenosis (proximal + distal edge intimal hyperplasia)
        cy = 0.55 * D0 * (np.sin(math.pi * u) ** 2)
        s1, s2, smid = 0.26 * L_tot, 0.72 * L_tot, 0.49 * L_tot
        w_e, w_m = 0.85 * D0, 1.45 * D0
        b1 = np.where(np.abs(s - s1) <= w_e, 0.5 * (1.0 + np.cos(math.pi * (s - s1) / w_e)), 0.0)
        b2 = np.where(np.abs(s - s2) <= w_e, 0.5 * (1.0 + np.cos(math.pi * (s - s2) / w_e)), 0.0)
        bm = np.where(np.abs(s - smid) <= w_m, 0.5 * (1.0 + np.cos(math.pi * (s - smid) / w_m)), 0.0)
        rad = R0 * (1.0 - 0.86 * sev * np.maximum(b1, 0.94 * b2) + 0.14 * bm)
        rad = np.maximum(rad, 0.26 * R0)
    elif p.geometry == "vertebrobasilar_dolichoectasia":
        # 3D Out-of-Plane Vertebrobasilar Dolichoectasia: elongated corkscrew S-bend + diffuse ectatic dilation -> high-RRT brainstem stroke risk!
        env = np.sin(math.pi * u) ** 2
        cy = 1.15 * D0 * np.sin(2.0 * math.pi * u) * env
        cz = 0.65 * D0 * np.sin(math.pi * u) * env
        rad = R0 * (1.0 + 0.62 * sev * env * (0.75 + 0.25 * np.cos(theta)))
    elif p.geometry == "graft_anastomosis_hood":
        # End-to-Side Surgical Bypass Graft Hood: steep curved entry hood + eccentric heel/toe suture-line intimal hyperplasia!
        cy = 1.10 * D0 * (np.sin(math.pi * u) ** 2) * (1.0 - 0.45 * u)
        s_hood, s_toe = 0.34 * L_tot, 0.58 * L_tot
        w_h, w_t = 1.35 * D0, 1.05 * D0
        bh = np.where(np.abs(s - s_hood) <= w_h, 0.5 * (1.0 + np.cos(math.pi * (s - s_hood) / w_h)), 0.0)
        bt = np.where(np.abs(s - s_toe) <= w_t, 0.5 * (1.0 + np.cos(math.pi * (s - s_toe) / w_t)), 0.0)
        hood_lobe = 0.5 * (1.0 + np.cos(theta))
        toe_lobe = 0.5 * (1.0 - np.cos(theta))
        rad = R0 * (1.0 + 0.42 * bh * (0.35 + 0.65 * hood_lobe) - 0.86 * sev * bt * (0.35 + 0.65 * toe_lobe))
        rad = np.maximum(rad, 0.26 * R0)
    elif p.geometry == "carotid_web_shelf":
        # Carotid Artery Web: thin razor-like posterior intimal shelf inside carotid bulb -> deep distal stagnation pocket (cryptogenic stroke!)
        s_bulb, s_web = 0.44 * L_tot, 0.36 * L_tot
        w_bulb, w_web = 1.55 * D0, 0.46 * D0
        bb = np.where(np.abs(s - s_bulb) <= w_bulb, 0.5 * (1.0 + np.cos(math.pi * (s - s_bulb) / w_bulb)), 0.0)
        bw = np.where(np.abs(s - s_web) <= w_web, 0.5 * (1.0 + np.cos(math.pi * (s - s_web) / w_web)), 0.0)
        shelf_lobe = 0.5 * (1.0 - np.cos(theta))
        cy = 0.20 * R0 * bb + 0.32 * sev * R0 * bw
        rad = R0 * (1.0 + 0.34 * bb - 0.90 * sev * bw * (0.25 + 0.75 * shelf_lobe))
        rad = np.maximum(rad, 0.28 * R0)
    elif p.geometry == "fmd_string_of_beads":
        # Fibromuscular Dysplasia (FMD) String-of-Beads: 4 alternating aneurysmal micro-beads & stenotic septa!
        env = np.where((u >= 0.14) & (u <= 0.86), np.sin(math.pi * (u - 0.14) / 0.72) ** 2, 0.0)
        wave = np.sin(8.0 * math.pi * (u - 0.14) / 0.72)
        cy = 0.35 * D0 * (np.sin(math.pi * u) ** 2)
        rad = R0 * (1.0 + 0.48 * sev * env * wave)
        rad = np.maximum(rad, 0.30 * R0)
    elif p.geometry == "subclavian_artery_kink":
        # 3D Out-of-Plane Subclavian Tortuous Kink: sharp localized 3D helical S-kink + inner-bend crease narrowing
        env = np.sin(math.pi * u) ** 2
        cy = 1.35 * D0 * np.sin(2.0 * math.pi * u) * env
        cz = 0.72 * D0 * np.sin(math.pi * u) * env
        s_k = 0.46 * L_tot
        w_k = 1.05 * D0
        bk = np.where(np.abs(s - s_k) <= w_k, 0.5 * (1.0 + np.cos(math.pi * (s - s_k) / w_k)), 0.0)
        inner_lobe = 0.5 * (1.0 - np.cos(theta))
        rad = R0 * (1.0 - 0.80 * sev * bk * (0.35 + 0.65 * inner_lobe) + 0.22 * sev * np.where(np.abs(s - 0.66 * L_tot) <= 1.2 * D0, 0.5 * (1.0 + np.cos(math.pi * (s - 0.66 * L_tot) / (1.2 * D0))), 0.0))
        rad = np.maximum(rad, 0.28 * R0)
    elif p.geometry == "iliac_kissing_stents":
        # Aortoiliac Kissing Stents Remodeling: asymmetric D-shaped ovalized flow-divider ridge + distal stent-edge step
        s_st = 0.44 * L_tot
        w_st = 1.85 * D0
        bst = np.where(np.abs(s - s_st) <= w_st, 0.5 * (1.0 + np.cos(math.pi * (s - s_st) / w_st)), 0.0)
        s_ed = 0.68 * L_tot
        w_ed = 0.85 * D0
        bed = np.where(np.abs(s - s_ed) <= w_ed, 0.5 * (1.0 + np.cos(math.pi * (s - s_ed) / w_ed)), 0.0)
        cy = 0.48 * D0 * (np.sin(math.pi * u) ** 2)
        d_flat = 0.24 * np.cos(2.0 * theta) + 0.32 * (0.5 * (1.0 - np.cos(theta)))
        rad = R0 * (1.0 - 0.70 * sev * bst * d_flat - 0.58 * sev * bed)
        rad = np.maximum(rad, 0.28 * R0)
    elif p.geometry == "av_fistula_swing_segment":
        # Hemodialysis AV Fistula Juxta-Anastomotic Swing-Segment: sharp curved venous arch + outflow dilation & swing stenosis!
        cy = 1.38 * D0 * (np.sin(math.pi * u) ** 2) * (1.0 - 0.25 * u)
        cz = 0.38 * D0 * np.sin(2.0 * math.pi * u) * (np.sin(math.pi * u) ** 2)
        s_sw, w_sw = 0.42 * L_tot, 0.95 * D0
        s_dil, w_dil = 0.72 * L_tot, 1.45 * D0
        bsw = np.where(np.abs(s - s_sw) <= w_sw, 0.5 * (1.0 + np.cos(math.pi * (s - s_sw) / w_sw)), 0.0)
        bdil = np.where(np.abs(s - s_dil) <= w_dil, 0.5 * (1.0 + np.cos(math.pi * (s - s_dil) / w_dil)), 0.0)
        inner_w = 0.5 * (1.0 - np.cos(theta))
        rad = R0 * (1.0 - 0.82 * sev * bsw * (0.35 + 0.65 * inner_w) + 0.42 * bdil)
        rad = np.maximum(rad, 0.28 * R0)
    elif p.geometry == "mycotic_saccular_bleb":
        # Infected Mycotic Pseudoaneurysm with Narrow Neck + Thin-Walled Eccentric Daughter Bleb (Extreme RRT/Rupture Risk!)
        s_sac, w_sac = 0.48 * L_tot, 1.20 * D0
        s_blb, w_blb = 0.54 * L_tot, 0.65 * D0
        bsac = np.where(np.abs(s - s_sac) <= w_sac, 0.5 * (1.0 + np.cos(math.pi * (s - s_sac) / w_sac)), 0.0)
        bblb = np.where(np.abs(s - s_blb) <= w_blb, 0.5 * (1.0 + np.cos(math.pi * (s - s_blb) / w_blb)), 0.0)
        lobe = np.maximum(0.0, np.cos(theta)) ** 2
        bleb_lobe = np.maximum(0.0, np.cos(theta - 0.35)) ** 4
        cy = 0.32 * sev * R0 * bsac + 0.26 * sev * R0 * bblb
        rad = R0 * (1.0 + 0.95 * sev * bsac * (0.18 + 0.82 * lobe) + 0.72 * sev * bblb * bleb_lobe)
        rad = np.maximum(rad, 0.30 * R0)

    # Analytical finite-difference 3D centerline tangent (tx, ty, tz) & orthonormal Bishop frame (n, b)
    du = 1e-4
    u_p = np.clip(u + du, 0.0, 1.0)
    u_m = np.clip(u - du, 0.0, 1.0)
    dzdx = np.zeros(n, dtype=np.float64)
    if p.geometry == "coronary_s_curve":
        cy_p = 1.15 * D0 * np.sin(2.0 * math.pi * u_p) * (np.sin(math.pi * u_p) ** 2)
        cy_m = 1.15 * D0 * np.sin(2.0 * math.pi * u_m) * (np.sin(math.pi * u_m) ** 2)
        dydx = (cy_p - cy_m) / np.maximum((u_p - u_m) * L_tot, 1e-9)
    elif p.geometry == "aortic_arch_coarctation":
        cy_p = 0.95 * D0 * np.sin(math.pi * u_p)
        cy_m = 0.95 * D0 * np.sin(math.pi * u_m)
        dydx = (cy_p - cy_m) / np.maximum((u_p - u_m) * L_tot, 1e-9)
    elif p.geometry == "helical_swirl_artery":
        env_p = np.sin(math.pi * u_p) ** 2
        env_m = np.sin(math.pi * u_m) ** 2
        cy_p = 0.88 * D0 * np.sin(2.0 * math.pi * u_p) * env_p
        cy_m = 0.88 * D0 * np.sin(2.0 * math.pi * u_m) * env_m
        cz_p = 0.78 * D0 * np.cos(2.0 * math.pi * u_p) * env_p
        cz_m = 0.78 * D0 * np.cos(2.0 * math.pi * u_m) * env_m
        dx_s = np.maximum((u_p - u_m) * L_tot, 1e-9)
        dydx = (cy_p - cy_m) / dx_s
        dzdx = (cz_p - cz_m) / dx_s
    elif p.geometry == "tortuous_aaa_ectasia":
        env_p = np.sin(math.pi * u_p) ** 2
        env_m = np.sin(math.pi * u_m) ** 2
        cy_p = 0.85 * D0 * np.sin(2.0 * math.pi * u_p) * env_p
        cy_m = 0.85 * D0 * np.sin(2.0 * math.pi * u_m) * env_m
        cz_p = 0.45 * D0 * env_p
        cz_m = 0.45 * D0 * env_m
        dx_s = np.maximum((u_p - u_m) * L_tot, 1e-9)
        dydx = (cy_p - cy_m) / dx_s
        dzdx = (cz_p - cz_m) / dx_s
    elif p.geometry == "renal_ostial_plaque":
        cy_p = 0.80 * D0 * (np.sin(math.pi * u_p) ** 2) * (1.0 - 0.55 * u_p)
        cy_m = 0.80 * D0 * (np.sin(math.pi * u_m) ** 2) * (1.0 - 0.55 * u_m)
        dydx = (cy_p - cy_m) / np.maximum((u_p - u_m) * L_tot, 1e-9)
    elif p.geometry == "popliteal_entrapment_bend":
        cy_p = 1.45 * D0 * (np.sin(math.pi * u_p) ** 2)
        cy_m = 1.45 * D0 * (np.sin(math.pi * u_m) ** 2)
        dydx = (cy_p - cy_m) / np.maximum((u_p - u_m) * L_tot, 1e-9)
    elif p.geometry == "femoral_stent_overlap":
        cy_p = 0.55 * D0 * (np.sin(math.pi * u_p) ** 2)
        cy_m = 0.55 * D0 * (np.sin(math.pi * u_m) ** 2)
        dydx = (cy_p - cy_m) / np.maximum((u_p - u_m) * L_tot, 1e-9)
    elif p.geometry == "vertebrobasilar_dolichoectasia":
        env_p = np.sin(math.pi * u_p) ** 2
        env_m = np.sin(math.pi * u_m) ** 2
        cy_p = 1.15 * D0 * np.sin(2.0 * math.pi * u_p) * env_p
        cy_m = 1.15 * D0 * np.sin(2.0 * math.pi * u_m) * env_m
        cz_p = 0.65 * D0 * np.sin(math.pi * u_p) * env_p
        cz_m = 0.65 * D0 * np.sin(math.pi * u_m) * env_m
        dx_s = np.maximum((u_p - u_m) * L_tot, 1e-9)
        dydx = (cy_p - cy_m) / dx_s
        dzdx = (cz_p - cz_m) / dx_s
    elif p.geometry == "graft_anastomosis_hood":
        cy_p = 1.10 * D0 * (np.sin(math.pi * u_p) ** 2) * (1.0 - 0.45 * u_p)
        cy_m = 1.10 * D0 * (np.sin(math.pi * u_m) ** 2) * (1.0 - 0.45 * u_m)
        dydx = (cy_p - cy_m) / np.maximum((u_p - u_m) * L_tot, 1e-9)
    elif p.geometry == "fmd_string_of_beads":
        cy_p = 0.35 * D0 * (np.sin(math.pi * u_p) ** 2)
        cy_m = 0.35 * D0 * (np.sin(math.pi * u_m) ** 2)
        dydx = (cy_p - cy_m) / np.maximum((u_p - u_m) * L_tot, 1e-9)
    elif p.geometry == "subclavian_artery_kink":
        env_p = np.sin(math.pi * u_p) ** 2
        env_m = np.sin(math.pi * u_m) ** 2
        cy_p = 1.35 * D0 * np.sin(2.0 * math.pi * u_p) * env_p
        cy_m = 1.35 * D0 * np.sin(2.0 * math.pi * u_m) * env_m
        cz_p = 0.72 * D0 * np.sin(math.pi * u_p) * env_p
        cz_m = 0.72 * D0 * np.sin(math.pi * u_m) * env_m
        dx_s = np.maximum((u_p - u_m) * L_tot, 1e-9)
        dydx = (cy_p - cy_m) / dx_s
        dzdx = (cz_p - cz_m) / dx_s
    elif p.geometry == "iliac_kissing_stents":
        cy_p = 0.48 * D0 * (np.sin(math.pi * u_p) ** 2)
        cy_m = 0.48 * D0 * (np.sin(math.pi * u_m) ** 2)
        dydx = (cy_p - cy_m) / np.maximum((u_p - u_m) * L_tot, 1e-9)
    elif p.geometry == "av_fistula_swing_segment":
        env_p = np.sin(math.pi * u_p) ** 2
        env_m = np.sin(math.pi * u_m) ** 2
        cy_p = 1.38 * D0 * env_p * (1.0 - 0.25 * u_p)
        cy_m = 1.38 * D0 * env_m * (1.0 - 0.25 * u_m)
        cz_p = 0.38 * D0 * np.sin(2.0 * math.pi * u_p) * env_p
        cz_m = 0.38 * D0 * np.sin(2.0 * math.pi * u_m) * env_m
        dx_s = np.maximum((u_p - u_m) * L_tot, 1e-9)
        dydx = (cy_p - cy_m) / dx_s
        dzdx = (cz_p - cz_m) / dx_s
    else:
        dydx = np.zeros(n, dtype=np.float64)

    t_norm = np.sqrt(1.0 + dydx * dydx + dzdx * dzdx)
    tx = 1.0 / t_norm
    ty = dydx / t_norm
    tz = dzdx / t_norm
    tangents = np.column_stack([tx, ty, tz])
    # Smooth twist-free orthonormal cross-section basis (n, b) via Gram-Schmidt against +Y
    ref_y = np.tile(np.array([0.0, 1.0, 0.0]), (n, 1))
    n_raw = ref_y - ty[:, None] * tangents
    n_len = np.maximum(np.linalg.norm(n_raw, axis=1, keepdims=True), 1e-12)
    normals = n_raw / n_len
    binormals = np.cross(tangents, normals)
    centers = np.column_stack([cx, cy, cz])
    return centers, normals, binormals, rad, L_tot


def _morph_blockmesh_points(points_file: Path, p: VascularWssParams) -> Tuple[int, float]:
    """Smoothly morph OpenFOAM constant/polyMesh/points from unit cylinder to clinical 3D artery."""
    text = points_file.read_text(encoding="utf-8")
    m = re.search(r"\n(\d+)\s*\n\(\s*\n(.*?)\n\)\s*\n", text, flags=re.S)
    if not m:
        raise RuntimeError("Could not parse OpenFOAM constant/polyMesh/points")
    n_pts = int(m.group(1))
    body = m.group(2)
    vals = np.fromstring(body.replace("(", " ").replace(")", " "), sep=" ", dtype=np.float64)
    if vals.size != n_pts * 3:
        raise RuntimeError(f"Point count mismatch: expected {n_pts*3}, got {vals.size}")
    pts = vals.reshape((n_pts, 3))

    u = np.clip(pts[:, 0], 0.0, 1.0)
    y_u = pts[:, 1]
    z_u = pts[:, 2]
    r_u = np.hypot(y_u, z_u)
    theta = np.arctan2(z_u, y_u)

    centers, normals, binormals, rad, L_tot = _artery_centerline_and_radius(u, theta, p)
    local_r = r_u * rad
    new_pts = (
        centers
        + (local_r * np.cos(theta))[:, None] * normals
        + (local_r * np.sin(theta))[:, None] * binormals
    )

    lines = [f"({x:.9g} {y:.9g} {z:.9g})" for x, y, z in new_pts]
    new_text = text[: m.start(2)] + "\n".join(lines) + text[m.end(2) :]
    points_file.write_text(new_text, encoding="utf-8")
    return n_pts, L_tot


def _transport_properties(rheology: str) -> str:
    if rheology == "BirdCarreau":
        # Cho & Kensey (1991) human blood Bird-Carreau parameters (kinematic nu = mu / 1060)
        return """FoamFile
{
    version 2.0; format ascii; class dictionary; object transportProperties;
}
transportModel  BirdCarreau;
nu0             [0 2 -1 0 0 0 0] 5.283e-05;
nuInf           [0 2 -1 0 0 0 0] 3.255e-06;
k               [0 0  1 0 0 0 0] 3.313;
n               [0 0  0 0 0 0 0] 0.3568;
a               [0 0  0 0 0 0 0] 2.0;
"""
    if rheology == "Casson":
        # Casson blood yield-stress model (tau_y = 0.004 Pa -> kinematic tau0 = 3.77e-6 m^2/s^2)
        return """FoamFile
{
    version 2.0; format ascii; class dictionary; object transportProperties;
}
transportModel  Casson;
m               [0 2 -1 0 0 0 0] 3.255e-06;
tau0            [0 2 -2 0 0 0 0] 3.7736e-06;
nuMin           [0 2 -1 0 0 0 0] 3.255e-06;
nuMax           [0 2 -1 0 0 0 0] 5.283e-05;
"""
    if rheology == "HerschelBulkley":
        # Herschel-Bulkley yield-stress shear-thinning blood model
        return """FoamFile
{
    version 2.0; format ascii; class dictionary; object transportProperties;
}
transportModel  HerschelBulkley;
k               [0 2 -1 0 0 0 0] 8.46e-06;
n               [0 0  0 0 0 0 0] 0.78;
tau0            [0 2 -2 0 0 0 0] 3.7736e-06;
nu0             [0 2 -1 0 0 0 0] 5.283e-05;
"""
    return """FoamFile
{
    version 2.0; format ascii; class dictionary; object transportProperties;
}
transportModel  Newtonian;
nu              [0 2 -1 0 0 0 0] 3.302e-06;
"""


def _write_openfoam_case(case_dir: Path, p: VascularWssParams) -> Tuple[float, np.ndarray, np.ndarray]:
    for sub in ("0", "constant", "system"):
        (case_dir / sub).mkdir(parents=True, exist_ok=True)

    T_cycle = 60.0 / p.heart_rate_bpm
    q_mean_m3s = (p.mean_flow_ml_min * 1e-6) / 60.0
    n_tbl = 41
    phases = np.linspace(0.0, 1.0, n_tbl)
    f_wave = _pulsatile_waveform(phases, p.pulsatility_index)
    t_tbl = phases * T_cycle
    q_tbl = q_mean_m3s * f_wave

    # Simulate 1.12 cardiac cycles: first 0.12*T ramps cleanly from steady init, then sample 10 phases across [0.12*T, 1.12*T]!
    t_warmup = 0.12 * T_cycle
    t_end = t_warmup + T_cycle
    write_dt = T_cycle / 10.0

    # Periodic table spanning [0, 1.4*T]
    t_all = []
    q_all = []
    for cyc in (0, 1):
        for k in range(n_tbl - 1):
            tt = cyc * T_cycle + float(t_tbl[k])
            if tt <= t_end + 0.1 * T_cycle:
                t_all.append(tt)
                q_all.append(float(q_tbl[k]))
    t_all.append(t_end + 0.15 * T_cycle)
    q_all.append(float(q_tbl[0]))
    tbl_lines = "\n".join(f"                ({tt:.6f} {qq:.9e})" for tt, qq in zip(t_all, q_all))

    (case_dir / "system" / "blockMeshDict").write_text(_build_unit_ogrid_blockmesh(nx=54, nr=8, nt=9), encoding="utf-8")
    (case_dir / "constant" / "transportProperties").write_text(_transport_properties(p.rheology), encoding="utf-8")
    (case_dir / "constant" / "turbulenceProperties").write_text(
        """FoamFile
{
    version 2.0; format ascii; class dictionary; object turbulenceProperties;
}
simulationType laminar;
""",
        encoding="utf-8",
    )

    u_mean = q_mean_m3s / (math.pi * (0.5 * p.diameter_mm * 1e-3) ** 2)
    (case_dir / "0" / "U").write_text(
        f"""FoamFile
{{
    version 2.0; format ascii; class volVectorField; object U;
}}
dimensions [0 1 -1 0 0 0 0];
internalField uniform ({u_mean:.6g} 0 0);
boundaryField
{{
    inlet
    {{
        type                flowRateInletVelocity;
        volumetricFlowRate  table
        (
{tbl_lines}
        );
        extrapolateProfile  false;
        value               uniform ({u_mean:.6g} 0 0);
    }}
    outlet
    {{
        type inletOutlet;
        inletValue uniform (0 0 0);
        value uniform ({u_mean:.6g} 0 0);
    }}
    wall
    {{
        type noSlip;
    }}
}}
""",
        encoding="utf-8",
    )

    (case_dir / "0" / "p").write_text(
        """FoamFile
{
    version 2.0; format ascii; class volScalarField; object p;
}
dimensions [0 2 -2 0 0 0 0];
internalField uniform 0;
boundaryField
{
    inlet  { type zeroGradient; }
    outlet { type fixedValue; value uniform 0; }
    wall   { type zeroGradient; }
}
""",
        encoding="utf-8",
    )

    dt_init = min(0.0025, T_cycle / 320.0)
    (case_dir / "system" / "controlDict").write_text(
        f"""FoamFile
{{
    version 2.0; format ascii; class dictionary; object controlDict;
}}
application     pimpleFoam;
startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         {t_end:.6f};
deltaT          {dt_init:.6f};
writeControl    adjustableRunTime;
writeInterval   {write_dt:.6f};
purgeWrite      0;
writeFormat     ascii;
writePrecision  6;
writeCompression off;
timeFormat      general;
timePrecision   6;
runTimeModifiable true;
adjustTimeStep  yes;
maxCo           6.0;
maxDeltaT       {write_dt / 4.0:.6f};

functions
{{
    wallShearStress1
    {{
        type            wallShearStress;
        libs            (fieldFunctionObjects);
        writeControl    writeTime;
        patches         (wall);
    }}
}}
""",
        encoding="utf-8",
    )

    (case_dir / "system" / "fvSchemes").write_text(
        """FoamFile
{
    version 2.0; format ascii; class dictionary; object fvSchemes;
}
ddtSchemes
{
    default         Euler;
}
gradSchemes
{
    default         cellLimited Gauss linear 1;
}
divSchemes
{
    default         none;
    div(phi,U)      Gauss linearUpwind grad(U);
    div((nuEff*dev2(T(grad(U))))) Gauss linear;
}
laplacianSchemes
{
    default         Gauss linear limited corrected 0.5;
}
interpolationSchemes
{
    default         linear;
}
snGradSchemes
{
    default         limited corrected 0.5;
}
""",
        encoding="utf-8",
    )

    (case_dir / "system" / "fvSolution").write_text(
        """FoamFile
{
    version 2.0; format ascii; class dictionary; object fvSolution;
}
solvers
{
    p
    {
        solver          GAMG;
        smoother        DICGaussSeidel;
        tolerance       1e-6;
        relTol          0.02;
    }
    pFinal
    {
        $p;
        relTol          0;
    }
    U
    {
        solver          PBiCGStab;
        preconditioner  DILU;
        tolerance       1e-6;
        relTol          0.05;
    }
    UFinal
    {
        $U;
        relTol          0;
    }
}
PIMPLE
{
    nOuterCorrectors            2;
    nCorrectors                 2;
    nNonOrthogonalCorrectors    1;
    pRefCell                    0;
    pRefValue                   0;
}
relaxationFactors
{
    equations
    {
        "U.*" 0.85;
    }
}
""",
        encoding="utf-8",
    )

    (case_dir / "system" / "decomposeParDict").write_text(
        f"""FoamFile
{{
    version 2.0; format ascii; class dictionary; object decomposeParDict;
}}
numberOfSubdomains {N_PROCS};
method scotch;
""",
        encoding="utf-8",
    )
    return T_cycle, phases, f_wave


def _list_time_dirs(case_dir: Path) -> List[Tuple[float, str]]:
    out = []
    for child in case_dir.iterdir():
        if not child.is_dir():
            continue
        try:
            t_val = float(child.name)
            if t_val > 1e-9:
                out.append((t_val, child.name))
        except ValueError:
            pass
    out.sort(key=lambda x: x[0])
    return out


def _compute_apparent_viscosity_mpas(shear_rate: np.ndarray, rheology: str) -> np.ndarray:
    """Compute physical apparent dynamic viscosity mu [mPa*s] matching OpenFOAM transportProperties."""
    g = np.maximum(shear_rate, 1e-3)
    if rheology == "BirdCarreau":
        mu0, mu_inf, lam, n = 56.0, 3.45, 3.313, 0.3568
        return mu_inf + (mu0 - mu_inf) * (1.0 + (lam * g) ** 2) ** ((n - 1.0) / 2.0)
    if rheology == "Casson":
        tau_y = 0.004  # Pa
        mu_inf = 0.00345  # Pa*s
        mu_pa_s = (np.sqrt(tau_y / g) + np.sqrt(mu_inf)) ** 2
        return np.clip(mu_pa_s * 1000.0, 3.45, 56.0)
    if rheology == "HerschelBulkley":
        tau_y = 0.004
        k_hb = 8.46e-6 * BLOOD_RHO
        n_hb = 0.78
        mu_pa_s = tau_y / g + k_hb * (g ** (n_hb - 1.0))
        return np.clip(mu_pa_s * 1000.0, 3.45, 56.0)
    return np.full_like(g, 3.5, dtype=np.float32)


def run_openfoam_vascular_wss(params: VascularWssParams) -> Dict[str, Any]:
    import vtk
    from vtk.util import numpy_support

    p = params.normalized()
    key = p.case_key()
    t_total0 = time.perf_counter()

    workdir = Path(tempfile.mkdtemp(prefix="of_vasc_wss_"))
    try:
        t_mesh0 = time.perf_counter()
        T_cycle, wave_phases, wave_f = _write_openfoam_case(workdir, p)
        _run_foam(workdir, "blockMesh", timeout=60)
        n_pts_mesh, L_tot = _morph_blockmesh_points(workdir / "constant" / "polyMesh" / "points", p)
        t_mesh = time.perf_counter() - t_mesh0

        t_solve0 = time.perf_counter()
        if N_PROCS > 1:
            _run_foam(workdir, "decomposePar -force", timeout=60)
            _run_foam(
                workdir,
                f"mpirun --allow-run-as-root --oversubscribe -np {N_PROCS} pimpleFoam -parallel",
                timeout=220,
            )
            _run_foam(workdir, "reconstructPar -newTimes", timeout=90)
        else:
            _run_foam(workdir, "pimpleFoam", timeout=220)
        t_solve = time.perf_counter() - t_solve0

        t_post0 = time.perf_counter()
        _run_foam(
            workdir,
            "foamToVTK -useTimeName -noFaceZones -noZero -fields '(U p wallShearStress)'",
            timeout=90,
        )

        # Discover exported VTK time directories cleanly (e.g. VTK/case_0.16 or VTK/0.16)
        vtk_root = workdir / "VTK"
        time_entries: List[Tuple[float, Path]] = []
        for child in vtk_root.iterdir():
            if not child.is_dir():
                continue
            # Directory name is either "<time>" or "<case>_<time>"
            tail = child.name.rsplit("_", 1)[-1]
            try:
                tv = float(tail)
                if tv > 1e-9 and (child / "internal.vtu").is_file():
                    time_entries.append((tv, child))
            except ValueError:
                pass
        time_entries.sort(key=lambda x: x[0])

        t_warmup = 0.12 * T_cycle - 1e-4
        beat_entries = [(tv, d) for tv, d in time_entries if tv >= t_warmup]
        if len(beat_entries) < 4:
            beat_entries = time_entries
        if not beat_entries:
            raise RuntimeError("foamToVTK produced no transient VTK time directories")

        def read_vtp_pts(path: Path):
            r = vtk.vtkXMLPolyDataReader()
            r.SetFileName(str(path))
            r.Update()
            c2p = vtk.vtkCellDataToPointData()
            c2p.SetInputData(r.GetOutput())
            c2p.Update()
            return c2p.GetOutput()

        def read_vtu_pts(path: Path):
            r = vtk.vtkXMLUnstructuredGridReader()
            r.SetFileName(str(path))
            r.Update()
            c2p = vtk.vtkCellDataToPointData()
            c2p.SetInputData(r.GetOutput())
            c2p.Update()
            return c2p.GetOutput()

        wall_wss_vecs = []
        wall_wss_mags = []
        wall_p_list = []
        ts_t_phase = []
        ts_u_max = []
        ts_dp_mmhg = []
        ts_wss_mean = []
        ts_wss_max = []

        peak_dir: Optional[Path] = None
        peak_u_global = -1.0
        wall_ref_poly = None
        n_cells = 0
        n_nodes = 0

        for tv, tdir in beat_entries:
            wp_path = tdir / "boundary" / "wall.vtp"
            if not wp_path.is_file():
                wp_cands = list(tdir.rglob("wall.vtp"))
                if not wp_cands:
                    continue
                wp_path = wp_cands[0]
            wp = read_vtp_pts(wp_path)
            im = read_vtu_pts(tdir / "internal.vtu")
            if wall_ref_poly is None:
                wall_ref_poly = vtk.vtkPolyData()
                wall_ref_poly.DeepCopy(wp)
                n_cells = int(im.GetNumberOfCells())
                n_nodes = int(im.GetNumberOfPoints())

            wss_arr = wp.GetPointData().GetArray("wallShearStress")
            if wss_arr is not None:
                w_np = numpy_support.vtk_to_numpy(wss_arr).astype(np.float64) * BLOOD_RHO
            else:
                w_np = np.zeros((wp.GetNumberOfPoints(), 3), dtype=np.float64)
            w_mag = np.linalg.norm(w_np, axis=1)
            wall_wss_vecs.append(w_np)
            wall_wss_mags.append(w_mag)

            p_arr_w = wp.GetPointData().GetArray("p")
            p_w_mmhg = (
                numpy_support.vtk_to_numpy(p_arr_w).astype(np.float64) * BLOOD_RHO * PA_TO_MMHG + 85.0
                if p_arr_w is not None
                else np.full(wp.GetNumberOfPoints(), 85.0)
            )
            wall_p_list.append(p_w_mmhg)

            u_im = numpy_support.vtk_to_numpy(im.GetPointData().GetArray("U")).astype(np.float64)
            u_mag_im = np.linalg.norm(u_im, axis=1)
            u_pk = float(np.max(u_mag_im))
            if u_pk > peak_u_global:
                peak_u_global = u_pk
                peak_dir = tdir

            dp_mmhg = 0.0
            in_path = tdir / "boundary" / "inlet.vtp"
            out_path = tdir / "boundary" / "outlet.vtp"
            if in_path.is_file() and out_path.is_file():
                in_p = read_vtp_pts(in_path).GetPointData().GetArray("p")
                out_p = read_vtp_pts(out_path).GetPointData().GetArray("p")
                if in_p is not None and out_p is not None:
                    dp_mmhg = float(
                        (np.mean(numpy_support.vtk_to_numpy(in_p)) - np.mean(numpy_support.vtk_to_numpy(out_p)))
                        * BLOOD_RHO
                        * PA_TO_MMHG
                    )

            ts_t_phase.append(round((tv - beat_entries[0][0]) / max(T_cycle, 1e-6), 3))
            ts_u_max.append(round(u_pk, 3))
            ts_dp_mmhg.append(round(dp_mmhg, 2))
            ts_wss_mean.append(round(float(np.mean(w_mag)), 3))
            ts_wss_max.append(round(float(np.max(w_mag)), 2))

        if wall_ref_poly is None or not wall_wss_vecs or peak_dir is None:
            raise RuntimeError("Failed extracting wallShearStress time series from OpenFOAM")

        # Exact Hemodynamic Thrombosis & Atherogenesis Biomarkers integrated across cardiac beat!
        W_vecs = np.stack(wall_wss_vecs, axis=0)   # (Nt, Npts, 3) [Pa]
        W_mags = np.stack(wall_wss_mags, axis=0)   # (Nt, Npts) [Pa]
        P_wall = np.stack(wall_p_list, axis=0)

        tawss = np.mean(W_mags, axis=0)
        mean_vec_mag = np.linalg.norm(np.mean(W_vecs, axis=0), axis=1)
        osi = np.clip(0.5 * (1.0 - mean_vec_mag / np.maximum(tawss, 1e-6)), 0.0, 0.5)
        rrt = np.clip(1.0 / np.maximum((1.0 - 2.0 * osi) * tawss, 0.02), 0.0, 50.0)
        ecap = np.clip(osi / np.maximum(tawss, 0.05), 0.0, 10.0)
        peak_wss = np.max(W_mags, axis=0)
        mean_p_mmhg = np.mean(P_wall, axis=0)

        # Estimate near-wall shear rate & apparent viscosity from TAWSS
        shear_wall = tawss / 0.0035
        mu_wall_mpas = _compute_apparent_viscosity_mpas(shear_wall, p.rheology)
        # Re-refine shear rate with non-Newtonian mu (2 fixed-point steps)
        for _ in range(2):
            shear_wall = tawss / np.maximum(mu_wall_mpas * 1e-3, 1e-5)
            mu_wall_mpas = _compute_apparent_viscosity_mpas(shear_wall, p.rheology)

        # Build clean wall.vtp with all biomarkers (coordinates converted to mm for intuitive viewer scale)
        pts_w_m = numpy_support.vtk_to_numpy(wall_ref_poly.GetPoints().GetData()).astype(np.float64)
        pts_w_mm = (pts_w_m * 1000.0).astype(np.float32)

        wall_vtp_poly = vtk.vtkPolyData()
        wall_vtp_poly.DeepCopy(wall_ref_poly)
        vpts_w = vtk.vtkPoints()
        vpts_w.SetData(numpy_support.numpy_to_vtk(pts_w_mm, deep=True))
        wall_vtp_poly.SetPoints(vpts_w)
        wpd = wall_vtp_poly.GetPointData()
        for nm in [wpd.GetArrayName(i) for i in range(wpd.GetNumberOfArrays())]:
            wpd.RemoveArray(nm)
        wall_vtp_poly.GetCellData().Initialize()

        def add_arr(pd_obj, name: str, data: np.ndarray, active: bool = False):
            va = numpy_support.numpy_to_vtk(np.asarray(data, dtype=np.float32), deep=True)
            va.SetName(name)
            pd_obj.AddArray(va)
            if active:
                pd_obj.SetActiveScalars(name)

        add_arr(wpd, "TAWSS_pa", tawss, active=True)
        add_arr(wpd, "OSI", osi)
        add_arr(wpd, "RRT", rrt)
        add_arr(wpd, "ECAP", ecap)
        add_arr(wpd, "Peak_WSS_pa", peak_wss)
        add_arr(wpd, "p_mmhg", mean_p_mmhg)
        add_arr(wpd, "mu_mpas", mu_wall_mpas)

        tri_f = vtk.vtkTriangleFilter()
        tri_f.SetInputData(wall_vtp_poly)
        tri_f.Update()
        nrm_f = vtk.vtkPolyDataNormals()
        nrm_f.SetInputData(tri_f.GetOutput())
        nrm_f.ComputePointNormalsOn()
        nrm_f.SplittingOff()
        nrm_f.Update()
        wall_vtp_str = _poly_to_vtp(nrm_f.GetOutput())

        # Reload Peak Systolic timestep for 3D internal velocity slice, cross-sections & streamlines!
        im_pk = read_vtu_pts(peak_dir / "internal.vtu")

        # Compute U_mag, p_mmhg, mu_mpas on internal mesh at peak systole
        u_vec_pk = numpy_support.vtk_to_numpy(im_pk.GetPointData().GetArray("U")).astype(np.float64)
        u_mag_pk = np.linalg.norm(u_vec_pk, axis=1)
        p_pk_arr = numpy_support.vtk_to_numpy(im_pk.GetPointData().GetArray("p")).astype(np.float64)
        p_pk_mmhg = p_pk_arr * BLOOD_RHO * PA_TO_MMHG + 85.0

        # Compute velocity gradient / shear rate via vtkGradientFilter
        grad_f = vtk.vtkGradientFilter()
        grad_f.SetInputData(im_pk)
        grad_f.SetInputScalars(vtk.vtkDataObject.FIELD_ASSOCIATION_POINTS, "U")
        grad_f.SetResultArrayName("gradU")
        grad_f.Update()
        im_grad = grad_f.GetOutput()
        gu = numpy_support.vtk_to_numpy(im_grad.GetPointData().GetArray("gradU")).astype(np.float64).reshape(-1, 3, 3)
        S_ten = 0.5 * (gu + np.swapaxes(gu, 1, 2))
        shear_im = np.sqrt(2.0 * np.sum(S_ten * S_ten, axis=(1, 2)))
        mu_im_mpas = _compute_apparent_viscosity_mpas(shear_im, p.rheology)

        # Scale internal mesh coordinates to mm for VTK slicing & streamlines
        pts_im_mm = (numpy_support.vtk_to_numpy(im_grad.GetPoints().GetData()).astype(np.float64) * 1000.0).astype(np.float32)
        im_mm = vtk.vtkUnstructuredGrid()
        im_mm.ShallowCopy(im_grad)
        vpts_im = vtk.vtkPoints()
        vpts_im.SetData(numpy_support.numpy_to_vtk(pts_im_mm, deep=True))
        im_mm.SetPoints(vpts_im)
        impd = im_mm.GetPointData()
        add_arr(impd, "U_mag", u_mag_pk, active=True)
        add_arr(impd, "p_mmhg", p_pk_mmhg)
        add_arr(impd, "mu_mpas", mu_im_mpas)
        add_arr(impd, "Shear_s", shear_im)
        # Keep U vector in mm/s? Keep in m/s — streamline integrator steps in mesh coords (mm), direction is scale-invariant!
        impd.SetActiveVectors("U")

        # 1. Longitudinal center slice (z = 0)
        pl_long = vtk.vtkPlane()
        pl_long.SetOrigin(0.0, 0.0, 0.0)
        pl_long.SetNormal(0.0, 0.0, 1.0)
        cut_long = vtk.vtkCutter()
        cut_long.SetInputData(im_mm)
        cut_long.SetCutFunction(pl_long)
        cut_long.Update()
        tri_l = vtk.vtkTriangleFilter()
        tri_l.SetInputData(cut_long.GetOutput())
        tri_l.Update()
        slice_long_str = _poly_to_vtp(_keep_only(tri_l.GetOutput(), ("U_mag", "p_mmhg", "mu_mpas", "Shear_s")))

        # 2. 5 Axial cross-section slices
        L_mm = L_tot * 1000.0
        app_cross = vtk.vtkAppendPolyData()
        for frac in (0.18, 0.36, 0.50, 0.66, 0.84):
            pl = vtk.vtkPlane()
            pl.SetOrigin(frac * L_mm, 0.0, 0.0)
            pl.SetNormal(1.0, 0.0, 0.0)
            cut = vtk.vtkCutter()
            cut.SetInputData(im_mm)
            cut.SetCutFunction(pl)
            cut.Update()
            if cut.GetOutput().GetNumberOfPoints() > 0:
                app_cross.AddInputData(cut.GetOutput())
        app_cross.Update()
        tri_c = vtk.vtkTriangleFilter()
        tri_c.SetInputData(app_cross.GetOutput())
        tri_c.Update()
        slice_cross_str = _poly_to_vtp(_keep_only(tri_c.GetOutput(), ("U_mag", "p_mmhg", "mu_mpas", "Shear_s")))

        # 3. 3D Peak-Systolic Streamlines seeded near inlet
        seed_pts = vtk.vtkPoints()
        R_mm = 0.5 * p.diameter_mm
        for r_f in (0.18, 0.45, 0.72):
            n_ang = 6 if r_f < 0.3 else 10
            for k in range(n_ang):
                ang = 2.0 * math.pi * k / n_ang
                seed_pts.InsertNextPoint(0.02 * L_mm, r_f * R_mm * math.cos(ang), r_f * R_mm * math.sin(ang))
        seed_pd = vtk.vtkPolyData()
        seed_pd.SetPoints(seed_pts)

        st = vtk.vtkStreamTracer()
        st.SetInputData(im_mm)
        st.SetSourceData(seed_pd)
        st.SetIntegrationDirectionToForward()
        st.SetMaximumPropagation(1.4 * L_mm)
        st.SetInitialIntegrationStep(0.08 * p.diameter_mm)
        st.SetIntegratorTypeToRungeKutta45()
        st.Update()
        tube = vtk.vtkTubeFilter()
        tube.SetInputData(st.GetOutput())
        tube.SetRadius(0.026 * p.diameter_mm)
        tube.SetNumberOfSides(6)
        tube.CappingOn()
        tube.Update()
        streamlines_str = _poly_to_vtp(_keep_only(tube.GetOutput(), ("U_mag", "p_mmhg", "mu_mpas", "Shear_s")))

        # Axial profiles (24 bins along s/D) for TAWSS, OSI, RRT, P
        s_over_d_pts = pts_w_m[:, 0] / (p.diameter_mm * 1e-3)
        n_bins = 24
        edges = np.linspace(0.0, L_tot / (p.diameter_mm * 1e-3), n_bins + 1)
        ax_s, ax_tawss, ax_osi, ax_rrt, ax_p = [], [], [], [], []
        for b in range(n_bins):
            mask = (s_over_d_pts >= edges[b]) & (s_over_d_pts < edges[b + 1])
            if np.any(mask):
                ax_s.append(round(0.5 * float(edges[b] + edges[b + 1]), 2))
                ax_tawss.append(round(float(np.mean(tawss[mask])), 3))
                ax_osi.append(round(float(np.mean(osi[mask])), 4))
                ax_rrt.append(round(float(np.mean(rrt[mask])), 2))
                ax_p.append(round(float(np.mean(mean_p_mmhg[mask])), 2))

        # Summary KPIs
        D_m = p.diameter_mm * 1e-3
        q_m3s = (p.mean_flow_ml_min * 1e-6) / 60.0
        u_mean_in = q_m3s / (math.pi * (0.5 * D_m) ** 2)
        mean_mu_mpas = float(np.mean(mu_im_mpas))
        re_mean = BLOOD_RHO * u_mean_in * D_m / max(mean_mu_mpas * 1e-3, 1e-5)
        womersley = 0.5 * D_m * math.sqrt(2.0 * math.pi * (p.heart_rate_bpm / 60.0) * BLOOD_RHO / max(mean_mu_mpas * 1e-3, 1e-5))
        low_tawss_pct = float(np.mean(tawss < 0.4) * 100.0)
        high_osi_pct = float(np.mean(osi > 0.2) * 100.0)

        t_post = time.perf_counter() - t_post0
        t_tot = time.perf_counter() - t_total0

        metrics = {
            "case_key": key,
            "solver": f"OpenFOAM v2512 pimpleFoam ({p.rheology}, {N_PROCS}-core MPI)",
            "params": asdict(p),
            "kpis": {
                "mean_tawss_pa": round(float(np.mean(tawss)), 3),
                "max_tawss_pa": round(float(np.max(tawss)), 2),
                "peak_systolic_wss_pa": round(float(np.max(peak_wss)), 2),
                "max_osi": round(float(np.max(osi)), 3),
                "mean_osi": round(float(np.mean(osi)), 3),
                "max_rrt": round(float(np.max(rrt)), 2),
                "max_ecap": round(float(np.max(ecap)), 2),
                "low_tawss_area_pct": round(low_tawss_pct, 1),
                "high_osi_area_pct": round(high_osi_pct, 1),
                "peak_velocity_ms": round(peak_u_global, 3),
                "peak_dp_mmhg": round(max(ts_dp_mmhg) if ts_dp_mmhg else 0.0, 2),
                "mean_viscosity_mpas": round(mean_mu_mpas, 2),
                "reynolds_mean": int(round(re_mean)),
                "womersley_alpha": round(womersley, 2),
                "n_cells": n_cells,
                "n_nodes": n_nodes,
                "vessel_length_mm": round(L_mm, 1),
            },
            "charts": {
                "axial_biomarkers": {
                    "s_over_d": ax_s,
                    "tawss_pa": ax_tawss,
                    "osi": ax_osi,
                    "rrt": ax_rrt,
                    "p_mmhg": ax_p,
                },
                "cardiac_cycle": {
                    "t_phase": ts_t_phase,
                    "u_max_ms": ts_u_max,
                    "dp_mmhg": ts_dp_mmhg,
                    "wss_mean_pa": ts_wss_mean,
                    "wss_max_pa": ts_wss_max,
                },
            },
            "timing_sec": {
                "mesh_morph": round(t_mesh, 2),
                "pimple_foam": round(t_solve, 2),
                "vtk_biomarkers": round(t_post, 2),
                "total": round(t_tot, 2),
            },
            "computed_at": datetime.now(timezone.utc).isoformat(),
        }

        return {
            "case_key": key,
            "metrics": metrics,
            "vtps": {
                "wall.vtp": wall_vtp_str,
                "slice_long.vtp": slice_long_str,
                "slice_cross.vtp": slice_cross_str,
                "streamlines.vtp": streamlines_str,
            },
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
