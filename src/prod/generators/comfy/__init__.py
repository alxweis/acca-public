import glob
import io
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid

import tomli
import websocket
from PIL import Image

import src.prod.generators.comfy.my_custom_nodes
from env import CIVITAI_API_TOKEN, HF_API_TOKEN, IS_WINDOWS, COMFY_CLI_VERSION, COMFY_UI_VERSION, MODELS, \
    COMFY_CUDA_VERSION, ModelType
from src.prod import IMAGE_FORMAT, VIDEO_FORMAT
from src.prod.generators.comfy.my_api_workflows import ApiWorkflow, OUTPUT_ID, ApiWorkflows, ApiImageWorkflows, \
    ApiVideoWorkflows
from src.utils.common import check_server_ready, remove_lp
from src.utils.profile import Theme

_DIR_PATH = os.path.dirname(os.path.abspath(__file__))
COMFY_PATH = os.path.join(_DIR_PATH, "ComfyUI")
COMFY_LORAS_PATH = os.path.join(COMFY_PATH, "models", "loras")
COMFY_CUSTOM_NODES_PATH = os.path.join(COMFY_PATH, "custom_nodes")
COMFY_REQUIREMENTS = os.path.join(COMFY_PATH, "requirements.txt")
COMFY_MANAGER_PATH = os.path.join(COMFY_CUSTOM_NODES_PATH, "ComfyUI-Manager")
COMFY_USER_PATH = os.path.join(COMFY_PATH, "user")
COMFY_WORKFLOWS_PATH = os.path.join(COMFY_USER_PATH, "default", "workflows")

LOCAL_HOST = "127.0.0.1"
PUBLIC_HOST = "0.0.0.0"
PORT = "8188"
ADDRESS = f"{LOCAL_HOST}:{PORT}"
OPTIONS = f"--workspace {COMFY_PATH} --skip-prompt"

CLIENT_ID = str(uuid.uuid4())

COMFY_VENV_PATH = os.path.join(COMFY_PATH, ".venv")
COMFY_PYTHON_EXEC = os.path.join(COMFY_VENV_PATH, "Scripts", "python.exe") if IS_WINDOWS else os.path.join(
    COMFY_VENV_PATH, "bin", "python3")
BASE_REQUIREMENTS_PATH = os.path.join(_DIR_PATH, "requirements.txt")
WINDOWS_REQUIREMENTS_PATH = os.path.join(_DIR_PATH, "requirements_win.txt")


def queue_prompt(prompt: dict) -> dict:
    p = {"prompt": prompt, "client_id": CLIENT_ID}
    data = json.dumps(p).encode('utf-8')
    req = urllib.request.Request(f"http://{ADDRESS}/prompt", data=data)
    return json.loads(urllib.request.urlopen(req).read())


def get_history(prompt_id: str) -> dict:
    with urllib.request.urlopen(f"http://{ADDRESS}/history/{prompt_id}") as response:
        return json.loads(response.read())


def get_output_bytes(**query_args) -> bytes:
    fr = query_args.get("frame_rate")
    data = {
        "filename": query_args.get("filename"),
        "subfolder": query_args.get("subfolder"),
        "type": query_args.get("type"),
        "format": query_args.get("format"),
        "frame_rate": str(int(fr)) if fr is not None else None,
        "workflow": query_args.get("workflow"),
        "fullpath": query_args.get("fullpath"),
    }
    data = {k: v for k, v in data.items() if v is not None}
    url_values = urllib.parse.urlencode(data)

    with urllib.request.urlopen(f"http://{ADDRESS}/view?{url_values}") as response:
        output_bytes = response.read()

    if not output_bytes:
        raise RuntimeError("No output_bytes read")

    prefix_fn = os.path.splitext(data["filename"])[0]
    prefix_lp = os.path.join(COMFY_PATH, data["type"], f"{prefix_fn}*")

    lps = []
    for _ in range(10):
        lps = glob.glob(prefix_lp)
        if lps:
            break
        time.sleep(0.1)

    if not lps:
        raise RuntimeError(f"No files found for prefix {prefix_fn}")

    remove_lp(lps)
    return output_bytes


def run_prompt(ws: websocket.WebSocket, prompt: dict) -> bytes:
    prompt_id = queue_prompt(prompt)["prompt_id"]

    while True:
        out = ws.recv()
        if isinstance(out, str):
            message = json.loads(out)
            if message['type'] == 'executing':
                data = message['data']
                if data['node'] is None and data['prompt_id'] == prompt_id:
                    break  # Execution is done
        else:
            # If you want to be able to decode the binary stream for latent previews, here is how you can do it:
            # bytesIO = BytesIO(out[8:])
            # preview_image = Image.open(bytesIO) # This is your preview in PIL image format, store it in a global
            continue  # previews are binary data

    history = get_history(prompt_id)[prompt_id]
    node_output = history['outputs'][OUTPUT_ID]

    if len(node_output) != 1:
        raise ValueError(f"Node output should only have one element: {node_output}")

    key = next(iter(node_output))
    items = node_output[key]

    if len(items) != 1:
        raise ValueError(f"Output should only have one element: {items}")

    item = items[0]

    common_query_args = {
        "filename": item["filename"],
        "subfolder": item["subfolder"],
        "type": item["type"],
    }

    if key == "images":
        return get_output_bytes(**common_query_args)

    if key == "gifs":
        return get_output_bytes(
            **common_query_args,
            format=item["format"],
            frame_rate=item["frame_rate"],
            workflow=item["workflow"],
            fullpath=item["fullpath"]
        )

    raise ValueError(f"Node output has unexpected structure: {node_output}")


