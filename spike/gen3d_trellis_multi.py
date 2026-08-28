"""TRELLIS MULTI-image-to-3D → textured GLB.
Usage: python gen3d_trellis_multi.py <out_glb> <img1> <img2> ... [--seed N]
"""
import os, sys
os.environ['ATTN_BACKEND'] = 'xformers'
os.environ['SPCONV_ALGO'] = 'native'
from PIL import Image
from trellis.pipelines import TrellisImageTo3DPipeline
from trellis.utils import postprocessing_utils

args = sys.argv[1:]
seed = 1
if '--seed' in args:
    i = args.index('--seed'); seed = int(args[i + 1]); args = args[:i] + args[i + 2:]
out_path, img_paths = args[0], args[1:]
images = [Image.open(p) for p in img_paths]
print(f"loading pipeline… ({len(images)} views)", flush=True)
pipe = TrellisImageTo3DPipeline.from_pretrained("microsoft/TRELLIS-image-large"); pipe.cuda()
print("running TRELLIS multi-image…", flush=True)
outputs = pipe.run_multi_image(images, seed=seed,
                               sparse_structure_sampler_params={"steps": 12, "cfg_strength": 7.5},
                               slat_sampler_params={"steps": 12, "cfg_strength": 3})
print("baking GLB…", flush=True)
glb = postprocessing_utils.to_glb(outputs['gaussian'][0], outputs['mesh'][0], simplify=0.95, texture_size=1024)
glb.export(out_path)
print("EXPORTED", out_path, flush=True)
