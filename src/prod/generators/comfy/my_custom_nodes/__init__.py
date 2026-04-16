import filecmp
import os
import shutil

DIR_PATH = os.path.dirname(os.path.abspath(__file__))


def copy(comfy_dst: str):
    for fn in os.listdir(DIR_PATH):
        if fn.startswith("__"):
            continue

        fp = os.path.join(DIR_PATH, fn)
        dst = os.path.join(comfy_dst, fn)

        if os.path.exists(dst) and filecmp.cmp(fp, dst, shallow=False):
            # print(f"Skipped copying {fn}. File already exists.")
            continue

        shutil.copy2(fp, dst)
        print(f"Copied {fn} -> {dst}")
