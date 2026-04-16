import json
import os
import pickle
import random
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Literal, cast

from openai import OpenAI
from openai.types.chat import ChatCompletionMessage
from pydantic import BaseModel, ValidationError, AfterValidator, BeforeValidator, model_validator, Field

from env import ADVISOR_API_KEY, ADVISOR_BASE_URL, MAX_CHAT_RETRIES, Platform, INSTAGRAM_MIN_FEED_POSTS_PER_WEEK, \
    INSTAGRAM_MAX_FEED_POSTS_PER_WEEK, INSTAGRAM_MAX_IMAGES_PER_FEED_POST, INSTAGRAM_MIN_REEL_POSTS_PER_WEEK, \
    INSTAGRAM_MAX_REEL_POSTS_PER_WEEK, INSTAGRAM_MAX_STORY_POSTS_PER_DAY, INSTAGRAM_MIN_STORY_POSTS_PER_DAY, \
    BASE_TEXT_MODEL, ModelType, PLACEHOLDER_REGEX
from src.db import DB
from src.mgmt.requests import load_request, request_has_visuals
from src.mgmt.requests import load_request, request_with_visuals
from src.prod import VIDEO_FORMATS, IMAGE_FORMATS
from src.utils.avatar import Avatar, load_avatar
from src.utils.common import generate_ident, ordinal_str, weekdays, natlang_count, natlang_list, crop_str, get_ext
from src.utils.profile import Theme, Profile, Role, TargetGroup
from src.utils.time import NextWeek, now_utc

theme_model_to_prompt_guide = {
    (Theme.ANIME, ModelType.SDXL): None,
    (Theme.ANIME, ModelType.WAN22): None,
    (Theme.REALISTIC, ModelType.FLUX2_DEV): None,
    (Theme.REALISTIC, ModelType.WAN22): None,
}


def get_prompt_guides(key: tuple[Theme, ModelType], **placeholders) -> tuple[str, ...] | None:
    prompt_guides = theme_model_to_prompt_guide.get(key)
    if not prompt_guides:
        raise ValueError(f"No prompt guide is provided for '{key}'!")

    # combined = "".join(prompt_guides)
    # for name in placeholders:
    #     placeholder = f"{{{name}}}"
    #     if placeholder not in combined:
    #         raise ValueError(f"Placeholder '{placeholder}' not found.")

    serialized_pgs = tuple(pg.format(**placeholders) for pg in prompt_guides)

    if any(re.search(PLACEHOLDER_REGEX, spg) for spg in serialized_pgs):
        raise ValueError(f"Not all placeholders were replaced for '{key}'")

    return serialized_pgs


# endregion

# region Background Music
@dataclass
class BackgroundMusic:
    title: str
    artist: str


class BackgroundMusicStyle(str, Enum):
    pass

# endregion

# region Advisor Query Classes
class RawPostPlan(BaseModel):
    content: str
    post_count: int


class RawBestVisual(BaseModel):
    response: str
    best_visual: int


class RawIdentifyAvatar(BaseModel):
    response: str
    identified_person: Literal["yes", "no"]


class RawGuidelineViolation(BaseModel):
    response: str
    guideline_violation: Literal["yes", "no"]


class ContentErrorLevel(str, Enum):
    NEGLIGIBLE = "negligible"
    MINOR = "minor"
    MAJOR = "major"


class RawImageErrorEvaluation(BaseModel):
    response: str
    error_level: ContentErrorLevel


class FixAreaEnum(str, Enum):
    pass


class FixArea(BaseModel):
    fix_area: FixAreaEnum
    fix_positive_prompt: str
    fix_negative_prompt: str


class RawImageFix(BaseModel):
    response: str
    fix_areas: list[FixArea]


class RawRefineImage(BaseModel):
    response: str
    refined_positive_prompt: str
    refined_negative_prompt: str


# endregion

# region Content Item

# region Raw
class RawImage(BaseModel):
    type: Literal["image"]
    positive_prompt: str
    negative_prompt: str
    is_portrait: bool


class RawVideoPart(BaseModel):
    positive_prompt: str
    negative_prompt: str


class RawVideo(BaseModel):
    type: Literal["video"]
    start_image: RawImage
    hook_part: RawVideoPart
    main_part: RawVideoPart
    end_part: RawVideoPart
    is_portrait: bool
    background_music_style: BackgroundMusicStyle
    speech_text: str | None = Field(max_length=100)
    on_screen_text: str | None = Field(max_length=40)


# endregion

@dataclass
class Image:
    width: int
    height: int
    loras: dict[str, float]
    # RawImage
    positive_prompt: str
    negative_prompt: str
    is_portrait: bool


@dataclass
class VideoPart:
    positive_prompt: str
    negative_prompt: str


