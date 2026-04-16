import hashlib
import signal
import subprocess
import sys

from env import PROJECT_ID
from src.db import DB
from src.utils.avatar import Avatar, load_avatar
from src.utils.common import generate_password

IMAGE_NAME = f"{PROJECT_ID}_sandbox"


def check_docker():
    try:
        subprocess.run(["docker", "--version"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        print("❌ Docker not found. Please install Docker and try again.")
        sys.exit(1)


def build_image():
    print("🛠️ Building Docker image...")
    subprocess.run([
        "docker", "build",
        "-t", IMAGE_NAME,
        "-f", "src/sandbox/Dockerfile",
        "src/sandbox"
    ], check=True)
    print("✅ Build complete.")


def start_container(avatar: Avatar):
    db = DB()

    # Load credentials
    creds = avatar.get_credentials(db)
    if not creds:
        raise ValueError("Credentials cannot be None or empty")

    vnc_password = generate_password(10, lowercase=True, uppercase=True, digits=True, punctuation=False)

    env_vars = {
        "VNC_PASSWORD": vnc_password,
        "HTTP_PROXY": creds.proxy.http,
        "HTTPS_PROXY": creds.proxy.https,
        "NO_PROXY": "",
    }

    container_name = f"{IMAGE_NAME}_{avatar.ident()}"

    # Dynamically assign VNC port to avoid collisions
    h = int(hashlib.sha256(avatar.ident().encode()).hexdigest(), 16)
    port = 5900 + (h % 1000)

    # Stop old container if exists
    subprocess.run(["docker", "rm", "-f", container_name],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    cmd = [
        "docker", "run",
        "--name", container_name,
        "-p", f"{port}:5900",
    ]

    for k, v in env_vars.items():
        if v:
            cmd += ["-e", f"{k}={v}"]

    cmd.append(IMAGE_NAME)

    print(f"\n🧩 Starting sandbox container: {container_name}")
    print(f"🔑 VNC Password: {vnc_password}")
    print(f"💻 Connect with:  vncviewer localhost:{port}\n")

    # Start container in foreground
    proc = subprocess.Popen(cmd)

    def handle_exit(sig, frame):
        print("\n🛑 Stopping sandbox...")
        subprocess.run(["docker", "stop", container_name],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["docker", "rm", container_name],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("✅ Sandbox stopped.")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_exit)

    proc.wait()


def run(avatar_id: str):
    check_docker()
    build_image()
    avatar = load_avatar(avatar_id)
    start_container(avatar)
