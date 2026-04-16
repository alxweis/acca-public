import datetime
import os
from abc import abstractmethod, ABC
from dataclasses import dataclass

from firebase_admin import storage

from env import RESULTS_PATH


@dataclass
class Database(ABC):
    path_sep: str = "/"

    @abstractmethod
    def upload_item(self, lp: str, remove_lp: bool = False) -> bool:
        pass

    @abstractmethod
    def download_item(self, cp: str, lp_dst: str | None = None) -> str | list[str] | None:
        pass

    @abstractmethod
    def delete_item(self, cp: str) -> bool:
        pass

    @abstractmethod
    def list_items(self, cp: str) -> list[str]:
        pass

    def send_notification(self, channel: str, message: dict):
        pass

    def receive_notification(self, channel: str) -> dict:
        pass

    def set_data(self, collection: str, document: str, data: dict) -> bool:
        pass

    def get_data(self, collection: str, document: str) -> dict | None:
        pass

    def list_docs(self, collection: str) -> list[str]:
        pass

    @classmethod
    def path(cls, *args: str) -> str:
        return cls.path_sep.join(args)

    @classmethod
    def lp(cls, cp: str, lp_dir=RESULTS_PATH) -> str:
        parts = cp.split(cls.path_sep)
        return str(os.path.join(lp_dir, *parts))

    @classmethod
    def cp(cls, lp: str, lp_dir=RESULTS_PATH) -> str:
        parts = lp.removeprefix(lp_dir).split(os.sep)
        return cls.path(*parts[1:])

    @classmethod
    def get_public_link(cls, cp: str, minutes: int = 10):
        bucket = storage.bucket()
        blob = bucket.blob(cp)

        return blob.generate_signed_url(
            version="v4",
            expiration=datetime.timedelta(minutes=minutes),
            method="GET"
        )
