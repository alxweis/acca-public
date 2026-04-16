import os
import random
import time
import traceback
import webbrowser
from collections import Counter
from typing import cast

import websocket

import env
from env import RUNPOD_API_KEY, Args, Flags, PROJECT_ID, COMFY_GPU_COUNT, COMFY_GPU_TYPE_IDS, COMFY_PIPELINE_TEMPLATE_ID, \
    COMFY_NETWORK_VOLUME_ID, FIREBASE_DB_CERT_FN, COMFY_ALLOWED_CUDA_VERSIONS
from src.db import DB
from src.mgmt import load_content_plan, Image, Video, ContentErrorLevel, FixArea
from src.mgmt.head import Advisor
from src.prod import IMAGE_FORMAT, VIDEO_FORMAT
from src.prod.generators import comfy
from src.prod.generators.comfy import COMFY_LORAS_PATH
from src.prod.generators.comfy.my_api_workflows import ApiWorkflow
from src.prod.runpod import RunpodAPI, ExitMessage
from src.utils.avatar import get_all_avatars, Avatar
from src.utils.common import remove_lp
from src.utils.time import NextWeek, format_seconds, now_utc


def _get_lp(
        avatar: Avatar,
        cons_id: str,
        prod_id: str,
        kind: str,
        index: int,
        fmt: str,
        info: str | None = None,
):
    if info is not None and not info:
        raise ValueError("info must not be empty")

    suffix = f"-{info}" if info else ""
    filename = f"{kind}_{index}{suffix}.{fmt}"
    return DB.lp(avatar.cp_content_item(cons_id, prod_id, filename))


def get_image_lp(avatar: Avatar, cons_id: str, prod_id: str, index: int):
    return _get_lp(avatar, cons_id, prod_id, "image", index, IMAGE_FORMAT)


def get_image_tmp_lp(avatar: Avatar, cons_id: str, prod_id: str, index: int, info: str):
    return _get_lp(avatar, cons_id, prod_id, "image", index, IMAGE_FORMAT, info)


def get_video_lp(avatar: Avatar, cons_id: str, prod_id: str, index: int):
    return _get_lp(avatar, cons_id, prod_id, "video", index, VIDEO_FORMAT)


def get_video_tmp_lp(avatar: Avatar, cons_id: str, prod_id: str, index: int, info: str):
    return _get_lp(avatar, cons_id, prod_id, "video", index, VIDEO_FORMAT, info)


def try_create_pod(runpod_api: RunpodAPI, next_week: NextWeek) -> str:
    max_pod_create_attempts = 10
    workspace_path = "/workspace"

    docker_start_cmd = [
        "bash",
        "-c",
        f"set -e; \
        if [ ! -d \"{workspace_path}/.git\" ]; then \
            git clone <private> \"{workspace_path}\"; \
        else \
            git -C \"{workspace_path}\" pull; \
        fi; \
        if [ ! -d \"{workspace_path}/venv\" ]; then \
            python3 -m venv \"{workspace_path}/venv\"; \
        fi; \
        echo \"$ENV_BASE64\" | base64 -d > \"{workspace_path}/.env\"; \
        echo \"$SERVICE_ACCOUNT_KEY_BASE64\" | base64 -d > \"{workspace_path}/{FIREBASE_DB_CERT_FN}\"; \
        \"{workspace_path}/venv/bin/pip\" install -r \"{workspace_path}/requirements.txt\"; \
        \"{workspace_path}/venv/bin/python3\" \"{workspace_path}/{Args.RUN_SCRIPT_NAME}\" {Args.CONTENT_GENERATION} {Flags.CONS_ID} {next_week.ident} {Flags.POD_ID} $RUNPOD_POD_ID"
    ]

    for attempt in range(max_pod_create_attempts):
        try:
            pod = runpod_api.create_pod(
                allowed_cuda_versions=COMFY_ALLOWED_CUDA_VERSIONS,
                docker_start_cmd=docker_start_cmd,
                gpu_count=COMFY_GPU_COUNT,
                gpu_type_ids=COMFY_GPU_TYPE_IDS,
                name="_".join([PROJECT_ID, next_week.ident]),
                network_volume_id=COMFY_NETWORK_VOLUME_ID,
                template_id=COMFY_PIPELINE_TEMPLATE_ID,
                workspace_path=workspace_path
            )
            print(f"Pod data:\n{pod}\n")
            pod_id = pod["id"]
            pod_gpu_count = pod["gpuCount"]
            pod_gpu_type = pod["machine"]["gpuTypeId"]
            pod_cost_per_hr = pod["costPerHr"]
            print(f"Created pod ({pod_id}) with {pod_gpu_count}x '{pod_gpu_type}' at {pod_cost_per_hr}$/hr...")
            webbrowser.open(f"https://console.runpod.io/pods?id={pod_id}")
            return pod_id
        except Exception as e:
            delay = min(30 * 2 ** (attempt - 1), 60 * 60)  # 30s, 60s, 120s, ... max 3600s
            if "no longer any instances available" in str(e).lower():
                print(f"None of GPU preferences are currently available!")
            else:
                print(f"Error while creating pod: {e}")
            print(f"Waiting {format_seconds(delay)} and trying again...")
            time.sleep(delay + random.uniform(0, 5))
    raise RuntimeError(f"Pod creation failed after {max_pod_create_attempts} attempts.")


