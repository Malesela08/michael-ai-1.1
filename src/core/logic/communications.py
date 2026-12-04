"""Client contact links and local Termux SMS delivery requests."""

import re
import subprocess


def validate_phone_number(number: str, *, name: str = "phone number") -> str:
    if not isinstance(number, str) or not re.fullmatch(
        r"\+[1-9][0-9]{1,14}", number.strip()
    ):
        raise ValueError(f"{name} must be an E.164 number (+ followed by 2 to 15 digits).")
    return number.strip()


def build_contact_links(number: str) -> dict[str, str]:
    number = validate_phone_number(number, name="MICHAEL_BUSINESS_PHONE_NUMBER")
    return {
        "whatsapp": f"https://wa.me/{number[1:]}",
        "phone": f"tel:{number}",
        "sms": f"sms:{number}",
    }


def send_termux_sms(number: str, message: str) -> None:
    number = validate_phone_number(number)
    if not isinstance(message, str) or not message.strip():
        raise ValueError("SMS message must be a non-empty string.")
    try:
        subprocess.run(
            ["termux-sms-send", "-n", number, message],
            check=True,
            timeout=10,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise RuntimeError("Termux SMS request failed; delivery is not confirmed.") from error