@dataclass
class Video:
    width: int
    height: int
    loras: dict[str, float]
    # RawVideo
    start_image: Image
    hook_part: VideoPart
    main_part: VideoPart
    end_part: VideoPart
    is_portrait: bool
    background_music: BackgroundMusic
    speech_text: str | None
    on_screen_text: str | None


@dataclass
class Post:
    ident: str
    release_time: datetime


def get_image(raw_image: RawImage, width: int, height: int) -> Image:
    return Image(width=width,
                 height=height,
                 loras={},
                 positive_prompt=raw_image.positive_prompt,
                 negative_prompt="signature, text, " + raw_image.negative_prompt,
                 is_portrait=raw_image.is_portrait)


def get_video(raw_video: RawVideo, width: int, height: int) -> Video:
    hook_part = VideoPart(positive_prompt=raw_video.hook_part.positive_prompt,
                          negative_prompt=raw_video.hook_part.negative_prompt)
    main_part = VideoPart(positive_prompt=raw_video.main_part.positive_prompt,
                          negative_prompt=raw_video.main_part.negative_prompt)
    end_part = VideoPart(positive_prompt=raw_video.end_part.positive_prompt,
                         negative_prompt=raw_video.end_part.negative_prompt)
    background_music = background_music_style_to_music[raw_video.background_music_style]

    return Video(width=width,
                 height=height,
                 loras={},
                 start_image=get_image(raw_video.start_image, width, height),
                 hook_part=hook_part,
                 main_part=main_part,
                 end_part=end_part,
                 is_portrait=raw_video.is_portrait,
                 background_music=background_music,
                 speech_text=raw_video.speech_text,
                 on_screen_text=raw_video.on_screen_text)


# endregion

# region Instagram