def generate_content(db: DB, next_week: NextWeek, remotely: bool):
    print("Generate content for all avatars...")

    if not remotely:
        run_content_generation(next_week.ident, None, db)
        return

    pod_id = None
    runpod_api = RunpodAPI(token=RUNPOD_API_KEY)

    try:
        pod_id = try_create_pod(runpod_api, next_week)
        start_dt = now_utc()
        print(f"Pod ({pod_id}) is running content generation remotely...")

        exit_message = ExitMessage.from_dict(db.receive_notification(channel=pod_id))  # Blocking
        duration = (now_utc() - start_dt).total_seconds()

        if exit_message.code == 0:
            print(f"Pod ({pod_id}) finished after {format_seconds(duration)}")
        elif exit_message.code == 1:
            raise RuntimeError(f"Pod ({pod_id}) failed after {format_seconds(duration)}:\n{exit_message.content}")
        else:
            raise ValueError(f"Unknown exit message code {exit_message.code}")

    except Exception as e:
        raise RuntimeError(f"Error during pod execution: {e}")
    finally:
        if pod_id:
            try:
                runpod_api.stop_pod(pod_id)
                print(f"Stopped pod ({pod_id})!")
                runpod_api.delete_pod(pod_id)
                print(f"Deleted pod ({pod_id})!")
            except Exception as e:
                print(f"Error stopping/deleting pod ({pod_id}): {e}")


def run_wf(ws: websocket.WebSocket, api_wf: ApiWorkflow, visual: Image | Video, lp_input: str | None, lp_output: str,
           remove_lp_input: bool = True, loras: dict[str, float] | None = None):
    all_loras = dict(Counter(visual.loras) + Counter(loras or {}))
    if isinstance(visual, Image):
        prompt = api_wf.serialize(
            width=visual.width,
            height=visual.height,
            positive_prompt=visual.positive_prompt,
            negative_prompt=visual.negative_prompt,
            loras=all_loras,
            lp_input=lp_input
        )
    elif isinstance(visual, Video):
        prompt = api_wf.serialize(
            width=visual.width,
            height=visual.height,
            hook_pp=visual.hook_part.positive_prompt,
            hook_np=visual.hook_part.negative_prompt,
            main_pp=visual.main_part.positive_prompt,
            main_np=visual.main_part.negative_prompt,
            end_pp=visual.end_part.positive_prompt,
            end_np=visual.end_part.negative_prompt,
            loras=all_loras,
            lp_input=lp_input
        )
    else:
        raise TypeError(f"Unsupported visual type: {type(visual).__name__}")

    comfy.run(ws, prompt, lp_output)

    if lp_input and remove_lp_input:
        remove_lp(lp_input)