def install_comfy_cli(on_sys: bool = False):
    executable = sys.executable if on_sys else COMFY_PYTHON_EXEC
    subprocess.run([executable, "-m", "pip", "install", "-U", f"comfy-cli=={COMFY_CLI_VERSION}"], check=True)


def uninstall_comfy_cli(on_sys: bool = False):
    executable = sys.executable if on_sys else COMFY_PYTHON_EXEC
    subprocess.run([executable, "-m", "pip", "uninstall", "-y", "comfy-cli"], check=True)


def comfy_cli_execute(cmd: str, on_sys: bool = False, background: bool = False,
                      hide_output: bool = False) -> subprocess.Popen | str:
    executable = sys.executable if on_sys else COMFY_PYTHON_EXEC
    comfy_exec = os.path.join(os.path.dirname(executable), "comfy.exe" if IS_WINDOWS else "comfy")

    if not os.path.isfile(comfy_exec):
        raise FileNotFoundError(f"Comfy executable not found at: {comfy_exec}")

    command = f"{comfy_exec} {OPTIONS} {cmd}".split(" ")
    if background:
        return subprocess.Popen(command)
    else:
        p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        output = []
        if p.stdout is None:
            raise RuntimeError("stdout pipe not available")

        for line in p.stdout:
            if not hide_output:
                print(line, end="")  # auto console print
            output.append(line)  # capture

        rc = p.wait()
        out = "".join(output).strip()

        if rc != 0:
            raise RuntimeError(f"Command failed with exit code {rc}\n{out}")

        return out


def get_comfy_cli_version(on_sys: bool = False) -> str | None:
    try:
        return comfy_cli_execute("--version", on_sys=on_sys, hide_output=True).strip()
    except (FileNotFoundError, RuntimeError):
        return None


def install():
    # Install ComfyUI
    if not os.path.exists(COMFY_PATH):
        # Install/Update ComfyCLI on system
        sys_comfy_cli_version = get_comfy_cli_version(on_sys=True)
        if sys_comfy_cli_version != COMFY_CLI_VERSION:
            if sys_comfy_cli_version is not None:
                print(f"Updating ComfyCLI... ({sys_comfy_cli_version} -> {COMFY_CLI_VERSION})")
            install_comfy_cli(on_sys=True)

        # Install ComfyUI via system
        print("Installing ComfyUI...")
        comfy_cli_execute(
            f"install --url https://github.com/Comfy-Org/ComfyUI.git --version {COMFY_UI_VERSION} "
            f"--restore --no-skip-manager --no-skip-torch-or-directml --no-skip-requirement "
            f"--nvidia --cuda-version {COMFY_CUDA_VERSION} --fast-deps",
            on_sys=True)

        # Uninstall ComfyCLI on system
        uninstall_comfy_cli(on_sys=True)

    # Install/Update ComfyCLI
    comfy_cli_version = get_comfy_cli_version()
    if comfy_cli_version != COMFY_CLI_VERSION:
        if comfy_cli_version is not None:
            print(f"Updating ComfyCLI... ({comfy_cli_version} -> {COMFY_CLI_VERSION})")
        install_comfy_cli()

    # Update ComfyUI
    with open(os.path.join(COMFY_PATH, "pyproject.toml"), "rb") as f:
        comfy_ui_data = tomli.load(f)
        comfy_ui_version = comfy_ui_data["project"]["version"]
    if comfy_ui_version != COMFY_UI_VERSION:
        print(f"Updating ComfyUI... ({comfy_ui_version} -> {COMFY_UI_VERSION})")
        subprocess.run(["git", "-C", COMFY_PATH, "fetch", "--all", "--tags"], check=True)
        subprocess.run(["git", "-C", COMFY_PATH, "checkout", f"v{COMFY_UI_VERSION}"], check=True)
        subprocess.run([COMFY_PYTHON_EXEC, "-m", "pip", "install", "-r", COMFY_REQUIREMENTS], check=True)

    # Update CUDA
    try:
        cuda_version = subprocess.run(
            [COMFY_PYTHON_EXEC, "-c", "import torch; print(torch.version.cuda)"],
            check=True,
            capture_output=True,
            text=True
        ).stdout.strip()
    except subprocess.CalledProcessError:
        cuda_version = None

    if not cuda_version or cuda_version != COMFY_CUDA_VERSION:
        print(f"Updating CUDA... ({cuda_version} -> {COMFY_CUDA_VERSION})")
        subprocess.run(
            [
                COMFY_PYTHON_EXEC, "-m", "pip", "install", "--force-reinstall",
                "torch", "torchvision", "torchaudio", "xformers",
                "--index-url",
                f"https://download.pytorch.org/whl/cu{COMFY_CUDA_VERSION.replace('.', '')}"
            ],
            check=True
        )

    # Install additional requirements
    subprocess.run([COMFY_PYTHON_EXEC, "-m", "pip", "install", "-r", BASE_REQUIREMENTS_PATH])
    if IS_WINDOWS:
        subprocess.run([COMFY_PYTHON_EXEC, "-m", "pip", "install", "-r", WINDOWS_REQUIREMENTS_PATH])

    # Update my custom nodes
    my_custom_nodes.copy(COMFY_CUSTOM_NODES_PATH)