# region Raw
def validate_release_time(raw_release_time: str) -> datetime:
    try:
        release_time = datetime.strptime(raw_release_time, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError("release_time must be in format YYYY-MM-DD HH:MM")

    if release_time < now_utc():
        raise ValueError("release_time must be in the future")

    return release_time


def validate_hashtags(raw_hashtags: list[str]) -> list[str]:
    return [f"#{hashtag.lstrip('#')}" for hashtag in raw_hashtags]


class RawInstagramFeedPost(BaseModel):
    release_time: Annotated[datetime, BeforeValidator(validate_release_time)]
    caption: str
    hashtags: Annotated[list[str], AfterValidator(validate_hashtags)]
    resolution: Literal["1080x1350", "1080x1080"]
    images: list[RawImage]

    def get_resolution(self) -> (int, int):
        w, h = self.resolution.split("x")
        return int(w), int(h)


def get_images(raw_instagram_feed_post: RawInstagramFeedPost) -> list[Image]:
    images = []
    w, h = raw_instagram_feed_post.get_resolution()
    for raw_image in raw_instagram_feed_post.images:
        images.append(get_image(raw_image=raw_image, width=w, height=h))
    return images


class RawInstagramReelPost(BaseModel):
    release_time: Annotated[datetime, BeforeValidator(validate_release_time)]
    caption: str
    hashtags: Annotated[list[str], AfterValidator(validate_hashtags)]
    video: RawVideo


# region Raw Instagram Story Sticker
class RawStoryTransformPosition(BaseModel):
    x: float = Field(ge=-0.5, le=0.5)
    y: float = Field(ge=-0.8, le=0.5)


class RawStoryTransform(BaseModel):
    position: RawStoryTransformPosition
    rotation: float = Field(ge=-20, le=20)
    scale: float = Field(ge=1, le=2.5)


class RawStoryLinkSticker(BaseModel):
    type: Literal["link"]
    anchor_text: str
    link_type: Literal["telegram"]
    transform: RawStoryTransform


class RawStoryLocationSticker(BaseModel):
    type: Literal["location"]
    location: str
    transform: RawStoryTransform


class RawStoryPollSticker(BaseModel):
    type: Literal["poll"]
    question: str
    options: list[str]
    correct_option: int
    transform: RawStoryTransform

    @model_validator(mode="after")
    def validate_model(self):
        if not (0 <= self.correct_option <= len(self.options) - 1):
            raise ValueError("correct_option for poll should be the index of correct option, starting with 0")
        return self


# endregion


class RawInstagramStoryPost(BaseModel):
    release_time: Annotated[datetime, BeforeValidator(validate_release_time)]
    visual: RawImage | RawVideo = Field(discriminator="type")
    sticker: RawStoryLinkSticker | RawStoryLocationSticker | RawStoryPollSticker | None = Field(discriminator="type")


# endregion

@dataclass
class InstagramFeedPost(Post):
    caption: str
    hashtags: list[str]
    width: int
    height: int
    images: list[Image]


@dataclass
class InstagramReelPost(Post):
    caption: str
    hashtags: list[str]
    video: Video


# region Instagram Story Sticker
@dataclass
class StoryStickerPosition:
    x: float
    y: float


@dataclass
class StoryStickerTransform:
    position: StoryStickerPosition  # Recommended range: ([-0.5, 0.5], [-0.8, 0.5])
    rotation: float  # Recommended range: [-20, 20]
    scale: float  # Recommended range: [1, 2.5]


@dataclass
class StoryLocationSticker:
    location_name: str
    transform: StoryStickerTransform


@dataclass
class StoryLinkSticker:
    text: str
    link: str
    transform: StoryStickerTransform


@dataclass
class StoryPollSticker:
    question: str
    options: list[str]
    correct_option: int
    transform: StoryStickerTransform


# endregion


@dataclass
class InstagramStoryPost(Post):
    visual: Image | Video
    sticker: StoryLocationSticker | StoryLinkSticker | StoryPollSticker | None


def get_visual(raw_visual: RawImage | RawVideo) -> Image | Video:
    if isinstance(raw_visual, RawImage):
        return get_image(raw_image=raw_visual, width=1080, height=1920)
    elif isinstance(raw_visual, RawVideo):
        return get_video(raw_video=raw_visual, width=1080, height=1920)
    else:
        raise ValueError(f"Unknown visual instance: {type(raw_visual).__name__}")


def get_sticker(raw_sticker: RawStoryLinkSticker | RawStoryLocationSticker | RawStoryPollSticker | None) \
        -> StoryLinkSticker | StoryLocationSticker | StoryPollSticker | None:
    if raw_sticker is None:
        return None
    elif isinstance(raw_sticker, RawStoryLinkSticker):
        match raw_sticker.link_type:
            case "telegram":
                link = "https://telegram.org"
            case _:
                raise ValueError(f"Unknown link type: {raw_sticker.link_type}")

        position = StoryStickerPosition(x=raw_sticker.transform.position.x,
                                        y=raw_sticker.transform.position.y)
        transform = StoryStickerTransform(position=position,
                                          rotation=raw_sticker.transform.rotation,
                                          scale=raw_sticker.transform.scale)
        return StoryLinkSticker(text=raw_sticker.anchor_text,
                                link=link,
                                transform=transform)
    elif isinstance(raw_sticker, RawStoryLocationSticker):
        position = StoryStickerPosition(x=raw_sticker.transform.position.x,
                                        y=raw_sticker.transform.position.y)
        transform = StoryStickerTransform(position=position,
                                          rotation=raw_sticker.transform.rotation,
                                          scale=raw_sticker.transform.scale)
        return StoryLocationSticker(location_name=raw_sticker.location,
                                    transform=transform)
    elif isinstance(raw_sticker, RawStoryPollSticker):
        position = StoryStickerPosition(x=raw_sticker.transform.position.x,
                                        y=raw_sticker.transform.position.y)
        transform = StoryStickerTransform(position=position,
                                          rotation=raw_sticker.transform.rotation,
                                          scale=raw_sticker.transform.scale)
        return StoryPollSticker(question=raw_sticker.question,
                                options=raw_sticker.options,
                                correct_option=raw_sticker.correct_option,
                                transform=transform)
    else:
        raise ValueError(f"Unknown sticker instance: {type(raw_sticker).__name__}")


# endregion

# region Content Plan
@dataclass
class ContentPlan:
    avatar: Avatar
    cons_id: str
    start_date: datetime
    end_date: datetime
    instagram_feed_posts: list[InstagramFeedPost]
    instagram_reel_posts: list[InstagramReelPost]
    instagram_story_posts: dict[str, list[InstagramStoryPost]]

    def save(self, fp: str):
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, 'wb') as f:
            pickle.dump(self, f)


def load_content_plan(fp: str) -> ContentPlan:
    with open(fp, 'rb') as f:
        return pickle.load(f)


# endregion

# region Chat
@dataclass
class Message:
    role: str
    content: str | list

    def to_dict(self) -> dict:
        return {"role": self.role, "content": self.content}

    @classmethod
    def from_dict(cls, data: dict) -> "Message":
        return cls(
            role=data.get("role"),
            content=data.get("content")
        )


class ChatState:
    def __init__(self, requests: list[Message], response: Message, parent=None):
        self.requests = requests
        self.response = response
        self.parent = parent
        self.children = []

        if parent:
            parent.children.append(self)

    def get_history(self) -> list[dict]:
        node = self
        history = []
        while node:
            sub_history = []
            for request in node.requests:
                sub_history.append(request.to_dict())
            sub_history.append(node.response.to_dict())
            history.extend(reversed(sub_history))
            node = node.parent
        return list(reversed(history))

    def set_response(self, response: Message):
        self.response = response

    def save(self, fp: str):
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, 'wb') as f:
            pickle.dump(self, f)


