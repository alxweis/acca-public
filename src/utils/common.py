import base64
import os
import os.path
import random
import shutil
import smtplib
import socket
import string
import time
from dataclasses import asdict, is_dataclass
from datetime import datetime
from email.message import EmailMessage
from typing import Any, TypeVar

import env


def remove_lp(lp: str | list[str]):
    if isinstance(lp, str):
        lp = [lp]

    for p in lp:
        if not os.path.exists(p):
            raise ValueError(f"Path does not exist: {p}")

        parent_dir = os.path.dirname(os.path.abspath(p))

        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.isfile(p):
            os.remove(p)

        while parent_dir and parent_dir != os.path.dirname(parent_dir):
            try:
                os.rmdir(parent_dir)
                parent_dir = os.path.dirname(parent_dir)
            except OSError:
                break


def rename_lp(lp_src: str, lp_dst: str):
    if not os.path.exists(lp_src):
        raise ValueError(f"Source path does not exist: {lp_src}")

    # Store original parent directory for cleanup
    source_parent = os.path.dirname(os.path.abspath(lp_src))

    # Ensure destination directory exists
    dest_dir = os.path.dirname(lp_dst)
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)

    # Use os.replace() for cross-platform compatibility (overwrites if exists)
    os.replace(lp_src, lp_dst)

    # Clean up empty parent directories
    current_dir = source_parent
    while current_dir and current_dir != os.path.dirname(current_dir):
        try:
            os.rmdir(current_dir)
            current_dir = os.path.dirname(current_dir)
        except OSError:
            # Directory not empty or other error - stop cleanup
            break


def copy_lp(lp_src: str, lp_dst: str):
    if not os.path.exists(lp_src):
        raise ValueError(f"Source path does not exist: {lp_src}")

    if os.path.exists(lp_dst):
        remove_lp(lp_dst)

    if os.path.isdir(lp_src):
        shutil.copytree(lp_src, lp_dst)
    elif os.path.isfile(lp_src):
        shutil.copy2(lp_src, lp_dst)


def is_port_in_use(host: str, port: str):
    try:
        with socket.create_connection((host, int(port)), timeout=1):
            return True
    except (ConnectionRefusedError, OSError):
        return False


def check_server_ready(host: str, port: str, timeout: float | None):
    start_time = time.time()
    while timeout is None or time.time() - start_time < timeout:
        if is_port_in_use(host, port):
            return True
        time.sleep(1)
    return False


def clamp(v, v_min, v_max):
    return max(v_min, min(v, v_max))


def generate_ident(length: int, excluded: set[str] = None) -> str:
    if excluded is None:
        excluded = set()

    characters = string.ascii_uppercase + string.digits

    while True:
        z = int(clamp(len(characters) ** length, 1_000, 1_000_000))
        for _ in range(z):
            new_id = ''.join(random.choices(characters, k=length))
            if new_id not in excluded:
                return new_id
        length += 1


def generate_password(length: int, lowercase: bool, uppercase: bool, digits: bool, punctuation: bool) -> str:
    pools = []
    required = []

    if lowercase:
        pools.append(string.ascii_lowercase)
        required.append(random.choice(string.ascii_lowercase))

    if uppercase:
        pools.append(string.ascii_uppercase)
        required.append(random.choice(string.ascii_uppercase))

    if digits:
        pools.append(string.digits)
        required.append(random.choice(string.digits))

    if punctuation:
        pools.append(string.punctuation)
        required.append(random.choice(string.punctuation))

    if not pools:
        return ""

    pool = "".join(pools)

    pwd = required + [random.choice(pool) for _ in range(length - len(required))]
    random.shuffle(pwd)
    return "".join(pwd)


def get_rnd(min_v, max_v) -> float:
    return random.uniform(float(min_v), float(max_v))


T = TypeVar("T")


def to_dict(obj: T) -> dict:
    def convert(value: Any):
        if isinstance(value, datetime):
            return value.isoformat()
        elif is_dataclass(value):
            return {k: convert(v) for k, v in asdict(value).items()}
        elif isinstance(value, dict):
            return {k: convert(v) for k, v in value.items()}
        elif isinstance(value, list):
            return [convert(i) for i in value]
        else:
            return value if value is not None else None  # None -> null in JSON

    def sort_keys(d: Any):
        if isinstance(d, dict):
            return {k: sort_keys(v) for k, v in sorted(d.items())}
        elif isinstance(d, list):
            return [sort_keys(i) for i in d]
        else:
            return d

    result = convert(obj)
    result = sort_keys(result)
    return result


def send_email(email: str, subject: str, text: str, attachment_path: str | None):
    msg = EmailMessage()
    msg["From"] = env.EMAIL_USERNAME
    msg["To"] = email
    msg["Subject"] = subject
    msg.set_content(text)

    if attachment_path:
        with open(attachment_path, "rb") as f:
            msg.add_attachment(
                f.read(),
                maintype="application",
                subtype="octet-stream",
                filename=os.path.basename(attachment_path),
            )

    with smtplib.SMTP(env.EMAIL_SERVER_OUT, 587) as smtp:
        smtp.starttls()
        smtp.login(env.EMAIL_USERNAME, env.EMAIL_PASSWORD)
        smtp.send_message(msg)


def visual_to_base64(visual_lp) -> str:
    with open(visual_lp, "rb") as f:
        return base64.b64encode(f.read()).decode('utf-8')


def get_rand_seed() -> int:
    return random.randint(10 ** 14, 10 ** 15 - 1)


def ordinal_str(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return str(n) + suffix


weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def natlang_count(start: int, end: int, conjunction: str) -> str:
    if end < start:
        return ""
    if start == end:
        return str(start)
    return f"{', '.join(str(i) for i in range(start, end))} {conjunction} {end}"


def natlang_list(ls: list, conjunction: str) -> str:
    if not ls:
        return ""
    if len(ls) == 1:
        return ls[0]
    return ", ".join(ls[:-1]) + f" {conjunction} " + ls[-1]


def crop_str(text: str, max_length: int) -> str:
    if len(text) > max_length:
        half = max_length // 2
        return text[:half] + "[...]" + text[-half:]
    return text


def get_ext(path: str) -> str:
    clean_path = path.split('?')[0].split('#')[0] if path.startswith("http") else path
    return os.path.splitext(clean_path)[1].lower().lstrip(".")