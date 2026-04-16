import random
from dataclasses import dataclass

from env import Platform, BASE_TEXT_MODEL, BASE_VISION_MODEL, WHITELISTED_AVATARS
from src.prod.generators.comfy import theme_to_api_wfs
from src.db import DB
from src.prod.generators.comfy.my_api_workflows import ApiWorkflows
from src.utils import get_proxy
from src.utils.agency import get_agency
from src.utils.common import generate_ident, to_dict
from src.utils.credentials import Credentials, get_location_info, load_credentials
from src.utils.metadata import load_metadata, Metadata
from src.utils.modelconfig import ModelConfig, load_model_config
from src.utils.profile import Profile, load_profile

AVATARS_DIR = "avatars"
CONSULTS_DIR = "consultations"
PROD_DIR = "production"
MGMT_DIR = "management"
LOOKS_DIR = "looks"
LORAS_DIR = "loras"
PROFILE_IDENT = "profile"
METADATA_IDENT = "metadata"
CREDENTIALS_IDENT = "credentials"
MODEL_CONFIG_IDENT = "model_config"

CHAT_HISTORY_FN = "chat_history.pkl"
CONTENT_PLAN_FN = "content_plan.pkl"

BOT_LOGS_DIR = "logs"
BOT_LOGS_FN = "bot.log"


@dataclass
class Avatar:
    first_name: str
    last_name: str
    disc: str

    def ident(self):
        return f"{self.first_name}_{self.last_name}_{self.disc}"

    def cp(self):
        return DB.path(AVATARS_DIR, self.ident())

    # region Consultation
    def cp_cons(self):
        return DB.path(self.cp(), CONSULTS_DIR)

    def cp_cons_id(self, cons_id: str):
        return DB.path(self.cp_cons(), cons_id)

    # endregion

    # region Production
    def cp_prod(self, cons_id: str):
        return DB.path(self.cp_cons_id(cons_id), PROD_DIR)

    def cp_content(self, cons_id: str, prod_id: str):
        return DB.path(self.cp_prod(cons_id), prod_id)

    def cp_content_item(self, cons_id: str, prod_id: str, content_item_fn: str):
        return DB.path(self.cp_content(cons_id, prod_id), content_item_fn)

    # endregion

    # region Management
    def cp_mgmt(self, cons_id: str):
        return DB.path(self.cp_cons_id(cons_id), MGMT_DIR)

    def cp_chat_history(self, cons_id: str):
        return DB.path(self.cp_mgmt(cons_id), CHAT_HISTORY_FN)

    def cp_content_plan(self, cons_id: str):
        return DB.path(self.cp_mgmt(cons_id), CONTENT_PLAN_FN)

    # endregion

    # region Instagram
    def cp_instagram(self):
        return DB.path(self.cp(), Platform.INSTAGRAM.value.replace(" ", "_"))

    def cp_instagram_logs(self):
        return DB.path(self.cp_instagram(), BOT_LOGS_DIR)

    def cp_instagram_log(self):
        return DB.path(self.cp_instagram_logs(), BOT_LOGS_FN)

    # endregion

    # region Looks
    def cp_looks(self):
        return DB.path(self.cp(), LOOKS_DIR)

    def get_looks_lora_fn(self):
        return f"{self.first_name}_{self.last_name}.safetensors"

    def get_looks_trigger_word(self):
        return f"{self.first_name}_{self.last_name}"

    def cp_looks_lora(self):
        return DB.path(self.cp_looks(), self.get_looks_lora_fn())

    def get_looks_sheet_fn(self):
        return f"{self.first_name}_{self.last_name}.png"

    def cp_looks_sheet(self):
        return DB.path(self.cp_looks(), self.get_looks_sheet_fn())

    # endregion

    # region Credentials
    def get_credentials(self, db: DB) -> Credentials | None:
        raw_creds = db.get_data(AVATARS_DIR, document=self.ident()).get(CREDENTIALS_IDENT)
        if not raw_creds:
            return None
        return load_credentials(raw_creds)

    def set_credentials(self, db: DB, creds: Credentials) -> bool:
        return db.set_data(AVATARS_DIR, document=self.ident(), data={CREDENTIALS_IDENT: to_dict(creds)})

    # endregion

    # region Metadata
    def get_metadata(self, db: DB) -> Metadata | None:
        raw_metad = db.get_data(AVATARS_DIR, document=self.ident()).get(METADATA_IDENT)
        if not raw_metad:
            return None
        return load_metadata(raw_metad)

    def set_metadata(self, db: DB, metad: Metadata) -> bool:
        return db.set_data(AVATARS_DIR, document=self.ident(), data={METADATA_IDENT: to_dict(metad)})

    # endregion

    # region ModelConfig
    def get_model_config(self, db: DB) -> ModelConfig | None:
        raw_model_config = db.get_data(AVATARS_DIR, document=self.ident()).get(MODEL_CONFIG_IDENT)
        if not raw_model_config:
            return None
        return load_model_config(raw_model_config)

    def set_model_config(self, db: DB, model_config: ModelConfig) -> bool:
        return db.set_data(AVATARS_DIR, document=self.ident(), data={MODEL_CONFIG_IDENT: to_dict(model_config)})

    # endregion

    # region Profile
    def get_profile(self, db: DB) -> Profile | None:
        raw_profile = db.get_data(AVATARS_DIR, document=self.ident()).get(PROFILE_IDENT)
        if not raw_profile:
            return None
        return load_profile(raw_profile)

    def set_profile(self, db: DB, profile: Profile) -> bool:
        return db.set_data(AVATARS_DIR, document=self.ident(),
                           data={PROFILE_IDENT: profile.model_dump(exclude_none=True, mode="json")})

    # endregion

    def get_api_wfs(self, db: DB) -> ApiWorkflows | None:
        return theme_to_api_wfs.get(self.get_profile(db).theme, None)


