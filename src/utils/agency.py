from dataclasses import dataclass

from src.db import DB
from src.utils.common import generate_ident, to_dict

AGENCIES_DIR = "agencies"


@dataclass
class Email:
    host: str
    username: str
    password: str


@dataclass
class Agency:
    name: str
    disc: str
    domain: str
    email: Email

    def ident(self):
        return f"{self.name}_{self.disc}"


def load_agency(d: dict) -> Agency:
    email = Email(
        host=d["email"]["host"],
        username=d["email"]["username"],
        password=d["email"]["password"],
    )
    return Agency(
        name=d["name"],
        disc=d["disc"],
        domain=d["domain"],
        email=email,
    )


def create_agency(db: DB, name: str, domain: str, email_password: str):
    if not (name or domain or email_password):
        raise ValueError("Name, domain or password cannon be empty!")

    disc = generate_ident(3)
    agency = Agency(
        name=name.replace(" ", "").lower(),
        disc=disc.upper(),
        domain=domain,
        email=Email(
            host="<private>",
            username=f"mail@{domain}",
            password=email_password
        )
    )

    db.set_data(AGENCIES_DIR, document=agency.ident(), data=to_dict(agency))


def get_agency(db: DB, agency_id: str) -> Agency | None:
    raw_agency = db.get_data(AGENCIES_DIR, document=agency_id)
    if not raw_agency:
        return None
    return load_agency(raw_agency)
