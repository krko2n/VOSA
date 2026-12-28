"""The name of the person at this PC: from Settings, else the name of the Windows account. Texts for the models take it from here, so nobody's name is in the program."""
import getpass

name = "the user"


def load(db):
    global name
    try:
        name = (db.get("user") or getpass.getuser().split(".")[0].title() or "the user").strip()
    except Exception:  # an account without a name
        name = "the user"
    return name


def fill(text):
    return text.replace("[NAME]", name)
