import re
import subprocess
import sys

from env import PROJECT_ID, Platform
from src.db import DB
from src.utils.avatar import get_all_avatars, Avatar

bot_screen_name = lambda avatar_id: "_".join([PROJECT_ID, Platform.INSTAGRAM.value, "bot", avatar_id])


def get_bots() -> list[tuple[str, str]]:
    try:
        result = subprocess.run(["screen", "-ls"], capture_output=True, text=True)
        output = result.stdout.strip()

        if "No Sockets found" in output:
            return []

        bots = []
        for line in output.splitlines():
            match = re.search(fr"\s*(\d+)\.{PROJECT_ID}_{Platform.INSTAGRAM.value}_bot_(.+?)\s+\(.*?\)", line)
            if match:
                pid, avatar_id = match.groups()
                bots.append((avatar_id, pid))

        return bots

    except Exception:
        return []


def list_bots():
    bots = get_bots()
    if not bots:
        print("❌ No running bots found.")
        return

    print("🟢 Active bot sessions:\n")
    for avatar_id, pid in bots:
        print(f"Bot {avatar_id} (PID {pid})")
        print(f"➡️ Attach: screen -r {bot_screen_name(avatar_id)}")
        print(f"🛑 Kill:   screen -S {bot_screen_name(avatar_id)} -X quit\n")


def is_bot_running(avatar_id: str) -> bool:
    return any(aid == avatar_id for aid, _ in get_bots())


def kill_bot(avatar_id: str):
    try:
        subprocess.run(["screen", "-S", bot_screen_name(avatar_id), "-X", "quit"], check=True)
        print(f"🛑 Killed bot {avatar_id}")
    except subprocess.CalledProcessError:
        print(f"⚠️ Failed to kill bot {avatar_id} (not found or already stopped)")


def kill_bots(avatar_ids: list[str]):
    for avatar_id in avatar_ids:
        kill_bot(avatar_id)


def kill_all_bots():
    bots = get_bots()
    if not bots:
        print("No bots to kill.")
        return
    for avatar_id, _ in bots:
        kill_bot(avatar_id)


def bot_run_detached(avatar_id: str, test: bool):
    if is_bot_running(avatar_id):
        print(f"Bot {avatar_id} already running")
        return

    screen_name = bot_screen_name(avatar_id)
    cmd = ["screen", "-dmS", screen_name, sys.executable, "-c",
           f"from src.mktg.instagram.bot import run; run('{avatar_id}', {test})"]
    subprocess.run(cmd, check=True)
    print(f"Started bot {avatar_id} in detached screen session '{screen_name}'")


def bot_run_all_detached():
    db = DB()
    avatars = get_all_avatars(db)
    for avatar in avatars:
        bot_run_detached(avatar.ident(), test=False)


def bot_run_interactive(avatar_id: str):
    print("This will be implemented in the future...")


def upload_content(avatar: Avatar):
    print(f"Uploading content for "
          f"{avatar.first_name.capitalize()} {avatar.last_name.capitalize()} ({avatar.disc})...")

    bot_run_detached(avatar.ident(), test=False)
    print("Bot will soon schedule and upload content...")
