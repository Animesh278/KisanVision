"""
The ONE image preprocessing definition for KisanVision (rebuild Phase 2).

Every consumer imports from here: training-time evaluation, calibration, evaluation,
threshold selection and serving. The spec dict is written into each model_card.json and
`smart_system.vision.classifier` refuses to load a card whose spec differs.

Eval  : Resize(256) -> CenterCrop(224) -> ToTensor -> Normalize(ImageNet)
Train : RandomResizedCrop(224, scale=(0.4, 1)) + flips + rotation(20) + ColorJitter + RandomGrayscale
        + GaussianBlur(p=0.2) -> ToTensor -> Normalize(ImageNet)   (Section 4.3 of the master prompt)
"""
from __future__ import annotations

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
RESIZE = 256
CROP = 224

EVAL_SPEC = {
    "name": "kv-eval-v1",
    "steps": [
        {"op": "Resize", "size": RESIZE, "interpolation": "bilinear"},
        {"op": "CenterCrop", "size": CROP},
        {"op": "ToTensor"},
        {"op": "Normalize", "mean": list(IMAGENET_MEAN), "std": list(IMAGENET_STD)},
    ],
    "input": "PIL RGB image after ImageOps.exif_transpose",
}


def eval_transform():
    from torchvision import transforms as T
    return T.Compose([
        T.Resize(RESIZE, interpolation=T.InterpolationMode.BILINEAR),
        T.CenterCrop(CROP),
        T.ToTensor(),
        T.Normalize(IMAGENET_MEAN, IMAGENET_STD),
    ])


def train_transform(variant: str = "v2"):
    """Training augmentation. "v2" = the effb0-v2 recipe (unchanged). "v3" = wider crops (scale 0.25-1) plus
    RandomErasing after normalisation, against over-fitting the small field set when it is over-sampled."""
    from torchvision import transforms as T
    if variant not in ("v2", "v3"):
        raise ValueError(f"unknown augmentation variant {variant!r}")
    tail = [T.RandomErasing(p=0.25, scale=(0.02, 0.15), value="random")] if variant == "v3" else []
    return T.Compose([
        T.RandomResizedCrop(CROP, scale=(0.25, 1.0) if variant == "v3" else (0.4, 1.0)),
        T.RandomHorizontalFlip(),
        T.RandomVerticalFlip(),
        T.RandomRotation(20),
        T.ColorJitter(0.3, 0.3, 0.3, 0.05),
        T.RandomGrayscale(0.05),
        T.RandomApply([T.GaussianBlur(kernel_size=9, sigma=(0.1, 2.0))], p=0.2),
        T.ToTensor(),
        T.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        *tail,
    ])


def load_rgb(path_or_file):
    """Open an image the same way everywhere: decode, apply EXIF orientation, convert to RGB."""
    from PIL import Image, ImageOps
    with Image.open(path_or_file) as im:
        im = ImageOps.exif_transpose(im)
        return im.convert("RGB")