def load_chat_state(fp: str) -> ChatState:
    with open(fp, 'rb') as f:
        return pickle.load(f)


def chat(
        request: str | list,
        client=None,
        response_format: type[BaseModel] | None = None,
        instruction: str | None = None,
        parent_chat_state: ChatState | None = None,
        retries: int = MAX_CHAT_RETRIES,
        model: str = BASE_TEXT_MODEL
) \
        -> tuple[ChatState, ChatCompletionMessage, BaseModel | str]:
    if retries < 0:
        raise "Error generating response: Out of tries!"
    if not client:
        client = OpenAI(api_key=ADVISOR_API_KEY, base_url=ADVISOR_BASE_URL)

    try:
        requests: list[Message] = []

        if instruction:
            requests.append(Message("system", instruction))

        user_msg = Message("user", request)
        requests.append(user_msg)

        history = parent_chat_state.get_history() if parent_chat_state else []
        serialized_messages = history + [msg.to_dict() for msg in requests]

        for msg in requests:
            content_str = msg.content
            if isinstance(msg.content, list):
                content_str = msg.content[0]["text"]
            print(f"{msg.role.upper()}: {crop_str(content_str, 1000)}")

        completion = client.chat.completions.create(
            model=model,
            messages=serialized_messages
        )

        response = completion.choices[0].message

        if response.refusal:
            raise RuntimeError(f"Model refused answering request: {response.refusal}")

        content_str = response.content
        if isinstance(response.content, list):
            content_str = response.content[0]["text"]
        print(f"{response.role.upper()} ({completion.model.upper()}): {crop_str(content_str, 1000)}")

        current_chat_state = ChatState(requests, Message(response.role, response.content), parent=parent_chat_state)

        if response_format:
            try:
                raw = re.search(r"\{.*}", response.content, re.DOTALL).group(0)
                parsed_response = response_format.model_validate_json(raw)
                return current_chat_state, response, parsed_response
            except Exception as e:
                if isinstance(e, ValidationError):
                    error_msg = e.json(indent=4)
                    error_req = (f"The JSON format is invalid. See error:\n{error_msg}\n\n"
                                 f"Please provide a correctly formatted JSON.")
                else:
                    error_msg = str(e)
                    error_req = "The JSON format is invalid. Please provide a correctly formatted JSON."
                print(f"Error parsing response: {error_msg}")
                return chat(
                    request=error_req,
                    client=client,
                    response_format=response_format,
                    instruction=None,
                    parent_chat_state=current_chat_state,
                    retries=retries - 1
                )

        return current_chat_state, response, response.content

    except Exception as e:
        raise RuntimeError(f"Error generating response: {e}")


# endregion


def create_profile(theme: Theme, avatar_role: Role, target_group: TargetGroup, hint: str | None) -> Profile:
    hint_text = f"\nHere is a small hint that indicates the direction and overall vibe the character should have: {hint}." if hint else ""
    request = load_request("profile.txt",
                           role_theme=theme.value.replace("-", " "),
                           role=avatar_role.value,
                           target_group=target_group.value,
                           hint=hint_text,
                           theme=theme.value)

    _, _, profile_untyped = chat(request=request, response_format=Profile)
    profile = cast(Profile, profile_untyped)
    return profile


