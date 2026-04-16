import json
import os
from dataclasses import dataclass, field

from env import ModelType
from src.prod import IMAGE_FORMATS, VIDEO_FORMATS
from src.prod.generators import comfy
from src.prod.generators.comfy.my_workflows import Workflow
from src.utils.common import get_rand_seed, get_ext

_DIR_PATH = os.path.dirname(os.path.abspath(__file__))
OUTPUT_ID = "output"


@dataclass
class ApiWorkflow(Workflow):
    filename: str
    output_id: str
    model_type: ModelType = ModelType.NONE

    input_id: str | None = None
    size_id: str | None = None
    positive_prompt_ids: list[str] = field(default_factory=list)
    negative_prompt_ids: list[str] = field(default_factory=list)
    seed_ids: list[str] = field(default_factory=list)
    noise_seed_ids: list[str] = field(default_factory=list)
    loras_id: str | None = None
    resizer_id: str | None = None
    florence2_run_id: str | None = None

    hook_pp_id: str | None = None
    hook_np_id: str | None = None
    main_pp_id: str | None = None
    main_np_id: str | None = None
    end_pp_id: str | None = None
    end_np_id: str | None = None

    def lp_api_wf(self) -> str:
        return os.path.join(_DIR_PATH, self.filename)

    def install(self):
        comfy.install_deps(self.lp_wf())
        comfy.download_models(self.lp_api_wf())

    def _apply_size(self, api_wf: dict, width: int, height: int):
        if not self.size_id:
            return

        resolutions = {
            ModelType.SDXL: {
                (1080, 1080): (896, 1152),
                (1080, 1350): (896, 1152),
                (1080, 1920): (768, 1344),
            },
            ModelType.FLUX2_DEV: {
                (1080, 1350): (896, 1152),
                (1080, 1920): (896, 1536),
            },
        }

        try:
            start_w, start_h = resolutions[self.model_type][(width, height)]
        except KeyError:
            raise RuntimeError(
                f"Unsupported resolution {width}x{height} for {self.model_type}"
            )

        api_wf[self.size_id]["inputs"]["width"] = start_w
        api_wf[self.size_id]["inputs"]["height"] = start_h

    def _apply_prompts(self, api_wf: dict, extra: dict):
        for pid in self.positive_prompt_ids:
            api_wf[pid]["inputs"]["text"] = extra.get("positive_prompt")

        for pid in self.negative_prompt_ids:
            negative = extra.get("negative_prompt")

            if self.model_type == ModelType.WAN22:
                negative_prefix = "low quality, blurry, distorted, artifacts"
                negative = f"{negative_prefix}, {negative}"

            api_wf[pid]["inputs"]["text"] = negative

        mapping = {
            self.hook_pp_id: "hook_pp",
            self.hook_np_id: "hook_np",
            self.main_pp_id: "main_pp",
            self.main_np_id: "main_np",
            self.end_pp_id: "end_pp",
            self.end_np_id: "end_np",
        }

        for prompt_id, key in mapping.items():
            if prompt_id:
                api_wf[prompt_id]["inputs"]["text"] = extra.get(key)

    def _apply_loras(self, api_wf: dict, loras: dict[str, float]):
        if not self.loras_id:
            return

        base = {
            k: v for k, v in api_wf[self.loras_id]["inputs"].items()
            if not k.startswith("lora_")
        }

        base.update({
            f"lora_{i}": {
                "on": True,
                "lora": name,
                "strength": strength
            }
            for i, (name, strength) in enumerate(loras.items(), start=1)
        })

        api_wf[self.loras_id]["inputs"] = base

    def _apply_seeds(self, api_wf: dict):
        for sid in self.seed_ids:
            api_wf[sid]["inputs"]["seed"] = get_rand_seed()

        for sid in self.noise_seed_ids:
            api_wf[sid]["inputs"]["noise_seed"] = get_rand_seed()

    def _apply_resizer(self, api_wf: dict, width: int, height: int):
        if not self.resizer_id:
            return

        api_wf[self.resizer_id]["inputs"]["target_width"] = width
        api_wf[self.resizer_id]["inputs"]["target_height"] = height

    def _apply_input(self, api_wf: dict, lp_input: str | None):
        if not self.input_id:
            return
        if not lp_input:
            raise ValueError("lp_input must not be empty")

        ext = get_ext(lp_input)
        if ext in IMAGE_FORMATS:
            api_wf[self.input_id]["inputs"]["image"] = lp_input
        elif ext in VIDEO_FORMATS:
            api_wf[self.input_id]["inputs"]["video"] = lp_input
        else:
            raise ValueError(f"Unsupported input extension: {ext}")

    def _apply_florence(self, api_wf: dict, extra: dict):
        if not self.florence2_run_id:
            return

        api_wf[self.florence2_run_id]["inputs"]["text_input"] = extra.get("fix_area")
        api_wf[self.florence2_run_id]["inputs"]["seed"] = get_rand_seed()

    def serialize(self, width: int, height: int, loras: dict[str, float], lp_input: str | None, **extra) -> dict:
        print("Serializing workflow...")

        with open(self.lp_api_wf(), encoding="utf-8") as f:
            api_wf = json.load(f)

        self._apply_size(api_wf, width, height)
        self._apply_prompts(api_wf, extra)
        self._apply_loras(api_wf, loras)
        self._apply_seeds(api_wf)
        self._apply_resizer(api_wf, width, height)
        self._apply_input(api_wf, lp_input)
        self._apply_florence(api_wf, extra)

        api_wf[OUTPUT_ID] = api_wf.pop(self.output_id)
        return api_wf


@dataclass
class ApiImageWorkflows:
    base_wf: ApiWorkflow
    size_wf: ApiWorkflow
    fix_wf: ApiWorkflow
    post_wf: ApiWorkflow

    def get_model_type(self) -> ModelType:
        return self.base_wf.model_type


@dataclass
class ApiVideoWorkflows:
    base_wf: ApiWorkflow
    audio_wf: ApiWorkflow | None
    size_wf: ApiWorkflow
    post_wf: ApiWorkflow | None

    def get_model_type(self) -> ModelType:
        return self.base_wf.model_type


@dataclass
class ApiWorkflows:
    image: ApiImageWorkflows
    video: ApiVideoWorkflows
