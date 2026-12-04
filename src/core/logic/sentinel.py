import os

if __package__:
    from .communications import validate_phone_number
    from .sentinel_sms import send_sms
else:
    from communications import validate_phone_number
    from sentinel_sms import send_sms


def _recipient_number():
    return validate_phone_number(
        os.getenv("MICHAEL_SENTINEL_SMS_NUMBER", ""),
        name="MICHAEL_SENTINEL_SMS_NUMBER",
    )


def send_sms_alert(strength):
    number = _recipient_number()
    message = f"ALERT: High energy signal detected (Strength: {strength:.4f})."
    provider = send_sms(number, message)
    print(f"SMS request accepted by {provider}; delivery is not confirmed.")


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
