"""AI second opinion (smart_system/rag/second_opinion.py) and image input in GeminiClient. No network."""
from types import SimpleNamespace

from PIL import Image

from smart_system.rag.gemini_client import GeminiClient
from smart_system.rag.second_opinion import SecondOpinionLLM, clean, second_opinion

REPLY = ('{"is_plant_leaf": true, "crop": "chilli", "condition": "leaf curl", "confidence": "low", '
         '"visible_signs": ["Leaves curl upward."], "other_possibilities": [], '
         '"next_steps": ["Remove badly curled plants.", "Apply 2 g/l of mancozeb."]}')


class FakeModels:
    def __init__(self):
        self.contents = []

    def generate_content(self, model, contents, config):
        self.contents.append(contents)
        return SimpleNamespace(text=REPLY)


def test_clean_removes_chemicals_and_doses_only():
    out, n = clean({"crop": "tomato", "condition": "early blight", "visible_signs": ["Rings on old leaves."],
                    "other_possibilities": ["leaf mold", "none"],
                    "next_steps": ["Spray mancozeb.", "Use 2 g/l.", "Remove old leaves."]})
    assert out["next_steps"] == ["Remove old leaves."] and n == 2
    assert out["other_possibilities"] == ["leaf mold"]          # empty "none" items dropped
    assert out["condition"] == "early blight"


def test_second_opinion_sends_the_image_and_is_cleaned():
    sdk = SimpleNamespace(models=FakeModels())
    client = GeminiClient("unused", sdk=sdk)
    op, status = second_opinion(client, "OUT_OF_SCOPE", Image.new("RGB", (2000, 1500), (40, 140, 50)), {})
    assert status["status"] == "ok" and op["condition"] == "leaf curl"
    assert op["next_steps"] == ["Remove badly curled plants."] and op["removed_sentences"] == 1
    part, prompt = sdk.models.contents[0]                 # image part first, then the text prompt
    assert part.inline_data.mime_type == "image/jpeg" and "photo" in prompt
    with Image.open(__import__("io").BytesIO(part.inline_data.data)) as im:
        assert max(im.size) == 1024                       # downscaled before sending


def test_not_asked_when_the_model_answers_or_no_client():
    assert second_opinion(object(), "HEALTHY", Image.new("RGB", (10, 10)), {})[1]["status"] == "skipped"
    assert second_opinion(None, "UNCERTAIN", Image.new("RGB", (10, 10)), {})[1]["status"] == "skipped"
    assert SecondOpinionLLM.model_validate_json(REPLY).crop == "chilli"
