"""Render the fitted SMPL body mesh animation from walk_smpl.npz → mp4.
Run in the 4D-Humans venv (EGL headless). Usage: python render_smpl_mesh.py walk_smpl.npz walk_smpl.mp4
"""
import os; os.environ['PYOPENGL_PLATFORM'] = 'egl'
import sys, numpy as np, torch, trimesh, pyrender, imageio
from hmr2.models import load_hmr2, DEFAULT_CHECKPOINT

npz, out = sys.argv[1], sys.argv[2]
d = np.load(npz)
go = torch.tensor(d['global_orient']).float(); bp = torch.tensor(d['body_pose']).float(); be = torch.tensor(d['betas']).float()
model, _ = load_hmr2(DEFAULT_CHECKPOINT); model = model.to('cuda').eval()
faces = model.smpl.faces

W, H = 320, 420
r = pyrender.OffscreenRenderer(W, H)
cam = pyrender.PerspectiveCamera(yfov=np.pi/4.0)
campose = np.array([[1,0,0,0],[0,1,0,0],[0,0,1,2.4],[0,0,0,1]], float)
frames = []
for i in range(len(go)):
    with torch.no_grad():
        o = model.smpl(global_orient=go[i:i+1].cuda(), body_pose=bp[i:i+1].cuda(), betas=be[i:i+1].cuda(), pose2rot=False)
    v = o.vertices[0].cpu().numpy()
    v[:, 1] *= -1; v[:, 2] *= -1           # camera (y-down,z-away) → GL (y-up,z-toward viewer)
    v = v - v.mean(0)
    mesh = trimesh.Trimesh(v, faces, process=False)
    mat = pyrender.MetallicRoughnessMaterial(baseColorFactor=[0.7,0.7,0.75,1.0], metallicFactor=0.0, roughnessFactor=0.8)
    scene = pyrender.Scene(bg_color=[1,1,1,1.0], ambient_light=[0.35,0.35,0.35])
    scene.add(pyrender.Mesh.from_trimesh(mesh, material=mat, smooth=True))
    scene.add(cam, pose=campose)
    scene.add(pyrender.DirectionalLight(color=[1,1,1], intensity=4.0), pose=campose)
    color, _ = r.render(scene)
    frames.append(color)
r.delete()
imageio.mimsave(out, frames, fps=24, quality=8)
print(f"rendered {len(frames)} SMPL mesh frames -> {out}")