def image_generation(ws: websocket.WebSocket, db: DB, avatar: Avatar, advisor: Advisor, cons_id: str,
                     image_content: dict[str, list[Image]]):
    print("Listing image contents...")
    for prod_id, images in image_content.items():
        print(f"{prod_id}:")
        for index, image in enumerate(images):
            print(f"    {index}: {image.positive_prompt}")

    api_wfs = avatar.get_api_wfs(db).image
    base_wf = api_wfs.base_wf
    size_wf = api_wfs.size_wf
    fix_wf = api_wfs.fix_wf
    post_wf = api_wfs.post_wf

    print(f"Using BASE workflow '{base_wf.filename}'...")
    base_wf.install()
    print(f"Using SIZE workflow '{size_wf.filename}'...")
    size_wf.install()
    print(f"Using FIX workflow '{fix_wf.filename}'...")
    fix_wf.install()
    print(f"Using POST workflow '{post_wf.filename}'...")
    post_wf.install()

    print("Starting image generation process...")
    for prod_id, images in image_content.items():
        for index, image in enumerate(images):
            lp_final_image = get_image_lp(avatar, cons_id, prod_id, index)
            print(f"Generating '{lp_final_image}'...")
            generation_attempt = 0
            platform = env.Platform.INSTAGRAM

            while True:
                generation_attempt += 1

                # file_path = DB.lp(avatar.cp_content_item(
                #     cons_id=content_plan.cons_id,
                #     prod_id=ident,
                #     content_item_fn=f"info_{i}.txt"))
                # os.makedirs(os.path.dirname(file_path), exist_ok=True)
                # with open(file_path, 'w') as f:
                #     f.write(f"Positive Prompt: {image.positive_prompt}\n")
                #     f.write(f"Negative Prompt: {image.negative_prompt}\n")

                # region Generate base_image_lps
                base_image_lps: list[str] = []
                for base_attempt in range(env.BASE_IMAGE_ATTEMPTS):
                    lp_base_image = get_image_tmp_lp(avatar, cons_id, prod_id, index, f"base{base_attempt}")

                    loras = {}
                    if image.is_portrait:
                        cp_looks_lora = avatar.cp_looks_lora()
                        fn_looks_lora = avatar.get_looks_lora_fn()
                        lp_looks_lora = os.path.join(COMFY_LORAS_PATH, fn_looks_lora)
                        if not os.path.isfile(lp_looks_lora):
                            download_lp = db.download_item(cp_looks_lora, lp_looks_lora)
                            if lp_looks_lora != download_lp:
                                raise FileNotFoundError(f"Could not download looks lora from {cp_looks_lora} to "
                                                        f"{lp_looks_lora} (instead to {download_lp})")
                        loras[fn_looks_lora] = 1.0

                    run_wf(ws=ws, api_wf=base_wf, visual=image, loras=loras, lp_input=None, lp_output=lp_base_image)
                    base_image_lps.append(lp_base_image)
                # endregion

                # region Choose best lp_base_image from base_image_lps
                lp_base_image, _ = advisor.select_best_visual(visual_lps=base_image_lps, context_visual=image)
                [remove_lp(lp) for lp in base_image_lps if lp != lp_base_image]
                # endregion

                # region Upscale & Resize lp_base_image to lp_size_image
                lp_size_image = get_image_tmp_lp(avatar, cons_id, prod_id, index, "size")
                run_wf(ws=ws, api_wf=size_wf, visual=image, lp_input=lp_base_image, lp_output=lp_size_image)
                # endregion

                # region Sport errors in lp_size_image
                error_level, fix_areas, _ = advisor.identify_errors(visual_lp=lp_size_image,
                                                                    context_visual=image,
                                                                    platforms=[platform])
                if error_level == ContentErrorLevel.NEGLIGIBLE and not fix_areas:
                    run_wf(ws=ws, api_wf=post_wf, visual=image, lp_input=lp_size_image, lp_output=lp_final_image)
                    if not db.upload_item(lp_final_image, remove_lp=True):
                        print(f"Failed to upload {lp_final_image}")
                    break
                # endregion

                # region Fix lp_size_image to lp_fix_image
                # if not fix_areas or (fix_areas and error_level not in [ContentErrorLevel.MINOR,
                #                                                        ContentErrorLevel.MAJOR]):
                #     raise ValueError(f"{error_level} and image_fix={bool(fix_areas)} "
                #                      f"is invalid!")

                if error_level == ContentErrorLevel.MINOR:
                    # region Generate fix_image_lps
                    fix_areas = cast(list[FixArea], fix_areas)
                    fix_image_lps: list[str] = [lp_size_image]

                    for fix_attempt in range(env.FIX_IMAGE_ATTEMPTS):
                        for area_index, area in enumerate(fix_areas):

                            # region Input and output image local path
                            if area_index == len(fix_areas) - 1:
                                lp_fix_image = get_image_tmp_lp(avatar, cons_id, prod_id, index, f"fix{fix_attempt}")
                            else:
                                lp_fix_image = get_image_tmp_lp(avatar, cons_id, prod_id, index,
                                                                f"fix{fix_attempt}_{area_index}")

                            if area_index == 0:
                                lp_fix_input_image = lp_size_image
                            else:
                                lp_fix_input_image = lp_fix_image
                            # endregion

                            run_wf(ws=ws, api_wf=fix_wf, visual=image, lp_input=lp_fix_input_image,
                                   lp_output=lp_fix_image)
                            fix_image_lps.append(lp_fix_image)
                    # endregion

                    # region Choose best lp_fix_image from fix_image_lps
                    lp_fix_image, _ = advisor.select_best_visual(visual_lps=fix_image_lps, context_visual=image)
                    [remove_lp(lp) for lp in fix_image_lps if lp != lp_fix_image]
                    # endregion

                    if lp_fix_image == lp_size_image:
                        # Restart, because pre-fix image is better than fixed image
                        # => fix failed
                        # => error level was not 'minor', but in fact 'major'
                        # => same treatment as if error level is 'major'
                        # => refine prompt to minor fix areas
                        if generation_attempt < env.IMAGE_GENERATION_ATTEMPTS:
                            image, _ = advisor.refine_image(image_lp=lp_fix_image, context_image=image,
                                                            fix_areas=fix_areas)
                            remove_lp(lp_fix_image)
                            continue
                        raise RuntimeError(f"Failed generating image after {generation_attempt} attempts")
                    else:
                        # Upload lp_fix_image
                        run_wf(ws=ws, api_wf=post_wf, visual=image, lp_input=lp_fix_image, lp_output=lp_final_image)
                        if not db.upload_item(lp_final_image, remove_lp=True):
                            print(f"Failed to upload {lp_final_image}")
                        break
                    # endregion

                elif error_level == ContentErrorLevel.MAJOR:
                    # Restart, because image has unfixable 'major' errors
                    if generation_attempt < env.IMAGE_GENERATION_ATTEMPTS:
                        # => refine prompt to major fix areas
                        image, _ = advisor.refine_image(image_lp=lp_size_image, context_image=image,
                                                        fix_areas=fix_areas)
                        remove_lp(lp_size_image)
                        continue
                    raise RuntimeError(f"Failed generating image after {generation_attempt} attempts")

                raise RuntimeError(f"unknown error_level: {error_level}")

                # endregion

    print("Image generation completed!")


