"""
Grad-CAM for the serving classifier (rebuild Phase 5; replaces legacy/plant_doctor/gradcam.py).

`forward_with_cam` does the ONE classifier forward pass of the pipeline with autograd enabled, so the same pass
gives logits, penultimate features and, on request, a Grad-CAM map for any class (Selvaraju et al. 2017:
channel weights = spatial mean of d logit / d activation of the last feature block, ReLU of the weighted sum).
The map covers the 224 x 224 centre crop the model actually saw (Resize 256 -> CenterCrop 224), so the overlay
is drawn on that crop, not on the full upload.
"""
from __future__ import annotations

import base64
import io

import numpy as np


def forward_with_cam(clf, x):
    """x: (1,3,224,224) normalised tensor -> (logits (1,C), features (1,F), cam(class_idx) -> (h,w) map in [0,1])."""
    import torch
    m = clf.model
    with torch.enable_grad():
        a = m.features(x.to(clf.device))
        f = torch.flatten(m.avgpool(a), 1)
        logits = m.classifier(f)

    def cam(class_idx: int) -> np.ndarray:
        (g,) = torch.autograd.grad(logits[0, class_idx], a, retain_graph=True)
        w = g.mean(dim=(2, 3), keepdim=True)
        c = torch.relu((w * a).sum(1))[0].detach()
        mx = float(c.max())
        return (c / mx if mx > 0 else c).float().cpu().numpy()

    return logits.detach(), f.detach(), cam


def model_view(im):
    """The 224 x 224 centre crop of a PIL image, exactly as the eval transform crops it (before ToTensor)."""
    from torchvision import transforms as T
    from smart_system.vision.preprocessing import CROP, RESIZE
    return T.CenterCrop(CROP)(T.Resize(RESIZE, interpolation=T.InterpolationMode.BILINEAR)(im))


def overlay_png_base64(im, cam: np.ndarray, alpha: float = 0.4) -> str:
    """Blend a JET-coloured CAM over the model's view of `im`; return a base64 PNG."""
    import cv2
    from PIL import Image
    view = np.asarray(model_view(im.convert("RGB")), dtype=np.uint8)
    h, w = view.shape[:2]
    heat = cv2.resize(cam.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    heat = cv2.applyColorMap(np.uint8(255 * np.clip(heat, 0, 1)), cv2.COLORMAP_JET)[:, :, ::-1]   # BGR -> RGB
    out = np.uint8((1 - alpha) * view + alpha * heat)
    buf = io.BytesIO()
    Image.fromarray(out).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")
