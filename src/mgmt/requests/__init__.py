import os
import re

from env import PLACEHOLDER_REGEX
from src.prod import VIDEO_FORMATS, IMAGE_FORMATS
from src.utils.common import visual_to_base64, get_ext

_DIR_PATH = os.path.dirname(os.path.abspath(__file__))


def load_request(fn: str, **placeholders) -> str:
    with open(os.path.join(_DIR_PATH, fn), "r", encoding="utf-8") as f:
        request = f.read()

    for key, value in placeholders.items():
        placeholder = f"{{{key}}}"
        if placeholder not in request:
            raise ValueError(f"Placeholder '{placeholder}' not found in file.")
        request = request.replace(placeholder, str(value))

    remaining = re.findall(PLACEHOLDER_REGEX, request)
    if remaining:
        raise ValueError(f"Not all placeholders were replaced in {fn}:\n{request}")

    return request


def request_with_visuals(request: str, visual_lps: list[str]) -> list:
    visual_data = []
    for lp in visual_lps:
        ext = get_ext(lp)
        if ext in IMAGE_FORMATS:
            data_url = f"data:image/{ext};base64,{visual_to_base64(lp)}"
            visual_data.append({"type": "image_url", "image_url": {"url": data_url}})
        elif ext in VIDEO_FORMATS:
            data_url = f"data:video/{ext};base64,{visual_to_base64(lp)}"
            visual_data.append({"type": "video_url", "video_url": {"url": data_url}})
        else:
            raise ValueError(f"Extension of {lp} does not belong to image or video!")
    return [{"type": "text", "text": request}] + visual_data


def request_has_visuals(request: str | list) -> bool:
    if isinstance(request, str):
        return False
    return any(item.get("type") in {"image_url", "video_url"} for item in request)
