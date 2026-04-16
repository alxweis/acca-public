import argparse
import os.path
import threading
import traceback

from crontab import CronTab

from env import IS_LINUX, CRON_JOB_LOGS_PATH, DIR_PATH, Args, Flags, Cmds, PIPELINE_SCHEDULE_TIME, PROJECT_ID
from src import sandbox
from src.db import DB
from src.mgmt import create_profile
from src.mgmt.head import create_content_plan
from src.mktg.head import upload_content, kill_bots, kill_all_bots, list_bots, bot_run_detached, bot_run_all_detached, \
    bot_run_interactive
from src.mktg.instagram import bot
from src.prod.generators import comfy
from src.prod.head import generate_content, run_content_generation, run_comfy
from src.utils.agency import create_agency
from src.utils.avatar import get_all_avatars, create_avatar
from src.utils.profile import Theme, Role, TargetGroup
from src.utils.time import weekday_time_str_to_dt, get_next_week


def schedule_pipeline(schedule: str, jump_to_step: int = 1):
    if not IS_LINUX:
        raise RuntimeError("Scheduling the pipeline is only supported on Linux!")

    schedule_dt = weekday_time_str_to_dt(schedule, next_date=True)

    cron_job_id = "_".join([PROJECT_ID, "pipeline"])
    logfile = os.path.join(DIR_PATH, CRON_JOB_LOGS_PATH, f"{cron_job_id}.log")
    os.makedirs(os.path.dirname(logfile), exist_ok=True)
    open(logfile, "w").close()
    cron_job_cmd = f"{Cmds.pipeline_start(schedule=None, jump_to_step=jump_to_step)} >> {logfile} 2>&1"

    cron = CronTab(user=True)

    # Remove all existing pipeline jobs
    for job in cron:
        if job.command == cron_job_cmd and job.comment == cron_job_id:
            cron.remove(job)

    # Add new job at the specified schedule
    job = cron.new(command=cron_job_cmd, comment=cron_job_id)
    job.setall(f"{schedule_dt.minute} {schedule_dt.hour} * * {schedule_dt.weekday() + 1}")

    cron.write()
    print(f"Schedule pipeline to run every {schedule_dt.strftime('%A')} at {schedule_dt.strftime('%H:%M')} UTC!\n"
          f"Next run is at {schedule_dt.strftime('%d.%m.%Y %H:%M:%S')}")


def run_pipeline(jump_to_step: int = 1):
    print("Start!")

    db = DB()
    avatars = get_all_avatars(db)
    next_week = get_next_week()

    print(f"Pipeline start for week {next_week.ident} "
          f"({next_week.monday.strftime('%m/%d/%y')} to {next_week.sunday.strftime('%m/%d/%y')})")

    # Generate content plan on VM
    step = 1
    if jump_to_step <= step:
        threads = []
        for avatar in avatars:
            t = threading.Thread(target=create_content_plan, args=(db, avatar, next_week))
            t.start()
            threads.append(t)

        for t in threads:
            t.join()

    # Generate content in one rush
    step += 1
    if jump_to_step <= step:
        generate_content(db, next_week, remotely=True)

    # Making sure bots are running on VM
    step += 1
    if jump_to_step <= step:
        for avatar in avatars:
            upload_content(avatar)

    print("Finish!")


def create_agency_from_args(name: str, domain: str, email_password: str):
    db = DB()
    create_agency(db, name, domain, email_password)


def create_avatar_from_args(theme_str: str, avatar_role_str: str, target_group_str: str, hint: str, agency_id: str):
    theme = Theme(theme_str)
    avatar_role = Role(avatar_role_str)
    target_group = TargetGroup(target_group_str)
    profile = create_profile(theme, avatar_role, target_group, hint)
    db = DB()
    create_avatar(db, profile, agency_id)


