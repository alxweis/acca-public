import heapq
import heapq
import logging
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional, List

from env import INSTAGRAM_BOT_SCHEDULE_CONTENT_PLAN_TIME, INSTAGRAM_BOT_IDLE_SIGNAL_INTERVAL, Cmds, \
    INSTAGRAM_BOT_MAINTENANCE_START, INSTAGRAM_BOT_MAINTENANCE_DURATION, INSTAGRAM_BOT_MAINTENANCE_TASK_STOP_OFFSET, \
    INSTAGRAM_BOT_TASK_OFFSET
from src.db import DB, TEST_DIR
from src.mgmt import ContentPlan, InstagramFeedPost, load_content_plan, InstagramReelPost, \
    InstagramStoryPost, Image, Video, VideoPart, BackgroundMusic
from src.mktg.head import is_bot_running
from src.mktg.instagram import LOGS_MAX_BYTES
from src.mktg.instagram.api import User
from src.utils.avatar import load_avatar
from src.utils.common import send_email
from src.utils.logger import setup_logging
from src.utils.metadata import ActionType, Metadata
from src.utils.time import get_next_week, format_seconds, weekday_time_str_to_dt, now_utc, time_str_to_t, sleep_rnd, \
    dt_rnd, get_rnd

logger: logging.Logger | None = None

INSTAGRAMAPI = "instagram_api"
MAINTENANCE = "maintenance"

# region Maintenance Setup
maintenance_start = time_str_to_t(INSTAGRAM_BOT_MAINTENANCE_START)
maintenance_end = (datetime.combine(datetime.today(), maintenance_start)
                   + timedelta(seconds=INSTAGRAM_BOT_MAINTENANCE_DURATION)).time()
task_execution_start = (datetime.combine(datetime.today(), maintenance_start)
                        - timedelta(seconds=INSTAGRAM_BOT_MAINTENANCE_TASK_STOP_OFFSET)).time()
task_execution_end = (datetime.combine(datetime.today(), maintenance_end)
                      + timedelta(seconds=INSTAGRAM_BOT_MAINTENANCE_TASK_STOP_OFFSET)).time()


# endregion

@dataclass
class Task:
    execute_at: datetime
    name: str
    ident: str
    function: Callable
    args: tuple = field(default_factory=tuple)
    kwargs: dict = field(default_factory=dict)

    def __lt__(self, other):
        return self.execute_at < other.execute_at

    def execute(self):
        logger.info(f"Executing task '{self.name}'")
        self.function(*self.args, **self.kwargs)
        logger.info(f"Task '{self.name}' completed successfully")


class TaskQueue:
    def __init__(self):
        self._queue = []
        self._lock = threading.Lock()
        self._running = True
        self._failed_tasks: List[Task] = []

    def _add_task(self, task: Task) -> bool:
        current_time = now_utc()

        if task.execute_at <= current_time:
            logger.error(f"Cannot add task '{task.name}'. Execution time is in the past")
            return False

        if MAINTENANCE not in task.ident and task_execution_start <= task.execute_at.time() <= task_execution_end:
            logger.error(f"Cannot add task '{task.name}'. Execution time is within maintenance time "
                         f"({task_execution_start.strftime('%H:%M')} - {task_execution_end.strftime('%H:%M')})")
            return False

        with self._lock:
            for existing_task in self._queue:
                if existing_task.ident == task.ident:
                    logger.warning(f"Task '{task.name}' with ID '{task.ident}' is already scheduled")
                    return False

            heapq.heappush(self._queue, task)
            logger.info(f"Task '{task.name}' scheduled for {task.execute_at.strftime('%Y-%m-%d %H:%M:%S')}")
            return True

    def add_task_simple(self, execute_at: datetime, name: str, ident: str, function: Callable, *args, **kwargs) -> bool:
        task = Task(execute_at=execute_at, name=name, ident=ident, function=function, args=args, kwargs=kwargs)
        return self._add_task(task)

    def has_tasks(self) -> bool:
        with self._lock:
            return len(self._queue) > 0

    def get_next_task_time(self) -> Optional[datetime]:
        with self._lock:
            if self._queue:
                return self._queue[0].execute_at
            return None

    def get_ready_task(self) -> Optional[Task]:
        current_time = now_utc()
        with self._lock:
            if self._queue and self._queue[0].execute_at <= current_time:
                return heapq.heappop(self._queue)
            return None

    def stop(self):
        self._running = False
        logger.info("Task queue stop requested")

    def is_running(self) -> bool:
        return self._running

    def run(self):
        logger.info("Task queue started")

        while self._running and self.has_tasks():
            ready_task = self.get_ready_task()

            if ready_task:
                ready_task.execute()
            else:
                next_task_time = self.get_next_task_time()
                if not next_task_time:
                    raise RuntimeError("There should be a next task!")

                idle_time = (next_task_time - now_utc()).total_seconds()
                while idle_time > 0:
                    logger.info(f"Waiting {format_seconds(idle_time)}...")
                    sleep_time = min(float(INSTAGRAM_BOT_IDLE_SIGNAL_INTERVAL), idle_time)
                    time.sleep(sleep_time)
                    idle_time -= sleep_time

        logger.info("Task queue finished")


