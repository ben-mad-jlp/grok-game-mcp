"""Minimal TRELLIS image-to-3D inference → textured GLB.
Usage: python gen3d_trellis.py <input_image> <output_glb> [seed]
"""
import os, sys
os.environ['ATTN_BACKEND'] = 'xformers'      # we installed xformers, not flash-attn
os.environ['SPCONV_ALGO'] = 'native'
from PIL import Image
from trellis.pipelines import TrellisImageTo3DPipeline
from trellis.utils import postprocessing_utils

img_path, out_path = sys.argv[1], sys.argv[2]
seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1

print("loading pipeline (downloads weights on first run)…", flush=True)
pipe = TrellisImageTo3DPipeline.from_pretrained("microsoft/TRELLIS-image-large")
pipe.cuda()

image = Image.open(img_path)
print("running TRELLIS…", flush=True)
outputs = pipe.run(image, seed=seed)

print("baking GLB…", flush=True)
glb = postprocessing_utils.to_glb(outputs['gaussian'][0], outputs['mesh'][0],
                                  simplify=0.95, texture_size=1024)
glb.export(out_path)
print("EXPORTED", out_path, flush=True)
