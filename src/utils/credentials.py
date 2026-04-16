import email
import imaplib
import re
from dataclasses import dataclass, field

import phonenumbers
import pycountry
import pytz
from geopy.geocoders import Nominatim
from timezonefinder import TimezoneFinder

from src.db import DB
from src.utils import COUNTRY_TO_LANGUAGE
from src.utils.agency import get_agency
from src.utils.time import now_utc


@dataclass
class Phone:
    calling_code: int = 0
    number: str = ""


@dataclass
class Contact:
    email: str = ""
    phone: Phone = field(default_factory=Phone)


@dataclass
class Proxy:
    http: str = ""
    https: str = ""


@dataclass
class Location:
    country: str = ""
    country_code: str = ""
    lang_code: str = ""
    calling_code: int = 0
    timezone_name: str = ""
    timezone_offset_seconds: int = 0


@dataclass
class InstagramApi:
    ig_user_id: str
    long_access_token: str
    app_id: str
    app_secret: str
    page_id: str
    user_token: str
    app_token: str


@dataclass
class Credentials:
    agency_id: str = ""
    location: Location = field(default_factory=Location)
    proxy: Proxy = field(default_factory=Proxy)
    contact: Contact = field(default_factory=Contact)
    instagram_api: InstagramApi = field(default_factory=InstagramApi)


def load_credentials(d: dict) -> Credentials:
    return Credentials(
        agency_id=d.get("agency_id", ""),
        location=Location(**d.get("location", {})),
        proxy=Proxy(**d.get("proxy", {})),
        contact=Contact(
            email=d.get("contact", {}).get("email", ""),
            phone=Phone(**d.get("contact", {}).get("phone", {}))
        ),
        instagram_api=InstagramApi(**d.get("instagram_api", {}))
    )


def get_location_info(city: str, country: str) -> Location:
    geolocator = Nominatim(user_agent="locale_lookup")
    location = geolocator.geocode(f"{city}, {country}")
    if not location:
        raise ValueError("Location not found")

    tf = TimezoneFinder()
    tz_name = tf.timezone_at(lng=location.longitude, lat=location.latitude)
    tz = pytz.timezone(tz_name)
    offset = tz.utcoffset(now_utc(tz_aware=False))
    offset_seconds = int(offset.total_seconds()) if offset else 0

    country_data = pycountry.countries.search_fuzzy(country)[0]
    country_code = country_data.alpha_2
    lang_code = COUNTRY_TO_LANGUAGE[country_code]
    calling_code = phonenumbers.country_code_for_region(country_code)

    return Location(
        country=country_data.name,
        country_code=country_data.alpha_2,
        lang_code=lang_code,
        calling_code=calling_code,
        timezone_name=tz_name,
        timezone_offset_seconds=offset_seconds
    )
