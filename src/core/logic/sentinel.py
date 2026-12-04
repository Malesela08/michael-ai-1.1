import os
import re
import subprocess


def _recipient_number():
    number = os.getenv("MICHAEL_SENTINEL_SMS_NUMBER", "").strip()
    if not re.fullmatch(r"\+[1-9][0-9]{1,14}", number):
        raise ValueError(
            "MICHAEL_SENTINEL_SMS_NUMBER must be an E.164 number "
            "(+ followed by 2 to 15 digits)."
        )
    return number


def send_sms_alert(strength):
    number = _recipient_number()
    message = f"ALERT: High energy signal detected (Strength: {strength:.4f})."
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
    print("SMS request accepted by Termux; delivery is not confirmed.")


def main():
    _recipient_number()

    import numpy as np
    from rtlsdr import RtlSdr

    sdr = RtlSdr(device_index="127.0.0.1:1234")
    try:
        sdr.sample_rate = 2.048e6
        sdr.center_freq = 433.92e6
        sdr.gain = "auto"
        print("Sentinel Active: Monitoring radio spectrum...")
        while True:
            samples = sdr.read_samples(1024)
            power = np.mean(np.abs(samples))
            if power > 0.05:
                print(f"Anomaly detected! Strength: {power:.4f}")
                send_sms_alert(power)
    except KeyboardInterrupt:
        print("Sentinel Offline.")
    finally:
        sdr.close()


if __name__ == "__main__":
    main()
