"""
Modal Serverless 8-Core MPI OpenFOAM v2512 Engine for Non-Newtonian Pulsatile Arterial WSS / TAWSS / OSI / RRT.
Completes all 5 biomedical fluid mechanics workflows: genuine OpenFOAM v2512 pimpleFoam + BirdCarreau /
Casson / HerschelBulkley / Newtonian rheology on body-fitted 3D hexahedral arterial O-grid meshes.
"""

import os
from pathlib import Path

import modal

app = modal.App("openfoam-vascular-wss-3d")
HERE = Path(__file__).parent

image = (
    modal.Image.from_registry("opencfd/openfoam-run:2512", add_python="3.11")
    .apt_install("libglu1-mesa", "libgl1", "libgomp1")
    .pip_install("numpy", "vtk", "fastapi[standard]")
    .add_local_file(str(HERE / "openfoam_wss_solver.py"), "/app/openfoam_wss_solver.py", copy=True)
)


@app.function(
    image=image,
    cpu=8.0,
    memory=8192,
    timeout=360,
    scaledown_window=60,
    secrets=[modal.Secret.from_name("pipe-calc3d-secrets")],
)
@modal.asgi_app()
def fastapi_app():
    import sys

    sys.path.insert(0, "/app")
    from fastapi import Body, FastAPI, Header, HTTPException
    from openfoam_wss_solver import VascularWssParams, run_openfoam_vascular_wss

    web_app = FastAPI(title="OpenFOAM v2512 3D Pulsatile Non-Newtonian Arterial WSS/OSI/RRT Cloud")

    @web_app.get("/health")
    def health():
        return {
            "status": "ok",
            "rev": "v9-avf-mycotic",
            "engine": "OpenFOAM-v2512-8core-MPI-pimpleFoam-NonNewtonian",
            "geometries": [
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
            ],
            "rheologies": ["BirdCarreau", "Casson", "HerschelBulkley", "Newtonian"],
        }

    @web_app.post("/simulate")
    def simulate(payload: dict = Body(...), authorization: str | None = Header(default=None)):
        expected = os.environ.get("COMPUTE_AUTH_TOKEN", "")
        if expected and (not authorization or authorization != f"Bearer {expected}"):
            raise HTTPException(status_code=401, detail="Unauthorized")
        try:
            params = VascularWssParams(
                geometry=str(payload.get("geometry", "carotid_bulb_plaque")),
                rheology=str(payload.get("rheology", "BirdCarreau")),
                diameter_mm=float(payload.get("diameter_mm", 6.5)),
                severity_pct=float(payload.get("severity_pct", 55.0)),
                mean_flow_ml_min=float(payload.get("mean_flow_ml_min", 360.0)),
                heart_rate_bpm=float(payload.get("heart_rate_bpm", 75.0)),
                pulsatility_index=float(payload.get("pulsatility_index", 1.2)),
            )
            return run_openfoam_vascular_wss(params)
        except Exception as exc:
            import traceback
            raise HTTPException(status_code=500, detail=f"{exc}\n{traceback.format_exc()[-900:]}")

    return web_app
