"""Compatibility wrapper for the standalone sentinel's SMS sender."""

if __package__:
    from .sms_failover import dispatch_sms
else:
    from sms_failover import dispatch_sms


def send_sms(number: str, message: str) -> str:
    """Return the accepting provider; acceptance does not confirm delivery."""
    return dispatch_sms(number, message).provider