class Bot:
    def __init__(self, avatar_id: str):
        try:
            self.db = DB()
            self.avatar = load_avatar(avatar_id)

            self.queue = TaskQueue()
            self.last_scheduled_week = ""

            # region Load Creds
            creds = self.avatar.get_credentials(self.db)
            self.email = creds.contact.email
            ig_user_id = creds.instagram_api.ig_user_id
            long_access_token = creds.instagram_api.long_access_token
            # endregion

            # region Load API user
            self.user = User(ig_user_id=ig_user_id,
                             access_token=long_access_token,
                             db=self.db,
                             avatar=self.avatar)
            # endregion

            # region Load metadata
            self.metad = self.avatar.get_metadata(self.db)
            if not self.metad:
                self.metad = Metadata()
            self.metad.init()
            is_blocked, remaining_block_secs = self.metad.instagram.is_blocked()
            if is_blocked:
                logger.info(f"Bot is blocked for {format_seconds(remaining_block_secs)} "
                            f"until {self.metad.instagram.penalty.until.strftime('%d.%m.%Y %H:%M')}!")
                logger.info("Waiting...")
                time.sleep(remaining_block_secs)
                logger.info("Penalty expired, restarting bot...")
                self.restart()
            # endregion

            logger.info(f"Initialized bot {self.avatar.ident()}")

        except Exception as e:
            logger.exception(f"Error initializing bot: {e}")
            raise

    # region Upload
    def upload_feed_post(self, post: InstagramFeedPost, cons_id: str):
        if not self.metad.is_allowed(ActionType.FEED_POST):
            logger.error("Upload feed post is not allowed")
            return

        try:
            self.user.upload_feed_post(post=post, cons_id=cons_id)

            self.metad.instagram.action.counter_daily.feed_post += 1
            self.metad.instagram.action.last_timestamps.feed_post = now_utc()

        except Exception as e:
            logger.exception(f"Failed to upload feed post {post.ident}: {e}")
            raise

    def upload_reel_post(self, post: InstagramReelPost, cons_id: str):
        if not self.metad.is_allowed(ActionType.REEL_POST):
            logger.error("Upload reel post is not allowed")
            return

        try:
            self.user.upload_reel_post(post=post, cons_id=cons_id)

            self.metad.instagram.action.counter_daily.reel_post += 1
            self.metad.instagram.action.last_timestamps.reel_post = now_utc()

        except Exception as e:
            logger.exception(f"Failed to upload reel post {post.ident}: {e}")
            raise

    def upload_story_post(self, post: InstagramStoryPost, cons_id: str):
        if not self.metad.is_allowed(ActionType.STORY_POST):
            logger.error("Upload story post is not allowed")
            return

        try:
            self.user.upload_story_post(post=post, cons_id=cons_id)

            self.metad.instagram.action.counter_daily.story_post += 1
            self.metad.instagram.action.last_timestamps.story_post = now_utc()

        except Exception as e:
            logger.exception(f"Failed to upload story post {post.ident}: {e}")
            raise

    # endregion

    # region Plan content
    def plan_content(self):
        cons_id = get_next_week(week_offset=0).ident

        if self.last_scheduled_week == cons_id:
            logger.info(f"Week {cons_id} already scheduled")
            self.schedule_plan_content()
            return

        cp_content_plan = self.avatar.cp_content_plan(cons_id)
        lp_content_plan = self.db.download_item(cp_content_plan)
        if not lp_content_plan:
            raise FileNotFoundError(f"Could not download content plan from {cp_content_plan}")

        content_plan: ContentPlan = load_content_plan(lp_content_plan)
        now = now_utc()

        for post in content_plan.instagram_feed_posts:
            if post.release_time > now:
                self.queue.add_task_simple(
                    execute_at=dt_rnd(post.release_time, INSTAGRAM_BOT_TASK_OFFSET),
                    name=f"Upload Feed Post {post.ident}",
                    ident="_".join([INSTAGRAMAPI, post.ident]),
                    function=self.upload_feed_post,
                    post=post,
                    cons_id=cons_id,
                )

        for post in content_plan.instagram_reel_posts:
            if post.release_time > now:
                self.queue.add_task_simple(
                    execute_at=dt_rnd(post.release_time, INSTAGRAM_BOT_TASK_OFFSET),
                    name=f"Upload Reel Post {post.ident}",
                    ident="_".join([INSTAGRAMAPI, post.ident]),
                    function=self.upload_reel_post,
                    post=post,
                    cons_id=cons_id,
                )

        for _, posts in content_plan.instagram_story_posts.items():
            for post in posts:
                if post.release_time > now:
                    self.queue.add_task_simple(
                        execute_at=dt_rnd(post.release_time, INSTAGRAM_BOT_TASK_OFFSET),
                        name=f"Upload Story Post {post.ident}",
                        ident="_".join([INSTAGRAMAPI, post.ident]),
                        function=self.upload_story_post,
                        post=post,
                        cons_id=cons_id,
                    )

        self.last_scheduled_week = cons_id
        logger.info(f"Scheduled content plan for week {cons_id}")

        self.schedule_plan_content()

    def schedule_plan_content(self):
        execute_at = weekday_time_str_to_dt(INSTAGRAM_BOT_SCHEDULE_CONTENT_PLAN_TIME, next_date=True)
        self.queue.add_task_simple(
            execute_at=execute_at,
            name="Plan Content",
            ident="plan_content",
            function=self.plan_content,
        )

    # endregion

    # region Restart
    def restart(self):
        cmd = Cmds.bot_start(avatar_id=self.avatar.ident(), detached=is_bot_running(self.avatar.ident()))
        cooldown_seconds = get_rnd(60, 120)
        logger.info(f"Restarting bot in {format_seconds(cooldown_seconds)}...")
        subprocess.Popen(["bash", "-c", f"sleep {cooldown_seconds}; {cmd}"], start_new_session=True)
        sys.exit(0)

    def schedule_restart(self):
        now = now_utc()
        execute_time = dt_rnd(datetime.combine(now, maintenance_start), INSTAGRAM_BOT_TASK_OFFSET)
        execute_at = execute_time.replace(tzinfo=timezone.utc)
        if execute_at.time() < now.time():
            execute_at += timedelta(days=1)

        self.queue.add_task_simple(
            execute_at=execute_at,
            name="Bot Restart",
            ident="_".join([MAINTENANCE, "restart"]),
            function=self.restart,
        )

    # endregion

    # region Startup guide
    def initial_routine(self):
        logger.info(
            "Do the initial routine manually for now:\n"
            "1. [TODO] Set up your profile: add a profile picture, bio, and one highlight.\n"
            "2. [TODO] Follow 10–15 relevant accounts (mix of creators and fans).\n"
            "3. [TODO] Engage 2–3× daily for 10–15 minutes (manual likes, comments, story views).\n"
            "4. Wait 3 days before starting to post/comment/like/... .\n"
            "5. [TODO REMOVE did_initial_routine] After 3 days, set 'did_initial_routine' to true manually."
        )
        # self.metad.instagram.did_initial_routine = True

    # endregion

    # region Test
    def test(self):
        print(f"Testing bot {self.avatar.ident()}...")

        # region Empty Media Containers
        empty_image = Image(
            width=0,
            height=0,
            loras={},
            # RawImage
            positive_prompt="",
            negative_prompt="",
            is_portrait=False,
        )
        empty_video = Video(
            width=0,
            height=0,
            loras={},
            # RawVideo
            start_image=empty_image,
            hook_part=VideoPart(positive_prompt="", negative_prompt=""),
            main_part=VideoPart(positive_prompt="", negative_prompt=""),
            end_part=VideoPart(positive_prompt="", negative_prompt=""),
            is_portrait=False,
            background_music=BackgroundMusic(title="", artist=""),
            speech_text=None,
            on_screen_text=None
        )
        # endregion

        image_feed_cp = self.db.path(TEST_DIR, "1080x1350.jpeg")
        image_story_cp = self.db.path(TEST_DIR, "1080x1920.jpeg")
        video_cp = self.db.path(TEST_DIR, "1080x1920.mp4")

        # region Upload Media
        choice = input("Upload feed post?: [y/n] ")
        if choice.lower() == "y":
            feed_post = InstagramFeedPost(
                ident="TEST01",
                release_time=datetime.min,
                caption="Hello how are you?🤩",
                hashtags=["#apple", "#banana", "#gym"],
                width=0,
                height=0,
                images=[]
            )
            self.user.upload_feed_post(post=feed_post, cons_id="", cps=[image_feed_cp])

        choice = input("Upload reel post?: [y/n] ")
        if choice.lower() == "y":
            reel_post = InstagramReelPost(
                ident="TEST02",
                release_time=datetime.min,
                caption="Amazing!👽",
                hashtags=["#apple", "#reels", "#banana", "#gym"],
                video=empty_video,
            )
            self.user.upload_reel_post(post=reel_post, cons_id="", cp=video_cp)

        choice = input("Upload story image post?: [y/n] ")
        if choice.lower() == "y":
            story_image_post = InstagramStoryPost(
                ident="TEST03",
                release_time=datetime.min,
                visual=empty_image,
                sticker=None
            )
            self.user.upload_story_post(post=story_image_post, cons_id="", cp=image_story_cp)

        choice = input("Upload story video post?: [y/n] ")
        if choice.lower() == "y":
            story_video_post = InstagramStoryPost(
                ident="TEST04",
                release_time=datetime.min,
                visual=empty_video,
                sticker=None
            )
            self.user.upload_story_post(post=story_video_post, cons_id="", cp=video_cp)
        # endregion

        # print("Undo all actions?: [y/n]")

    # endregion

    def run(self, test: bool):
        try:
            logger.info(f"Starting bot for {self.avatar.first_name.capitalize()} "
                        f"{self.avatar.last_name.capitalize()} ({self.avatar.disc})...")
            sleep_rnd(5, 15)  # Startup delay

            if not self.metad.instagram.did_initial_routine:
                self.initial_routine()
            elif test:
                self.test()
            else:
                self.plan_content()
                self.schedule_restart()
                self.queue.run()

        except KeyboardInterrupt:
            logger.info("Bot terminated by user")
        except Exception as e:
            logger.exception(f"Bot execution failed: {e}")

            self.metad.instagram.penalty.counter += 1
            penalty = timedelta(hours=self.metad.instagram.penalty.counter * 24 + get_rnd(0.1, 1.0))
            until = now_utc() + penalty
            self.metad.instagram.penalty.until = until

            logger.info(f"Bot received penalty #{self.metad.instagram.penalty.counter} "
                        f"for {format_seconds(penalty.total_seconds())}, until {until.strftime('%d.%m.%Y %H:%M')}!")

            logger.info(f"Sending email to {self.email} with error and logs!")
            send_email(email=self.email,
                       subject=f"Bot {self.avatar.ident()} execution failed!",
                       text=traceback.format_exc(),
                       attachment_path=DB.lp(self.avatar.cp_instagram_log()))
        finally:
            self.graceful_shutdown()

    def graceful_shutdown(self):
        logger.info("Initiating graceful shutdown...")

        self.queue.stop()

        if self.queue.has_tasks():
            logger.warning("Some tasks were still in queue")

        if not self.avatar.set_metadata(self.db, self.metad):
            logger.error("Failed to save metadata")

        logger.info("Graceful shutdown completed")


def run(avatar_id: str, test: bool):
    global logger
    avatar = load_avatar(avatar_id)
    setup_logging(logfile=DB.lp(avatar.cp_instagram_log()), max_bytes=LOGS_MAX_BYTES)
    logger = logging.getLogger(__name__)

    try:
        bot = Bot(avatar.ident())
        bot.run(test)
    except Exception as e:
        logger.error(f"Failed to start bot: {e}")
        sys.exit(1)

    sys.exit(0)