def video_generation(ws: websocket.WebSocket, db: DB, avatar: Avatar, advisor: Advisor, cons_id: str,
                     video_content: dict[str, list[Video]]):
    print("Listing video contents...")
    for prod_id, videos in video_content.items():
        print(f"{prod_id}:")
        for index, video in enumerate(videos):
            print(f"    {index}: Hook: {video.hook_part.positive_prompt},\n"
                  f"Main: {video.main_part.positive_prompt},\n"
                  f"End: {video.end_part.positive_prompt}")

    api_wfs = avatar.get_api_wfs(db).video
    base_wf = api_wfs.base_wf
    audio_wf = api_wfs.audio_wf
    size_wf = api_wfs.size_wf
    post_wf = api_wfs.post_wf

    print(f"Using BASE workflow '{base_wf.filename}'...")
    base_wf.install()
    if audio_wf:
        print(f"Using AUDIO workflow '{audio_wf.filename}'...")
        audio_wf.install()
    print(f"Using SIZE workflow '{size_wf.filename}'...")
    size_wf.install()
    if post_wf:
        print(f"Using POST workflow '{post_wf.filename}'...")
        post_wf.install()

    print("Starting video generation process...")
    for prod_id, videos in video_content.items():
        for index, video in enumerate(videos):
            cp_base_image = DB.cp(get_image_lp(avatar, cons_id, prod_id, index))
            lp_base_image = db.download_item(cp_base_image)
            if not lp_base_image:
                raise f"Could not download video base image from {cp_base_image}"
            lp_final_video = get_video_lp(avatar, cons_id, prod_id, index)
            print(f"Generating '{lp_final_video}'...")

            lp_base_video = get_video_tmp_lp(avatar, cons_id, prod_id, index, "base")
            run_wf(ws=ws, api_wf=base_wf, visual=video, lp_input=lp_base_image, lp_output=lp_base_video)

            lp_audio_video = lp_base_video
            if video.speech_text and audio_wf:
                lp_audio_video = get_video_tmp_lp(avatar, cons_id, prod_id, index, "audio")
                run_wf(ws=ws, api_wf=audio_wf, visual=video, lp_input=lp_base_video, lp_output=lp_audio_video)

            lp_size_video = get_video_tmp_lp(avatar, cons_id, prod_id, index, "size") if post_wf else lp_final_video
            run_wf(ws=ws, api_wf=size_wf, visual=video, lp_input=lp_audio_video, lp_output=lp_size_video)

            if post_wf:
                run_wf(ws=ws, api_wf=post_wf, visual=video, lp_input=lp_size_video, lp_output=lp_final_video)

            if not db.upload_item(lp_final_video, remove_lp=True):
                print(f"Failed to upload {lp_final_video}")

    print("Video generation completed!")