class Advisor:
    def __init__(self, db: DB, avatar_id: str):
        self.client = OpenAI(api_key=ADVISOR_API_KEY, base_url=ADVISOR_BASE_URL)
        self.avatar = load_avatar(avatar_id)
        self.db = db

        model_config = self.avatar.get_model_config(self.db)
        self.text_model = model_config.text_model
        self.vision_model = model_config.vision_model

        self.profile = self.avatar.get_profile(self.db)
        self.theme = self.profile.theme
        self.theme_value = self.theme.value.replace("-", " ")
        self.api_wfs = self.avatar.get_api_wfs(self.db)
        self.image_model_type = self.api_wfs.image.get_model_type()
        self.video_model_type = self.api_wfs.video.get_model_type()
        self.image_model_type_value = self.image_model_type.value.upper()
        self.video_model_type_value = self.video_model_type.value.upper()
        self.firstname = self.avatar.first_name.capitalize()
        self.lastname = self.avatar.last_name.capitalize()
        target_group = self.avatar.get_profile(self.db).personal_data.get_target_group_info()
        self.full_target_group = f"{target_group}"
        self.fullname = f"{self.firstname} {self.lastname}"
        self.trigger_word = self.avatar.get_looks_trigger_word()

        self.pg_placeholders = {
            "fullname": self.fullname,
            "trigger_word": self.trigger_word,
        }

    def chat(
            self,
            request: str | list,
            response_format: type[BaseModel] | None = None,
            instruction: str | None = None,
            parent_chat_state: ChatState | None = None,
            retries: int = MAX_CHAT_RETRIES,
            model: str | None = None
    ) \
            -> tuple[ChatState, ChatCompletionMessage, BaseModel | str]:
        requests: list[Message] = []

        if instruction:
            requests.append(Message("system", instruction))

        user_msg = Message("user", request)
        requests.append(user_msg)

        history = parent_chat_state.get_history() if parent_chat_state else []
        serialized_messages = history + [msg.to_dict() for msg in requests]

        if model:
            chat_model = model
        else:
            chat_model = self.text_model
            for serialized_msg in serialized_messages:
                msg = Message.from_dict(serialized_msg)
                if request_has_visuals(msg.content):
                    chat_model = self.vision_model
                    break

        return chat(request, self.client, response_format, instruction, parent_chat_state, retries, chat_model)

    def ask_roughly_week_plan(self, next_week: NextWeek) -> ChatState:
        instruction = load_request("1_roughly_week_plan_instruction.txt",
                                   fullname=self.fullname,
                                   firstname=self.firstname,
                                   target_group=self.full_target_group,
                                   profile=self.profile.model_dump_json(exclude_none=True, indent=4))

        if next_week.monday.year == next_week.sunday.year:
            start_date_str = next_week.monday.strftime("%B %d")
            end_date_str = next_week.sunday.strftime("%B %d, %Y")
        else:
            start_date_str = next_week.monday.strftime("%B %d (%Y)")
            end_date_str = next_week.sunday.strftime("%B %d (%Y)")

        request = load_request("2_roughly_week_plan.txt",
                               firstname=self.firstname,
                               start_date=start_date_str,
                               end_date=end_date_str)

        chat_state, _, _ = self.chat(request, instruction=instruction)
        return chat_state

    def ask_specific_content_ideas(self, parent_chat_state: ChatState) -> ChatState:
        request = load_request("3_specific_content_ideas.txt",
                               firstname=self.firstname)

        chat_state, _, _ = self.chat(request, parent_chat_state=parent_chat_state)
        return chat_state

    def get_instagram_feed_posts(self, parent_chat_state: ChatState) -> (str, list[InstagramFeedPost]):
        raw_post_plan_request = load_request("4_feed_posts_plan.txt",
                                             min_post_count=INSTAGRAM_MIN_FEED_POSTS_PER_WEEK,
                                             max_post_count=INSTAGRAM_MAX_FEED_POSTS_PER_WEEK,
                                             firstname=self.firstname,
                                             fullname=self.fullname)

        raw_post_plan_chat_state, _, raw_post_plan = self.chat(request=raw_post_plan_request,
                                                               response_format=RawPostPlan,
                                                               parent_chat_state=parent_chat_state)

        posts: list[InstagramFeedPost] = []
        for i in range(raw_post_plan.post_count):
            ppg, npg = get_prompt_guides((self.theme, self.image_model_type), **self.pg_placeholders)
            raw_post_request = load_request("5_feed_post.txt",
                                            post_no=ordinal_str(i + 1),
                                            min_image_count=1,
                                            max_image_count=INSTAGRAM_MAX_IMAGES_PER_FEED_POST,
                                            fullname=self.fullname,
                                            image_ppg=ppg,
                                            image_npg=npg)

            _, _, raw_post_untyped = self.chat(request=raw_post_request,
                                               response_format=RawInstagramFeedPost,
                                               parent_chat_state=raw_post_plan_chat_state)
            raw_post = cast(RawInstagramFeedPost, raw_post_untyped)

            width, height = raw_post.get_resolution()
            post = InstagramFeedPost(ident=generate_ident(8),
                                     release_time=raw_post.release_time,
                                     caption=raw_post.caption,
                                     hashtags=raw_post.hashtags,
                                     width=width,
                                     height=height,
                                     images=get_images(raw_post))
            posts.append(post)

        return raw_post_plan_chat_state, posts

    def get_instagram_reel_posts(self, parent_chat_state: ChatState) -> (str, list[InstagramReelPost]):
        raw_post_plan_request = load_request("6_reel_posts_plan.txt",
                                             min_post_count=INSTAGRAM_MIN_REEL_POSTS_PER_WEEK,
                                             max_post_count=INSTAGRAM_MAX_REEL_POSTS_PER_WEEK,
                                             firstname=self.firstname)

        raw_post_plan_chat_state, _, raw_post_plan = self.chat(request=raw_post_plan_request,
                                                               response_format=RawPostPlan,
                                                               parent_chat_state=parent_chat_state)

        posts: list[InstagramReelPost] = []
        for i in range(raw_post_plan.post_count):
            image_ppg, image_npg, hook_ppg, hook_npg, main_ppg, main_npg, end_ppg, end_npg = \
                get_prompt_guides((self.theme, self.video_model_type), **self.pg_placeholders)
            raw_post_request = load_request("7_reel_post.txt",
                                            post_no=ordinal_str(i + 1),
                                            firstname=self.firstname,
                                            fullname=self.fullname,
                                            image_ppg=image_ppg,
                                            image_npg=image_npg,
                                            hook_ppg=hook_ppg,
                                            hook_npg=hook_npg,
                                            main_ppg=main_ppg,
                                            main_npg=main_npg,
                                            end_ppg=end_ppg,
                                            end_npg=end_npg,
                                            background_music_style_guide=background_music_style_guide)

            _, _, raw_post_untyped = self.chat(request=raw_post_request,
                                               response_format=RawInstagramReelPost,
                                               parent_chat_state=raw_post_plan_chat_state)
            raw_post = cast(RawInstagramReelPost, raw_post_untyped)

            post = InstagramReelPost(ident=generate_ident(8),
                                     release_time=raw_post.release_time,
                                     caption=raw_post.caption,
                                     hashtags=raw_post.hashtags,
                                     video=get_video(raw_video=raw_post.video, width=1080, height=1920))
            posts.append(post)

        return raw_post_plan_chat_state, posts

    def get_instagram_story_posts(self, parent_chat_state: ChatState) -> (str, dict[str, list[InstagramStoryPost]]):
        week_posts = {}
        raw_post_plan_chat_state = parent_chat_state

        for weekday in weekdays:
            raw_post_plan_request = load_request("8_story_posts_plan.txt",
                                                 min_post_count=INSTAGRAM_MIN_STORY_POSTS_PER_DAY,
                                                 max_post_count=INSTAGRAM_MAX_STORY_POSTS_PER_DAY,
                                                 firstname=self.firstname,
                                                 weekday=weekday,
                                                 fullname=self.fullname)

            raw_post_plan_chat_state, _, raw_post_plan = self.chat(request=raw_post_plan_request,
                                                                   response_format=RawPostPlan,
                                                                   parent_chat_state=parent_chat_state)

            weekday_posts: list[InstagramStoryPost] = []
            for i in range(raw_post_plan.post_count):
                image_ppg, image_npg = get_prompt_guides((self.theme, self.image_model_type), **self.pg_placeholders)
                video_image_ppg, video_image_npg, video_hook_ppg, video_hook_npg, video_main_ppg, video_main_npg, video_end_ppg, video_end_npg = \
                    get_prompt_guides((self.theme, self.video_model_type), **self.pg_placeholders)
                raw_post_request = load_request("9_story_post.txt",
                                                post_no=ordinal_str(i + 1),
                                                firstname=self.firstname,
                                                fullname=self.fullname,
                                                weekday=weekday,
                                                image_ppg=image_ppg,
                                                image_npg=image_npg,
                                                video_image_ppg=video_image_ppg,
                                                video_image_npg=video_image_npg,
                                                video_hook_ppg=video_hook_ppg,
                                                video_hook_npg=video_hook_npg,
                                                video_main_ppg=video_main_ppg,
                                                video_main_npg=video_main_npg,
                                                video_end_ppg=video_end_ppg,
                                                video_end_npg=video_end_npg,
                                                background_music_style_guide=background_music_style_guide)

                _, _, raw_post_untyped = self.chat(request=raw_post_request,
                                                   response_format=RawInstagramStoryPost,
                                                   parent_chat_state=raw_post_plan_chat_state)
                raw_post = cast(RawInstagramStoryPost, raw_post_untyped)

                post = InstagramStoryPost(ident=generate_ident(8),
                                          release_time=raw_post.release_time,
                                          visual=get_visual(raw_post.visual),
                                          sticker=get_sticker(raw_post.sticker))
                weekday_posts.append(post)

            week_posts[weekday] = weekday_posts

        return raw_post_plan_chat_state, week_posts

    def select_best_visual(self, visual_lps: list[str], context_visual: Image | Video,
                           parent_cs: ChatState | None = None) \
            -> (str, ChatState):
        if isinstance(context_visual, Image):
            visual_name = "image"
            visual_model = self.image_model_type_value
            valid_formats = IMAGE_FORMATS

        elif isinstance(context_visual, Video):
            visual_name = "video"
            visual_model = self.video_model_type_value
            valid_formats = VIDEO_FORMATS

        else:
            raise ValueError("context_visual must be Image or Video")

        first_ext = get_ext(visual_lps[0])

        if first_ext not in valid_formats:
            raise ValueError(f"{visual_name} extension {first_ext} is not supported")

        if not all(get_ext(lp) == first_ext for lp in visual_lps):
            raise ValueError(f"All {visual_name} files must have extension {first_ext}")

        for lp in visual_lps:
            if isinstance(context_visual, Image) and get_ext(lp) in VIDEO_FORMATS:
                raise ValueError(f"All visual_lps should be videos. Failed at {lp}!")
            elif isinstance(context_visual, Video) and get_ext(lp) in IMAGE_FORMATS:
                raise ValueError(f"All visual_lps should be images. Failed at {lp}!")

        random.shuffle(visual_lps)

        visual_count = len(visual_lps)
        request = load_request("visual_evaluation/select_best_visual.txt",
                               visual_count=visual_count,
                               theme=self.theme_value,
                               visual_name=visual_name,
                               visual_model=visual_model,
                               positive=context_visual.positive_prompt,
                               negative=context_visual.negative_prompt,
                               best_visual_guide=natlang_count(start=1, end=visual_count, conjunction="or"))

        cs, _, raw_best_visual = self.chat(
            request=request_with_visuals(request, visual_lps),
            response_format=RawBestVisual,
            parent_chat_state=parent_cs,
        )
        raw_best_visual = cast(RawBestVisual, raw_best_visual)
        if not (1 <= raw_best_visual.best_visual <= visual_count):
            raise ValueError(f'best_visual must be between 1 and {visual_count}')
        return visual_lps[raw_best_visual.best_visual - 1], cs

    def identify_avatar(self, visual_lp: str, context_visual: Image | Video, parent_cs: ChatState | None = None) \
            -> (bool, ChatState):
        if isinstance(context_visual, Image):
            visual_name = "image"
            visual_model = self.image_model_type_value

        elif isinstance(context_visual, Video):
            visual_name = "video"
            visual_model = self.video_model_type_value

        else:
            raise ValueError("context_visual must be Image or Video")

        request = load_request("visual_evaluation/identify_avatar.txt",
                               visual_name_cap=visual_name.capitalize(),
                               theme=self.theme_value,
                               firstname=self.firstname,
                               lastname=self.lastname,
                               visual_name=visual_name,
                               visual_model=visual_model,
                               positive=context_visual.positive_prompt,
                               negative=context_visual.negative_prompt)

        cp_looks_sheet = self.avatar.cp_looks_sheet()
        lp_looks_sheet = self.db.download_item(cp_looks_sheet)
        if not lp_looks_sheet:
            raise FileNotFoundError(f"Could not download content item from {cp_looks_sheet}")
        cs, _, raw_identified_avatar = self.chat(
            request=request_with_visuals(request, [lp_looks_sheet, visual_lp]),
            response_format=RawIdentifyAvatar,
            parent_chat_state=parent_cs,
        )
        raw_identified_avatar = cast(RawIdentifyAvatar, raw_identified_avatar)
        if raw_identified_avatar.identified_person == "yes":
            return True, cs
        elif raw_identified_avatar.identified_person == "no":
            return False, cs
        else:
            raise RuntimeError(f"raw_identified_avatar.identified_person must be 'yes' or 'no' but is: "
                               f"{raw_identified_avatar.identified_person}")

    def identify_guideline_violation(self, visual_lp: str, platforms: list[Platform],
                                     parent_cs: ChatState | None = None) \
            -> (bool, ChatState):
        ext = get_ext(visual_lp)
        if ext in IMAGE_FORMATS:
            visual_name = "image"

        elif ext in VIDEO_FORMATS:
            visual_name = "video"

        else:
            raise ValueError("context_visual must be Image or Video")

        platforms1_str = natlang_list([p.value.capitalize() for p in platforms], conjunction="and")
        platforms2_str = natlang_list([p.value.capitalize() + "s" for p in platforms], conjunction="or")

        request = load_request("visual_evaluation/identify_guideline_violation.txt",
                               theme=self.theme_value,
                               visual_name=visual_name,
                               platforms1=platforms1_str,
                               platforms2=platforms2_str)

        cs, _, raw_guideline_violation = self.chat(
            request=request_with_visuals(request, [visual_lp]),
            response_format=RawGuidelineViolation,
            parent_chat_state=parent_cs,
        )
        raw_guideline_violation = cast(RawGuidelineViolation, raw_guideline_violation)
        if raw_guideline_violation.guideline_violation == "yes":
            return True, cs
        elif raw_guideline_violation.guideline_violation == "no":
            return False, cs
        else:
            raise RuntimeError(f"raw_guideline_violation.guideline_violation must be 'yes' or 'no' but is: "
                               f"{raw_guideline_violation.guideline_violation}")

    def identify_errors(self, visual_lp: str, context_visual: Image | Video, platforms: list[Platform]) \
            -> (ContentErrorLevel, list[FixArea] | None, ChatState | None):
        return ContentErrorLevel.NEGLIGIBLE, None, None

        # if context_visual.is_portrait:
        #     avatar_identified, _ = self.identify_avatar(visual_lp=visual_lp, context_visual=context_visual,
        #                                                 parent_cs=None)
        #     if not avatar_identified:
        #         return ContentErrorLevel.MAJOR, None, None

        guideline_violated, _ = self.identify_guideline_violation(visual_lp=visual_lp, platforms=platforms,
                                                                  parent_cs=None)
        if guideline_violated:
            return ContentErrorLevel.MAJOR, None, None

        # Video fixing is not supported yet
        if isinstance(context_visual, Video):
            return ContentErrorLevel.NEGLIGIBLE, None, None

        # From now on, only images will be considered

        request_1 = load_request("visual_evaluation/identify_errors/error_level.txt",
                                 theme=self.theme_value,
                                 visual_model=self.image_model_type_value)

        cs, _, raw_image_error_eval = self.chat(
            request=request_with_visuals(request_1, [visual_lp]),
            response_format=RawImageErrorEvaluation,
        )
        raw_image_error_eval = cast(RawImageErrorEvaluation, raw_image_error_eval)

        if raw_image_error_eval.error_level == ContentErrorLevel.NEGLIGIBLE:
            return ContentErrorLevel.NEGLIGIBLE, None, cs

        if raw_image_error_eval.error_level == ContentErrorLevel.MINOR:
            return ContentErrorLevel.NEGLIGIBLE, None, cs

        #     request_2 = load_request("visual_evaluation/identify_errors/minor_errors.txt",
        #                              visual_model=self.image_model_type_value,
        #                              fix_area_list="[" + ", ".join(f"'{a.value}'" for a in FixAreaEnum) + "]",
        #                              fix_area_guide=" | ".join(f"'{a.value}'" for a in FixAreaEnum))
        #
        #     cs, _, raw_image_fix = self.chat(
        #         request=request_2,
        #         response_format=RawImageFix,
        #         parent_chat_state=cs,
        #     )
        #     raw_image_fix = cast(RawImageFix, raw_image_fix)
        #     if any(fa.fix_area in ["background", "legs", "arms", "upper-body", "lower-body", "full-body", "all"] for fa
        #            in raw_image_fix.fix_areas):
        #         return ContentErrorLevel.MAJOR, raw_image_fix.fix_areas, cs
        #     elif any(fa.fix_area in ["nothing", "other"] for fa in raw_image_fix.fix_areas):
        #         return ContentErrorLevel.NEGLIGIBLE, raw_image_fix.fix_areas, cs
        #     return ContentErrorLevel.MINOR, raw_image_fix.fix_areas, cs
        #
        # elif raw_image_error_eval.error_level == ContentErrorLevel.MAJOR:
        #     request_3 = load_request("visual_evaluation/identify_errors/major_errors.txt",
        #                              visual_model=self.image_model_type_value,
        #                              positive=context_visual.positive_prompt,
        #                              negative=context_visual.negative_prompt)
        #
        #     cs, _, raw_image_fix = self.chat(
        #         request=request_3,
        #         response_format=RawImageFix,
        #         parent_chat_state=cs,
        #     )
        #     raw_image_fix = cast(RawImageFix, raw_image_fix)
        #     return ContentErrorLevel.MAJOR, raw_image_fix.fix_areas, cs

        raise RuntimeError("raw_image_error_eval.error_level is unknown")

    def refine_image(self, image_lp: str, context_image: Image, fix_areas: list[FixArea] | None,
                     parent_cs: ChatState | None = None) \
            -> (Image, ChatState):
        if fix_areas:
            request = load_request("visual_evaluation/refine_image/mistake_areas.txt",
                                   theme=self.theme_value,
                                   visual_model=self.image_model_type_value,
                                   positive=context_image.positive_prompt,
                                   negative=context_image.negative_prompt,
                                   mistake_areas=f"{json.dumps([f.model_dump() for f in fix_areas], indent=4)}"
                                   )
        else:
            request = load_request("visual_evaluation/refine_image/simplify_image.txt",
                                   theme=self.theme_value,
                                   visual_model=self.image_model_type_value,
                                   positive=context_image.positive_prompt,
                                   negative=context_image.negative_prompt)

        cs, _, raw_refine_image = self.chat(
            request=request_with_visuals(request, [image_lp]),
            response_format=RawRefineImage,
            parent_chat_state=parent_cs,
        )
        raw_refine_image = cast(RawRefineImage, raw_refine_image)
        refined_image = context_image
        refined_image.positive_prompt = raw_refine_image.refined_positive_prompt
        refined_image.negative_prompt = raw_refine_image.refined_negative_prompt
        return refined_image, cs