def main():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command")
    subparsers.required = True  # main command required

    # pipeline command
    pipeline_parser = subparsers.add_parser(
        Args.PIPELINE, help="Start pipeline to plan, create, and upload content"
    )
    pipeline_parser.add_argument(
        Flags.SCHEDULE, type=str, nargs="?", const=PIPELINE_SCHEDULE_TIME,
        help=f"Schedule in the format 'Day HH:MM' (e.g. 'Sat 20:30' to auto-run every Saturday at 8:30 PM UTC). "
             f"If no value provided, using '{PIPELINE_SCHEDULE_TIME}'."
    )
    pipeline_parser.add_argument(
        Flags.JUMP_TO_STEP, type=int, nargs="?", const=1,
        help="Jump directly to another step >1 and skip the previous ones. Default value is 1. Range is [1,2,3]"
    )

    # bot command
    bot_parser = subparsers.add_parser(Args.BOT, help="Perform actions on bots")
    bot_sub = bot_parser.add_subparsers(dest="action")
    bot_sub.required = True  # bot action required

    # bot start
    start_parser = bot_sub.add_parser(Args.START, help="Start a bot")
    start_parser.add_argument(Flags.AVATAR_ID, type=str, help="Avatar ID")
    start_parser.add_argument(Flags.DETACHED, action="store_true", help="Run detached")
    start_parser.add_argument(Flags.ALL, action="store_true", help="Run all bots")
    start_parser.add_argument(Flags.TEST, action="store_true", help="Run test")
    start_parser.add_argument(Flags.INTERACTIVE, action="store_true", help="Run interactive")

    # bot kill
    kill_parser = bot_sub.add_parser(Args.KILL, help="Kill bots")
    mx = kill_parser.add_mutually_exclusive_group(required=True)
    mx.add_argument(Flags.AVATAR_ID, type=str, help="Single avatar ID")
    mx.add_argument(Flags.AVATAR_IDS, type=lambda s: [x.strip() for x in s.split(",") if x.strip()],
                    help="Comma separated IDs: abc,def")
    mx.add_argument(Flags.ALL, action="store_true", help="Kill all bots")

    # bot list
    bot_sub.add_parser(Args.LIST, help="List running bots")

    # content generation
    content_generation_parser = subparsers.add_parser(Args.CONTENT_GENERATION, help="Generate content")
    content_generation_parser.add_argument(Flags.CONS_ID, type=str, required=True, help="Consultation ID")
    content_generation_parser.add_argument(Flags.POD_ID, type=str, required=False, default=None, help="Pod ID")

    # comfy command
    comfy_parser = subparsers.add_parser(Args.COMFY, help="Perform ComfyUI actions")
    comfy_sub = comfy_parser.add_subparsers(dest="action")
    comfy_sub.required = True

    # comfy start
    comfy_start_parser = comfy_sub.add_parser(Args.START, help="Start ComfyUI server")
    comfy_start_parser.add_argument(Flags.PUBLIC, action="store_true", help="Make server externally accessible")

    # comfy install
    comfy_install_parser = comfy_sub.add_parser(Args.INSTALL, help="Install workflow dependencies and models")
    comfy_install_parser.add_argument(Flags.WORKFLOW, type=str, help="Workflow name")
    comfy_install_parser.add_argument(Flags.MODEL, type=str, help="Model name")

    # avatar command
    avatar_parser = subparsers.add_parser(Args.AVATAR, help="Manage or create avatars")
    avatar_sub = avatar_parser.add_subparsers(dest="action")
    avatar_sub.required = True

    # avatar create
    avatar_create_parser = avatar_sub.add_parser(Args.CREATE, help="Create an avatar")
    avatar_create_parser.add_argument(Flags.THEME, type=str, required=True,
                                      help=f"Must be one of: {[t.value for t in Theme]}")
    avatar_create_parser.add_argument(Flags.AVATAR_ROLE, type=str, required=True,
                                      help=f"Must be one of: {[r.value for r in Role]}")
    avatar_create_parser.add_argument(Flags.TARGET_GROUP, type=str, required=True,
                                      help=f"Must be one of: {[t.value for t in TargetGroup]}")
    avatar_create_parser.add_argument(Flags.HINT, type=str, required=False,
                                      help="Key details needed to shape the avatar")
    avatar_create_parser.add_argument(Flags.AGENCY_ID, type=str, required=True, help="Agency of the avatar")

    # agency command
    agency_parser = subparsers.add_parser(Args.AGENCY, help="Manage or create agencies")
    agency_sub = agency_parser.add_subparsers(dest="action")
    agency_sub.required = True

    # agency create
    agency_create_parser = agency_sub.add_parser(Args.CREATE, help="Create an agency")
    agency_create_parser.add_argument(Flags.NAME, type=str, required=True, help="Name of agency")
    agency_create_parser.add_argument(Flags.DOMAIN, type=str, required=True, help="Domain of agency")
    agency_create_parser.add_argument(Flags.EMAIL_PASSWORD, type=str, required=True, help="Email password of agency")

    # sandbox command
    sandbox_parser = subparsers.add_parser(Args.SANDBOX, help="Start sandbox environment")
    sandbox_parser.add_argument(Flags.AVATAR_ID, required=True, help="Avatar ID to start sandbox for")

    args = parser.parse_args()

    try:
        if args.command == Args.PIPELINE:
            jump_to_step = args.jump_to_step if args.jump_to_step else 1
            schedule_pipeline(args.schedule, jump_to_step) if args.schedule else run_pipeline(jump_to_step)

        elif args.command == Args.BOT:
            if args.action == Args.START:
                if args.test:
                    bot.run(args.avatar_id, test=True)
                elif args.interactive:
                    bot_run_interactive(args.avatar_id)
                elif args.all:
                    bot_run_all_detached()
                elif args.detached:
                    bot_run_detached(args.avatar_id, test=False)
                else:
                    bot.run(args.avatar_id, test=False)
            elif args.action == Args.KILL:
                if args.all:
                    kill_all_bots()
                elif args.avatar_id:
                    kill_bots([args.avatar_id])
                else:
                    kill_bots(args.avatar_ids)
            elif args.action == Args.LIST:
                list_bots()

        elif args.command == Args.CONTENT_GENERATION:
            run_content_generation(args.cons_id, args.pod_id, None)

        elif args.command == Args.COMFY:
            if args.action == Args.START:
                run_comfy(args.public)
            elif args.action == Args.INSTALL:
                if args.workflow:
                    comfy.workflow_install(args.workflow)
                else:
                    comfy.model_install(args.model)

        elif args.command == Args.AVATAR:
            if args.action == Args.CREATE:
                create_avatar_from_args(args.theme, args.avatar_role, args.target_group, args.hint, args.agency_id)

        elif args.command == Args.AGENCY:
            if args.action == Args.CREATE:
                create_agency_from_args(args.name, args.domain, args.email_password)

        elif args.command == Args.SANDBOX:
            sandbox.run(args.avatar_id)

    except Exception:
        traceback.print_exc()


if __name__ == "__main__":
    main()
