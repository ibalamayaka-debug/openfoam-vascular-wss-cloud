# OpenFOAM v2512 Non-Newtonian Pulsatile Arterial WSS / OSI / RRT Cloud

Live Web Workbench: **https://openfoam-vascular-wss-cloud.ibalamayaka.workers.dev**

## Overview
3D transient pulsatile arterial hemodynamics & wall-shear atherogenesis/thrombosis platform powered by **OpenFOAM v2512 (`pimpleFoam`, 8-core MPI)** on **Modal** serverless cloud compute and **Cloudflare Workers + KV + `@kitware/vtk.js` WebGL**.

### Features
- **5 Body-Fitted 3D Hexahedral O-Grid Arterial Geometries** (`blockMesh` + smooth C² vertex morphing with wall boundary-layer grading):
  1. `carotid_bulb_plaque` — Carotid Sinus Bulb + Eccentric Lipid Plaque
  2. `eccentric_stenosis` — Severe Eccentric Arterial Stenosis
  3. `fusiform_aaa` — Abdominal Aortic Aneurysm (AAA)
  4. `coronary_s_curve` — Tortuous Coronary S-Curve + Focal Plaque
  5. `tandem_stent_restenosis` — Tandem In-Stent Restenosis
- **4 Genuine OpenFOAM Blood Rheology Models**: `BirdCarreau` (Cho & Kensey 1991), `Casson` (yield-stress blood), `HerschelBulkley`, and `Newtonian`.
- **Full-Beat Hemodynamic Biomarkers** integrated directly from transient `wallShearStress`:
  - **TAWSS** (Time-Averaged Wall Shear Stress, Pa)
  - **OSI** (Oscillatory Shear Index, 0..0.5)
  - **RRT** (Relative Residence Time, Pa⁻¹)
  - **ECAP** (Endothelial Cell Activation Potential = OSI / TAWSS)
  - **Peak Systolic WSS**, **Low-TAWSS (<0.4 Pa) Area %**, **High-OSI (>0.2) Area %**, **Womersley α**, **Apparent Non-Newtonian Viscosity μ**
- **Binary-ZLib VTP** streaming (`wall.vtp`, `slice_long.vtp`, `slice_cross.vtp`, `streamlines.vtp`).
