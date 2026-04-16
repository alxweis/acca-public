import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

import requests

from env import GRAPH_URL
from src.db import DB
from src.mgmt import InstagramFeedPost, InstagramReelPost, InstagramStoryPost
from src.prod import IMAGE_FORMAT, VIDEO_FORMAT
from src.utils.avatar import Avatar
from src.utils.common import get_ext


@dataclass
class User:
    ig_user_id: str
    access_token: str
    db: DB
    avatar: Avatar

    # -------------------------
    # HTTP HELPERS
    # -------------------------

    def _post(self, url: str, payload: dict):
        res = requests.post(url, params=payload)
        data = res.json()
        if "error" in data:
            raise Exception(f"API Error: {data}")
        return data

    def _get(self, url: str, params: dict):
        res = requests.get(url, params=params)
        data = res.json()
        if "error" in data:
            raise Exception(f"API Error: {data}")
        return data

    # -------------------------
    # QUOTA USAGE
    # -------------------------

    def get_quota(self):
        url = f"{GRAPH_URL}/{self.ig_user_id}/content_publishing_limit"

        payload = {
            "fields": "quota_usage,config",
            "since": int((datetime.now() - timedelta(days=1)).timestamp()),
            "access_token": self.access_token
        }

        data = self._get(url, payload).get("data", [])

        if not data:
            raise Exception("Quota response empty")

        entry = data[0]

        return (
            entry["quota_usage"],
            entry["config"]["quota_total"],
            entry["config"]["quota_duration"]
        )

    # -------------------------
    # MEDIA CONTAINER
    # -------------------------

    def create_media_container(
            self,
            url=None,
            media_type=None,

            caption=None,
            alt_text=None,
            is_carousel_item=False,

            location_id=None,
            user_tags=None,
            product_tags=None,
            collaborators=None,

            thumb_offset=None,
            cover_url=None,
            audio_name=None,
            share_to_feed=None,

            upload_type=None,
            trial_params=None
    ):
        # --- VALIDATION ---
        if not url:
            raise ValueError("url required")

        ext = get_ext(url)
        if ext == IMAGE_FORMAT:
            visual_type = "image"
        elif ext == VIDEO_FORMAT:
            visual_type = "video"
        else:
            raise ValueError("url is invalid")

        if alt_text and visual_type == "image":
            raise ValueError("alt_text only valid for images")

        if media_type == "REELS" and product_tags:
            raise ValueError("product_tags not supported for REELS")

        if media_type == "REELS" and alt_text:
            raise ValueError("alt_text not supported for REELS")

        if audio_name and media_type != "REELS":
            raise ValueError("audio_name only valid for REELS")

        if collaborators and len(collaborators) > 3:
            raise ValueError("Max 3 collaborators allowed")

        payload = {
            "access_token": self.access_token
        }

        # --- MEDIA ---
        if visual_type == "image":
            payload["image_url"] = url
        elif visual_type == "video":
            payload["video_url"] = url
        else:
            raise ValueError("url is invalid")

        if media_type:
            payload["media_type"] = media_type

        # --- FLAGS ---
        if is_carousel_item:
            payload["is_carousel_item"] = "true"

        # --- METADATA ---
        if caption and not is_carousel_item:
            payload["caption"] = caption

        if alt_text:
            payload["alt_text"] = alt_text

        if location_id and not is_carousel_item:
            payload["location_id"] = location_id

        if user_tags:
            payload["user_tags"] = json.dumps(user_tags)

        if product_tags:
            payload["product_tags"] = json.dumps(product_tags)

        if collaborators:
            payload["collaborators"] = ",".join(collaborators)

        # --- VIDEO / REELS ---
        if thumb_offset is not None:
            payload["thumb_offset"] = thumb_offset

        if cover_url:
            payload["cover_url"] = cover_url

        if audio_name:
            payload["audio_name"] = audio_name

        if share_to_feed is not None:
            payload["share_to_feed"] = str(share_to_feed).lower()

        # --- UPLOAD ---
        if upload_type:
            payload["upload_type"] = upload_type

        # --- TRIAL ---
        if trial_params:
            payload["trial_params"] = json.dumps(trial_params)

        data = self._post(f"{GRAPH_URL}/{self.ig_user_id}/media", payload)
        return data["id"]

    # -------------------------
    # CAROUSEL
    # -------------------------

    def create_carousel_container(
            self,
            children_ids,
            caption=None,
            location_id=None,
            collaborators=None
    ):
        payload = {
            "media_type": "CAROUSEL",
            "children": ",".join(children_ids),
            "access_token": self.access_token
        }

        if caption:
            payload["caption"] = caption

        if location_id:
            payload["location_id"] = location_id

        if collaborators:
            payload["collaborators"] = ",".join(collaborators)

        data = self._post(f"{GRAPH_URL}/{self.ig_user_id}/media", payload)
        return data["id"]

    # -------------------------
    # STATUS POLLING
    # -------------------------

    def wait_until_finished(self, creation_id, timeout=120):
        start = time.time()

        while True:
            if time.time() - start > timeout:
                raise TimeoutError("Media processing timeout")

            res = self._get(f"{GRAPH_URL}/{creation_id}", {
                "fields": "status_code",
                "access_token": self.access_token
            })

            status = res.get("status_code")

            if status == "FINISHED":
                return
            elif status in ["ERROR", "EXPIRED"]:
                raise Exception(f"Processing failed: {res}")

            time.sleep(2)

    # -------------------------
    # PERMALINK
    # -------------------------

    def get_permalink(self, media_id):
        data = self._get(f"{GRAPH_URL}/{media_id}", {
            "fields": "permalink",
            "access_token": self.access_token
        })
        return data.get("permalink")

    # -------------------------
    # PUBLISH
    # -------------------------

    def publish_container(self, creation_id):
        payload = {
            "creation_id": creation_id,
            "access_token": self.access_token
        }

        data = self._post(f"{GRAPH_URL}/{self.ig_user_id}/media_publish", payload)
        media_id = data["id"]

        permalink = self.get_permalink(media_id)
        print(f"Published media: {permalink}")

        return media_id

    # -------------------------
    # FEED / CAROUSEL
    # -------------------------

    def upload_feed_post(
            self,
            post: InstagramFeedPost,
            cons_id: str,
            location_id=None,
            user_tags=None,
            product_tags=None,
            collaborators=None,
            alt_text=None,
            cps: list[str] | None = None
    ):
        if not cps:
            cp = self.avatar.cp_content(cons_id, post.ident)
            cps = self.db.list_items(cp, allowed_file_types=[IMAGE_FORMAT, VIDEO_FORMAT])
        urls = [self.db.get_public_link(cp) for cp in cps]

        if not urls:
            raise ValueError("urls empty")

        if len(urls) == len(cps) == len(post.images):
            raise ValueError("not all urls retrieved")

        if len(urls) > 10:
            raise ValueError("Carousel max 10 items")

        if len(urls) > 1 and user_tags:
            raise ValueError("user_tags not supported for carousel")

        caption = f"{post.caption}\n\n{' '.join(post.hashtags)}"

        if len(urls) == 1:
            creation_id = self.create_media_container(
                url=urls[0],
                caption=caption,
                location_id=location_id,
                user_tags=user_tags,
                product_tags=product_tags,
                collaborators=collaborators,
                alt_text=alt_text
            )
            self.wait_until_finished(creation_id)

        else:
            children = []

            for url in urls:
                cid = self.create_media_container(
                    url=url,
                    is_carousel_item=True
                )
                children.append(cid)

            for cid in children:
                self.wait_until_finished(cid)

            creation_id = self.create_carousel_container(
                children,
                caption=caption,
                location_id=location_id,
                collaborators=collaborators
            )

            self.wait_until_finished(creation_id)

        return self.publish_container(creation_id)

    # -------------------------
    # REELS
    # -------------------------

    def upload_reel_post(
            self,
            post: InstagramReelPost,
            cons_id: str,
            location_id=None,
            collaborators=None,
            thumb_offset=0,
            cover_url=None,
            audio_name=None,
            share_to_feed=True,
            upload_type=None,
            trial_params=None,
            cp: str | None = None
    ):
        if not cp:
            cp = self.avatar.cp_content(cons_id, post.ident)

        if get_ext(cp) != VIDEO_FORMAT:
            raise ValueError("Post should be a video")
        url = self.db.get_public_link(cp)

        caption = f"{post.caption}\n\n{' '.join(post.hashtags)}"

        creation_id = self.create_media_container(
            url=url,
            media_type="REELS",
            caption=caption,
            location_id=location_id,
            collaborators=collaborators,
            thumb_offset=thumb_offset,
            cover_url=cover_url,
            audio_name=audio_name,
            share_to_feed=share_to_feed,
            upload_type=upload_type,
            trial_params=trial_params
        )

        self.wait_until_finished(creation_id)
        return self.publish_container(creation_id)

    # -------------------------
    # STORIES
    # -------------------------

    def upload_story_post(
            self,
            post: InstagramStoryPost,
            cons_id: str,
            cp: str | None = None
    ):
        if not cp:
            cp = self.avatar.cp_content(cons_id, post.ident)
        url = self.db.get_public_link(cp)

        creation_id = self.create_media_container(
            url=url,
            media_type="STORIES"
        )

        self.wait_until_finished(creation_id)
        return self.publish_container(creation_id)
