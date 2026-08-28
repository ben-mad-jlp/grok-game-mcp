"""Run HMR2 (4D-Humans) on a video → per-frame SMPL pose params + 24 joints.
Foreground bbox from the plain background (no detector needed).
Usage: python fourd_infer.py <video.mp4> <out_prefix>
"""
import sys, json, numpy as np, cv2, torch
from torch.utils.data import DataLoader
from hmr2.models import load_hmr2, DEFAULT_CHECKPOINT
from hmr2.datasets.vitdet_dataset import ViTDetDataset

video, prefix = sys.argv[1], sys.argv[2]
device = 'cuda'
model, model_cfg = load_hmr2(DEFAULT_CHECKPOINT)
model = model.to(device).eval()

def fg_bbox(img):
    bg = np.median(np.concatenate([img[:5].reshape(-1,3), img[-5:].reshape(-1,3),
                                   img[:,:5].reshape(-1,3), img[:,-5:].reshape(-1,3)]), 0)
    d = np.linalg.norm(img.astype(float) - bg, axis=2)
    ys, xs = np.where(d > 30)
    if len(xs) < 50:
        h, w = img.shape[:2]; return [w*0.25, h*0.05, w*0.75, h*0.98]
    pad = 0.06; w = img.shape[1]; h = img.shape[0]
    x1,x2,y1,y2 = xs.min(), xs.max(), ys.min(), ys.max()
    bw,bh=x2-x1,y2-y1
    return [max(0,x1-bw*pad), max(0,y1-bh*pad), min(w,x2+bw*pad), min(h,y2+bh*pad)]

SMPL_PARENTS = [-1,0,0,0,1,2,3,4,5,6,7,8,9,9,9,12,13,14,16,17,18,19,20,21]
cap = cv2.VideoCapture(video)
joints_seq=[]; go_seq=[]; bp_seq=[]; betas_seq=[]; i=0; ok_count=0
while True:
    ok, frame = cap.read()
    if not ok: break
    box = np.array([fg_bbox(frame)], dtype=float)
    ds = ViTDetDataset(model_cfg, frame, box)
    batch = next(iter(DataLoader(ds, batch_size=1, shuffle=False)))
    batch = {k:(v.to(device) if isinstance(v,torch.Tensor) else v) for k,v in batch.items()}
    with torch.no_grad():
        out = model(batch)
    sp = out['pred_smpl_params']
    go = sp['global_orient'][0].cpu().numpy()        # (1,3,3)
    bp = sp['body_pose'][0].cpu().numpy()             # (23,3,3)
    betas = sp['betas'][0].cpu().numpy()
    # SMPL 24 joints (in SMPL space)
    smpl_out = model.smpl(global_orient=sp['global_orient'][:1], body_pose=sp['body_pose'][:1],
                          betas=sp['betas'][:1], pose2rot=False)
    j = smpl_out.joints[0,:24].cpu().numpy()
    joints_seq.append(j.tolist()); go_seq.append(go.tolist()); bp_seq.append(bp.tolist()); betas_seq.append(betas.tolist())
    ok_count+=1; i+=1
cap.release()
json.dump({"parents": SMPL_PARENTS, "joints": joints_seq}, open(f"{prefix}_joints.json","w"))
np.savez(f"{prefix}_smpl.npz", global_orient=np.array(go_seq), body_pose=np.array(bp_seq), betas=np.array(betas_seq))
print(f"frames={i} fitted={ok_count} joints_per_frame=24 -> {prefix}_joints.json + {prefix}_smpl.npz")
