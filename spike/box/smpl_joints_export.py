"""Export clean SMPL 24-joint sequence (standard order via J_regressor) + a rest pose,
for retargeting onto a character rig.
Run in 4D-Humans venv. Usage: python smpl_joints_export.py walk_smpl.npz walk_retarget.json
"""
import sys, json, numpy as np, torch
from hmr2.models import load_hmr2, DEFAULT_CHECKPOINT

npz, out = sys.argv[1], sys.argv[2]
d = np.load(npz)
go = torch.tensor(d['global_orient']).float()
bp = torch.tensor(d['body_pose']).float()
be = torch.tensor(d['betas']).float()
model, _ = load_hmr2(DEFAULT_CHECKPOINT); model = model.to('cuda').eval()
smpl = model.smpl
Jreg = smpl.J_regressor.detach().cpu().numpy()  # (24, 6890) standard SMPL joint regressor

# SMPL standard 24-joint parent tree
PARENTS = [-1,0,0,0,1,2,3,4,5,6,7,8,9,9,9,12,13,14,16,17,18,19,20,21]

def joints_of(global_orient, body_pose, betas):
    with torch.no_grad():
        o = smpl(global_orient=global_orient, body_pose=body_pose, betas=betas, pose2rot=False)
    v = o.vertices[0].cpu().numpy()
    return Jreg @ v   # (24,3) standard order

# rest pose: identity body_pose + identity global_orient, mean betas -> bind skeleton (A/T-ish)
eye = torch.eye(3).reshape(1,1,3,3)
rest_go = eye.clone()
rest_bp = eye.repeat(1,23,1,1)
mean_betas = be.mean(0, keepdim=True)
rest = joints_of(rest_go, rest_bp, mean_betas)

motion = [joints_of(go[i:i+1], bp[i:i+1], be[i:i+1]).tolist() for i in range(len(go))]
json.dump({"parents": PARENTS, "rest": rest.tolist(), "motion": motion}, open(out, "w"))
# sanity: head(15) should be far from pelvis(0) along the body's vertical axis
r = np.array(rest)
print(f"rest pelvis y={r[0,1]:.3f} head y={r[15,1]:.3f} Lankle y={r[7,1]:.3f}  (expect head>pelvis>ankle if +y up)")
print(f"exported {len(motion)} frames -> {out}")
