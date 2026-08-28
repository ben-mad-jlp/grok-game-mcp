"""SPIKE — reconstruct the combined multi-elevation frame set.
mask (border green flood-fill) -> COLMAP sparse -> report registration into ONE model.
Run: spike/.venv/bin/python spike/recon_multi.py
"""
import shutil
from pathlib import Path
import numpy as np
from PIL import Image
from scipy.ndimage import label
import pycolmap

W = Path(__file__).parent / "work"
IMG = W / "m_images"; MSK = W / "m_masks"; OUT = W / "m_sparse"; DB = W / "m_db.db"
MSK.mkdir(exist_ok=True)
if DB.exists(): DB.unlink()
if OUT.exists(): shutil.rmtree(OUT)
OUT.mkdir(parents=True)

def make_mask(arr):
    r, g, b = arr[..., 0].astype(int), arr[..., 1].astype(int), arr[..., 2].astype(int)
    green = (g > 90) & (g - r > 35) & (g - b > 35)
    # background = green connected to border. label green, keep components touching border.
    lab, n = label(green)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])))
    border.discard(0)
    bg = np.isin(lab, list(border))
    return (~bg).astype(np.uint8) * 255

files = sorted(p.name for p in IMG.glob("*.png"))
for f in files:
    arr = np.asarray(Image.open(IMG / f).convert("RGB"))
    Image.fromarray(make_mask(arr)).save(MSK / f"{f}.png")
print(f"masked {len(files)} frames")

reader = pycolmap.ImageReaderOptions(); reader.mask_path = str(MSK)
reader.camera_model = "SIMPLE_RADIAL"
pycolmap.extract_features(DB, IMG, camera_mode=pycolmap.CameraMode.SINGLE,
                          reader_options=reader, device=pycolmap.Device.cpu)
pycolmap.match_exhaustive(DB, device=pycolmap.Device.cpu)
maps = pycolmap.incremental_mapping(DB, IMG, OUT)
if not maps:
    print("RESULT: 0 models — FAILED"); raise SystemExit
best = max(maps.values(), key=lambda m: m.num_reg_images())
# how many of each elevation registered in the best model?
names = [best.images[i].name for i in best.reg_image_ids()]
by = {k: sum(n.startswith(k) for n in names) for k in ("mid_", "hi_", "lo_")}
print(f"\nRESULT: {len(maps)} model(s). best = {best.num_reg_images()}/{len(files)} "
      f"({100*best.num_reg_images()/len(files):.0f}%), {best.num_points3D()} pts")
print(f"per-elevation in best model: {by}")
best.write(str(OUT / "0"))