def launch_simple(public: bool):
    comfy_cli_execute(f"launch -- --listen {PUBLIC_HOST if public else LOCAL_HOST} --port {int(PORT) + 1}")


class ComfySession:
    def __enter__(self):
        print("Launching server...")
        self.process = comfy_cli_execute(f"launch -- --listen {LOCAL_HOST} --port {PORT}",
                                         background=True)

        if check_server_ready(LOCAL_HOST, PORT, None):
            print("Server is ready!")
            print("Creating websocket...")
            self.ws = websocket.WebSocket()
            self.ws.connect(f"ws://{ADDRESS}/ws?clientId={CLIENT_ID}")
            return self.ws

    def __exit__(self, exc_type, exc_val, exc_tb):
        print("Cleaning up...")
        self.ws.close()
        self.process.terminate()
        try:
            self.process.wait(timeout=5)  # Wait for the process to exit
        except subprocess.TimeoutExpired:
            self.process.kill()  # Force termination if it takes too long
            print("Server was forcefully terminated!")
        else:
            print("Server shut down cleanly!")


def launch():
    return ComfySession()


def run(ws: websocket.WebSocket, prompt: dict, lp_output: str):
    ext = os.path.splitext(lp_output)[1].lstrip(".").lower()
    if ext not in (IMAGE_FORMAT, VIDEO_FORMAT):
        raise ValueError("Unsupported output format")

    print("Running workflow...")
    output_bytes = run_prompt(ws, prompt)

    os.makedirs(os.path.dirname(lp_output), exist_ok=True)

    if ext == IMAGE_FORMAT:
        Image.open(io.BytesIO(output_bytes)).save(lp_output)
    else:
        with open(lp_output, "wb") as f:
            f.write(output_bytes)
    print(f"Saved output at {lp_output}!")


def install_deps(lp_wf: str):
    print("Downloading missing nodes...")
    comfy_cli_execute(f"node install-deps --workflow {lp_wf}")


def download_model(model_dir: str, fp: str, url: str):
    lp = fp.replace("/", os.sep)
    filedir = os.path.dirname(lp)
    filename = os.path.basename(lp)
    relative_path = os.path.join("models", model_dir, filedir)
    fp = os.path.join(COMFY_PATH, relative_path, filename)
    if not os.path.exists(fp):
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        comfy_cli_execute(
            f"model download --url {url} --relative-path {relative_path} --filename {filename} "
            f"--set-civitai-api-token {CIVITAI_API_TOKEN} --set-hf-api-token {HF_API_TOKEN}")
    else:
        print(f"Skipped downloading {fp}. File already exists.")


def download_models(lp_api_wf: str):
    print("Downloading missing models...")

    with open(lp_api_wf, "r", encoding="utf-8") as f:
        workflow_str = f.read()

        for model_dir, models in MODELS.items():
            for fp, url in models.items():
                if fp in workflow_str or fp.replace("/", r"\\") in workflow_str:
                    download_model(model_dir, fp, url)


def workflow_install(wf_name: str):
    wf_name = wf_name if wf_name.endswith(".json") else f"{wf_name}.json"
    workflow_fp = os.path.join(COMFY_WORKFLOWS_PATH, wf_name)
    install_deps(workflow_fp)
    download_models(workflow_fp)


def model_install(model_name: str):
    model_names = model_name.split(",")
    for model_dir, models in MODELS.items():
        if model_name == model_dir:
            for mn, url in models.items():
                download_model(model_dir, mn, url)
        else:
            for mn in model_names:
                url = models.get(mn)
                if url:
                    download_model(model_dir, mn, url)


# region Anime Image v1.2
anime_image_base_v12 = None

anime_image_size_v12 = None

anime_image_fix_v12 = None

anime_image_post_v12 = None

anime_image_v12 = None
# endregion


# region Anime Video v1.0
anime_video_base_v10 = None

anime_video_audio_v10 = None

anime_video_size_v10 = None

anime_video_post_v10 = None

anime_video_v10 = None
# endregion


theme_to_api_wfs = {
    Theme.ANIME: None,
    Theme.REALISTIC: None
}
