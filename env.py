import os
import platform
import sys
from enum import Enum

from dotenv import load_dotenv

DIR_PATH = os.path.dirname(os.path.abspath(__file__))

# Constants
PROJECT_ID = "acca"


# Platforms
class Platform(Enum):
    INSTAGRAM = "instagram"
    NONE = "none"


# Model Types
class ModelType(Enum):
    SDXL = "sdxl"
    WAN22 = "wan2.2"
    FLUX2_DEV = "flux.2 [dev]"
    NONE = "none"


# region Environment Variables
load_dotenv()
FIREBASE_DB_CERT_FN = os.getenv("FIREBASE_DB_CERT_FN")
FIREBASE_DB_CERT_PATH = os.path.join(DIR_PATH, FIREBASE_DB_CERT_FN)
FIREBASE_DB_STORAGE_BUCKET = os.getenv("FIREBASE_DB_STORAGE_BUCKET")
CIVITAI_API_TOKEN = os.getenv("CIVITAI_API_TOKEN")
HF_API_TOKEN = os.getenv("HF_API_TOKEN")
ADVISOR_API_KEY = os.getenv("ADVISOR_API_KEY")
ADVISOR_BASE_URL = os.getenv("ADVISOR_BASE_URL")
RUNPOD_API_KEY = os.getenv("RUNPOD_API_KEY")
EMAIL_SERVER_IN = os.getenv("EMAIL_SERVER_IN")
EMAIL_SERVER_OUT = os.getenv("EMAIL_SERVER_OUT")
EMAIL_USERNAME = os.getenv("EMAIL_USERNAME")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")
# endregion

# Runtime Directories
RESULTS_PATH = os.path.join(DIR_PATH, "results")
CRON_JOB_LOGS_PATH = os.path.join(DIR_PATH, "cron_job_logs")

# OS Platform
IS_LINUX = platform.system() == "Linux"
IS_WINDOWS = platform.system() == "Windows"

# Base Models
BASE_TEXT_MODEL = "openai/gpt-4o"
BASE_VISION_MODEL = "openai/gpt-4o"

# Whitelisted Avatars
WHITELISTED_AVATARS = []

# Request/Prompt/Chat Settings
PLACEHOLDER_REGEX = r"(?<!\{)\{[a-zA-Z0-9_]*}(?!\})"  # Matches simple format placeholders like {name}, {id}, and {}

# Generation Attempts
MAX_CHAT_RETRIES = 0
IMAGE_GENERATION_ATTEMPTS = 0
BASE_IMAGE_ATTEMPTS = 0
FIX_IMAGE_ATTEMPTS = 0

# region Posting Amount
# Feed
INSTAGRAM_MIN_FEED_POSTS_PER_WEEK = 0
INSTAGRAM_MAX_FEED_POSTS_PER_WEEK = 0
INSTAGRAM_MAX_IMAGES_PER_FEED_POST = 0

# Reel
INSTAGRAM_MIN_REEL_POSTS_PER_WEEK = 0
INSTAGRAM_MAX_REEL_POSTS_PER_WEEK = 0

# Story
INSTAGRAM_MIN_STORY_POSTS_PER_DAY = 0
INSTAGRAM_MAX_STORY_POSTS_PER_DAY = 0
# endregion


# Pipeline
PIPELINE_SCHEDULE_TIME = "Sat 18:00"  # UTC weekday time

# region Content Generation
COMFY_UI_VERSION = "0.18.2"  # See https://github.com/comfyanonymous/ComfyUI/releases
COMFY_CLI_VERSION = "1.7.1"  # See https://github.com/Comfy-Org/comfy-cli/releases

COMFY_CUDA_VERSION = "12.6"  # See 'comfy install --help', https://download.pytorch.org/whl
COMFY_ALLOWED_CUDA_VERSIONS = [COMFY_CUDA_VERSION, "12.7", "12.8"]
# See https://docs.runpod.io/api-reference/pods/POST/pods#body-allowed-cuda-versions

COMFY_GPU_TYPE_IDS = ["NVIDIA GeForce RTX 3090", "NVIDIA GeForce RTX 4090", "NVIDIA GeForce RTX 5090"]
# See https://docs.runpod.io/api-reference/pods/POST/pods#body-gpu-type-ids
COMFY_GPU_COUNT = 0
COMFY_NETWORK_VOLUME_ID = ""  # See https://console.runpod.io/user/storage
COMFY_PIPELINE_TEMPLATE_ID = ""  # See https://console.runpod.io/user/templates

# endregion


# region Comfy Models
CHECKPOINTS: dict[str, str] = {}

CLIP: dict[str, str] = {}

CLIP_VISION: dict[str, str] = {}

CONTROLNET: dict[str, str] = {}

DIFFUSION_MODELS: dict[str, str] = {}

IP_ADAPTER: dict[str, str] = {}

