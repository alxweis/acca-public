import os
import time
from typing import Optional, Iterable

import firebase_admin
from firebase_admin import credentials, firestore, storage

from env import FIREBASE_DB_CERT_PATH, FIREBASE_DB_STORAGE_BUCKET
from src.db.core import Database
from src.utils import common


class FirestoreDB(Database):
    path_sep = "/"

    def __init__(self):
        try:
            cred = credentials.Certificate(FIREBASE_DB_CERT_PATH)
            firebase_admin.initialize_app(
                cred, {"storageBucket": FIREBASE_DB_STORAGE_BUCKET}
            )
            self.db = firestore.client()
            self.bucket = storage.bucket()
            print("FirestoreDB initialized successfully")
        except Exception as e:
            print(f"Error initializing FirestoreDB: {e}")
            raise

    def upload_item(self, lp: str, remove_lp: bool = False) -> bool:
        try:
            if os.path.isfile(lp):  # If local_path is a file, upload it directly
                local_file_path = lp
                cloud_file_path = self.cp(local_file_path)
                blob = self.bucket.blob(cloud_file_path)
                blob.upload_from_filename(local_file_path)
                print(f"File uploaded: {local_file_path} -> {cloud_file_path}")

                if remove_lp:
                    common.remove_lp(lp)
                return blob.exists()

            elif os.path.isdir(lp):  # If local_path is a folder, upload all its contents
                for root, _, files in os.walk(lp):
                    for file in files:
                        local_file_path = os.path.join(root, file)
                        cloud_file_path = self.cp(local_file_path)
                        blob = self.bucket.blob(cloud_file_path)
                        blob.upload_from_filename(local_file_path)
                        if blob.exists():
                            print(f"File uploaded: {local_file_path} -> {cloud_file_path}")
                        else:
                            raise RuntimeError(f"Error uploading {local_file_path}")

                if remove_lp:
                    common.remove_lp(lp)
                return True
            else:
                print(f"Path not found: {lp}")
                return False

        except Exception as e:
            print(f"Error uploading {lp}: {e}")
            return False

    def download_item(self, cp: str, lp_dst: str | None = None) -> str | list[str] | None:
        try:
            blobs = list(self.bucket.list_blobs(prefix=cp))

            if not blobs:
                print(f"No item found under: {cp}")
                return None

            lps: list[str] = []
            for blob in blobs:
                cloud_file_path = blob.name
                local_file_path = lp_dst if lp_dst else self.lp(cloud_file_path)

                os.makedirs(os.path.dirname(local_file_path), exist_ok=True)
                blob.download_to_filename(local_file_path)
                if os.path.exists(local_file_path):
                    lps.append(local_file_path)
                    print(f"Downloaded: {cloud_file_path} -> {local_file_path}")
                else:
                    raise RuntimeError(f"Error downloading {cloud_file_path}")

            return lps[0] if len(lps) == 1 else lps

        except Exception as e:
            print(f"Error downloading {cp}: {e}")
            return None

    def delete_item(self, cp: str) -> bool:
        try:
            blobs = list(self.bucket.list_blobs(prefix=cp))

            if not blobs:
                print(f"No item found under: {cp}")
                return False

            for blob in blobs:
                blob.delete()
                if not blob.exists():
                    print(f"Deleted file: {blob.name}")
                else:
                    raise RuntimeError(f"Error deleting {blob.name}")

            return True
        except Exception as e:
            print(f"Error deleting {cp}: {e}")
            return False

    def list_items(
            self,
            cp: str,
            allow_files: bool = True,
            allow_folders: bool = True,
            allowed_file_types: Optional[Iterable[str]] = None
    ) -> list[str]:
        sep = self.path_sep
        prefix = cp if not cp or cp.endswith(sep) else f"{cp}{sep}"

        iterator = self.bucket.list_blobs(prefix=prefix, delimiter=sep)
        items: set[str] = set()

        if allowed_file_types:
            types = tuple(t if t.startswith('.') else f'.{t}' for t in allowed_file_types)
        else:
            types = None

        for page in iterator.pages:
            if allow_files:
                for blob in page:
                    rel_name = blob.name[len(prefix):]
                    if rel_name and not rel_name.endswith(sep):
                        if types is None or rel_name.lower().endswith(types):
                            items.add(rel_name)

            if allow_folders:
                for folder_path in getattr(page, "prefixes", []):
                    rel_folder = folder_path[len(prefix):].rstrip(sep)
                    if rel_folder:
                        items.add(rel_folder)

        return sorted(list(items))

    def send_notification(self, channel: str, message: dict):
        self.db.collection("channels").document(channel).collection("messages").add(message)

    def receive_notification(self, channel: str) -> dict:
        while True:
            messages = self.db.collection("channels").document(channel).collection("messages").limit(1).get()
            if messages:
                msg = messages[0]
                result = msg.to_dict()
                msg.reference.delete()
                return result
            time.sleep(5)

    def set_data(self, collection: str, document: str, data: dict) -> bool:
        if collection == "channels":
            raise ValueError("Collection cannot be 'channels'")

        path = f"{self.path_sep}{collection}{self.path_sep}{document}"
        try:
            self.db.collection(collection).document(document).set(data, merge=True)
            print(f"Data uploaded to {path}")
            return True
        except Exception as e:
            print(f"Error uploading data to {path}: {e}")
            return False

    def get_data(self, collection: str, document: str) -> dict:
        if collection == "channels":
            raise ValueError("Collection cannot be 'channels'")

        path = f"{self.path_sep}{collection}{self.path_sep}{document}"
        try:
            doc_ref = self.db.collection(collection).document(document)
            doc = doc_ref.get()

            if not doc.exists:
                raise ValueError(f"Document {path} does not exist")

            data = doc.to_dict()
            if not data:
                raise ValueError(f"Document {path} is empty")

            print(f"Data downloaded from {path}")
            return data

        except Exception as e:
            raise RuntimeError(
                f"Error downloading data from {path}: {e}")

    def list_docs(self, collection: str) -> list[str]:
        if collection == "channels":
            raise ValueError("Collection cannot be 'channels'")

        try:
            return sorted([doc.id for doc in self.db.collection(collection).list_documents()])
        except Exception as e:
            raise RuntimeError(
                f"Error listing docs data from {collection}: {e}")
