from datetime import date, datetime
from enum import Enum
from typing import List, Annotated

from pydantic import BaseModel, Field, conint, confloat, field_validator


class Theme(str, Enum):
    REALISTIC = "realistic"
    ANIME = "anime"


class Role(str, Enum):
    pass


class TargetGroup(str, Enum):
    pass


class Gender(str, Enum):
    pass


role_to_gender = {}

target_group_to_gender = {}


class PlaceOfResidence(BaseModel):
    city: str
    country: str


class PersonalData(BaseModel):
    first_name: str
    last_name: str
    gender: Gender
    date_of_birth: Annotated[date, Field(description="YYYY-MM-DD format")]
    place_of_residence: PlaceOfResidence
    hobbies: Annotated[List[str], Field(min_length=1, max_length=10)]
    occupation: str

    @field_validator("date_of_birth", mode="before")
    def validate_date_of_birth(cls, v):
        if isinstance(v, str):
            try:
                v = datetime.strptime(v, "%Y-%m-%d").date()
            except ValueError:
                raise ValueError("date_of_birth must be in YYYY-MM-DD format")
        elif not isinstance(v, date):
            raise ValueError("date_of_birth must be a valid date")
        if v > date.today():
            raise ValueError("date_of_birth cannot be in the future")
        return v

    def get_target_group_info(self) -> TargetGroup:
        pass


class Personality(BaseModel):
    personality_traits: Annotated[List[str], Field(min_length=1, max_length=10)]
    strengths: Annotated[List[str], Field(min_length=1, max_length=10)]
    weaknesses: Annotated[List[str], Field(min_length=1, max_length=10)]
    interests: Annotated[List[str], Field(min_length=1, max_length=10)]
    likes: Annotated[List[str], Field(min_length=1, max_length=10)]
    dislikes: Annotated[List[str], Field(min_length=1, max_length=10)]
    habits: Annotated[List[str], Field(min_length=1, max_length=10)]


class Skin(BaseModel):
    pass

class Face(BaseModel):
    pass


class Eyes(BaseModel):
    pass


class Hair(BaseModel):
    pass


class Body(BaseModel):
    pass


class Style(BaseModel):
    pass


class Appearance(BaseModel):
    ethnic_origin_country: str
    height_cm: Annotated[conint(ge=120, le=220), Field(description="Height in cm")]
    weight_kg: Annotated[confloat(ge=35, le=120), Field(description="Weight in kg")]
    skin: Skin
    face: Face
    eyes: Eyes
    hair: Hair
    body: Body
    style: Style
    special_conditions_features: Annotated[List[str], Field(default_factory=list, max_length=10)]


class Profile(BaseModel):
    theme: Theme
    personal_data: PersonalData
    personality: Personality
    appearance: Appearance


def load_profile(d: dict) -> Profile:
    return Profile(**d)