LORAS: dict[str, str] = {}

ULTRALYTICS: dict[str, str] = {}

UPSCALER_MODELS: dict[str, str] = {}

VAE: dict[str, str] = {}

TEXT_ENCODERS: dict[str, str] = {}

MODELS: dict[str, dict[str, str]] = {
    "checkpoints": CHECKPOINTS,
    "clip": CLIP,
    "clip_vision": CLIP_VISION,
    "controlnet": CONTROLNET,
    "diffusion_models": DIFFUSION_MODELS,
    "ipadapter": IP_ADAPTER,
    "loras": LORAS,
    "ultralytics": ULTRALYTICS,
    "upscale_models": UPSCALER_MODELS,
    "vae": VAE,
    "text_encoders": TEXT_ENCODERS
}

# endregion


# region Instagram Bot
GRAPH_URL = "https://graph.facebook.com/v25.0"

INSTAGRAM_BOT_SCHEDULE_CONTENT_PLAN_TIME = "Sun 23:00"
INSTAGRAM_BOT_IDLE_SIGNAL_INTERVAL = 0
INSTAGRAM_BOT_MAINTENANCE_START = "04:00"
INSTAGRAM_BOT_MAINTENANCE_DURATION = 0
INSTAGRAM_BOT_MAINTENANCE_TASK_STOP_OFFSET = 0
INSTAGRAM_BOT_TASK_OFFSET = 0


# endregion


# region CLI Helper
class Args:
    RUN_SCRIPT_NAME = "run.py"
    RUN_SCRIPT_PATH = os.path.join(DIR_PATH, RUN_SCRIPT_NAME)
    PIPELINE = "pipeline"
    BOT = "bot"
    START = "start"
    KILL = "kill"
    LIST = "list"
    CONTENT_GENERATION = "gen-content"
    COMFY = "comfy"
    AVATAR = "avatar"
    AGENCY = "agency"
    CREATE = "create"
    SANDBOX = "sandbox"
    INSTALL = "install"


class Flags:
    AVATAR_ID = "--avatar-id"
    DETACHED = "--detached"
    SCHEDULE = "--schedule"
    JUMP_TO_STEP = "--jump-to-step"
    ALL = "--all"
    TEST = "--test"
    INTERACTIVE = "--interactive"
    AVATAR_IDS = "--avatar-ids"
    CONS_ID = "--cons-id"
    POD_ID = "--pod-id"
    THEME = "--theme"
    AVATAR_ROLE = "--avatar-role"
    TARGET_GROUP = "--target-group"
    HINT = "--hint"
    AGENCY_ID = "--agency-id"
    NAME = "--name"
    DOMAIN = "--domain"
    EMAIL_PASSWORD = "--email-password"
    PUBLIC = "--public"
    WORKFLOW = "--workflow"
    MODEL = "--model"


class Cmds:
    @staticmethod
    def pipeline_start(schedule: str = None, jump_to_step: int = 1) -> str:
        cmd = f"{sys.executable} {Args.RUN_SCRIPT_PATH} {Args.PIPELINE}"
        if schedule:
            cmd += f" {Flags.SCHEDULE} {schedule}"
        if jump_to_step > 1:
            cmd += f" {Flags.JUMP_TO_STEP} {jump_to_step}"
        return cmd

    @staticmethod
    def bot_start(avatar_id: str, test: bool = False, detached: bool = False) -> str:
        cmd = f"{sys.executable} {Args.RUN_SCRIPT_PATH} {Args.BOT} {Args.START} {Flags.AVATAR_ID} {avatar_id}"
        if test:
            cmd += f" {Flags.TEST}"
        if detached:
            cmd += f" {Flags.DETACHED}"
        return cmd

    @staticmethod
    def bot_kill(avatar_id: str = None, avatar_ids: list[str] = None, all: bool = False) -> str:
        prefix = f"{sys.executable} {Args.RUN_SCRIPT_PATH} {Args.BOT} {Args.KILL}"

        if all:
            return f"{prefix} {Flags.ALL}"

        if avatar_ids:
            if avatar_id:
                avatar_ids.append(avatar_id)
            return f"{prefix} {Flags.AVATAR_IDS} {','.join(avatar_ids)}"

        return f"{prefix} {Flags.AVATAR_ID} {avatar_id}"

    @staticmethod
    def bot_list() -> str:
        return f"{sys.executable} {Args.RUN_SCRIPT_PATH} {Args.BOT} {Args.LIST}"

    @staticmethod
    def content_generation(cons_id: str) -> str:
        return f"{sys.executable} {Args.RUN_SCRIPT_PATH} {Args.CONTENT_GENERATION} {Flags.CONS_ID} {cons_id}"

    @staticmethod
    def comfy_start() -> str:
        return f"{sys.executable} {Args.RUN_SCRIPT_PATH} {Args.COMFY}"

# endregion
