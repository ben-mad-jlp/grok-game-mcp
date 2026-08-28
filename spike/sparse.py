"""SPIKE — COLMAP sparse SfM via pycolmap (CPU, masked). Reports % frames registered."""
import shutil
from pathlib import Path
import pycolmap

W = Path(__file__).parent / "work"
images = W / "images"
masks = W / "masks"
db = W / "db.db"
out = W / "sparse"

if db.exists(): db.unlink()
if out.exists(): shutil.rmtree(out)
out.mkdir(parents=True, exist_ok=True)

n_imgs = len(list(images.glob("*.png")))
print(f"images: {n_imgs}")

# Single shared camera; masks restrict features to the object.
reader = pycolmap.ImageReaderOptions()
reader.mask_path = str(masks)
reader.camera_model = "SIMPLE_RADIAL"
cpu = pycolmap.Device.cpu

print("== extract_features (CPU SIFT, masked) ==")
pycolmap.extract_features(db, images, camera_mode=pycolmap.CameraMode.SINGLE,
                          reader_options=reader, device=cpu)

print("== match_exhaustive (CPU) ==")
pycolmap.match_exhaustive(db, device=cpu)

print("== incremental_mapping ==")
maps = pycolmap.incremental_mapping(db, images, out)

best = max(maps.values(), key=lambda m: m.num_reg_images()) if maps else None
if best is None:
    print("RESULT: 0 models — reconstruction FAILED")
else:
    reg = best.num_reg_images()
    pts = best.num_points3D()
    print(f"\nRESULT: {len(maps)} model(s). best = {reg}/{n_imgs} frames registered "
          f"({100*reg/n_imgs:.0f}%), {pts} sparse 3D points")
    best.write(str(out / "0"))