def load_avatar(ident: str) -> Avatar:
    parts = ident.split("_")
    assert len(parts) == 3, "ident is invalid"
    first_name = parts[0].lower()
    last_name = parts[1].lower()
    disc = parts[2].upper()
    return Avatar(first_name=first_name, last_name=last_name, disc=disc)


def get_all_avatars(db: DB):
    doc_ids = db.list_docs(AVATARS_DIR)
    avatars = []

    for doc_id in doc_ids:
        if doc_id not in WHITELISTED_AVATARS:
            continue
        avatar = load_avatar(doc_id)
        avatars.append(avatar)

    return avatars


def create_avatar(db: DB, profile: Profile, agency_id: str):
    first_name = profile.personal_data.first_name
    last_name = profile.personal_data.last_name

    if not (first_name and last_name):
        raise ValueError("First name and last name cannot be empty!")

    disc = generate_ident(3)
    avatar = Avatar(
        first_name=first_name.replace(" ", "").lower(),
        last_name=last_name.replace(" ", "").lower(),
        disc=disc.upper()
    )

    creds = Credentials()

    agency = get_agency(db, agency_id)
    if not agency:
        raise ValueError("Agency cannot be None or empty")
    creds.agency_id = agency_id

    location = get_location_info("London", "United Kingdom")
    creds.location = location

    proxy = get_proxy(location.country_code)
    creds.proxy.http = proxy
    creds.proxy.https = proxy

    creds.contact.email = f"{avatar.first_name}.{avatar.last_name}{random.randint(10, 99)}@{agency.domain}"

    model_config = ModelConfig(
        text_model=BASE_TEXT_MODEL,
        vision_model=BASE_VISION_MODEL
    )

    if not avatar.set_credentials(db, creds):
        raise ValueError("Updating credentials failed")
    if not avatar.set_profile(db, profile):
        raise ValueError("Updating profile failed")
    if not avatar.set_model_config(db, model_config):
        raise ValueError("Updating model_config failed")


def create_appearance_lora(db: DB, avatar: Avatar):
    pass