# This function runs in a pod at Runpod (see https://console.runpod.io/)
def run_content_generation(cons_id: str, pod_id: str | None, db: DB | None):
    if not db:
        db = DB()
    avatars = get_all_avatars(db)

    try:
        print(f"Generating content for consultation ID {cons_id}...")
        comfy.install()

        with comfy.launch() as ws:
            for avatar in avatars:
                # region Load content plan
                cp_content_plan = avatar.cp_content_plan(cons_id)
                lp_content_plan = db.download_item(cp_content_plan)
                if not lp_content_plan:
                    raise FileNotFoundError(f"Could not download content plan from {cp_content_plan}")

                content_plan = load_content_plan(lp_content_plan)

                image_content: dict[str, list[Image]] = {}
                video_content: dict[str, list[Video]] = {}
                # endregion

                # region Extract image and video content from content plan
                for post in content_plan.instagram_feed_posts:
                    image_content[post.ident] = post.images

                for post in content_plan.instagram_reel_posts:
                    image_content[post.ident] = [post.video.start_image]
                    video_content[post.ident] = [post.video]

                for _, weekday_posts in content_plan.instagram_story_posts.items():
                    for post in weekday_posts:
                        if isinstance(post.visual, Image):
                            image_content[post.ident] = [post.visual]
                        elif isinstance(post.visual, Video):
                            image_content[post.ident] = [post.visual.start_image]
                            video_content[post.ident] = [post.visual]
                # endregion

                advisor = Advisor(db, avatar.ident())

                image_generation(ws=ws, db=db, avatar=avatar, advisor=advisor, cons_id=content_plan.cons_id,
                                 image_content=image_content)

                video_generation(ws=ws, db=db, avatar=avatar, advisor=advisor, cons_id=content_plan.cons_id,
                                 video_content=video_content)

                if pod_id:
                    db.send_notification(channel=pod_id, message=ExitMessage(code=0, content="success").to_dict())
    except Exception as e:
        error_details = traceback.format_exc()
        print(error_details)
        if pod_id:
            db.send_notification(channel=pod_id, message=ExitMessage(code=1, content=error_details).to_dict())
    finally:
        try:
            for avatar in avatars:
                lp_cons_id = DB.lp(avatar.cp_cons_id(cons_id))
                if os.path.exists(lp_cons_id):
                    remove_lp(lp_cons_id)
        except Exception as e:
            print(f"Error removing local path: {e}")


def run_comfy(public: bool):
    comfy.install()
    comfy.launch_simple(public)
