from __future__ import annotations

from typing import Optional


def verify(account: dict, name: Optional[str], dob: Optional[str],
           aadhaar_last4: Optional[str], pincode: Optional[str]) -> bool:
    """Strict identity check. Name is exact; one secondary factor must also match."""
    if not account or not name:
        return False
    if name != account["full_name"]:
        return False
    if dob and dob == account["dob"]:
        return True
    if aadhaar_last4 and aadhaar_last4 == str(account["aadhaar_last4"]):
        return True
    if pincode and pincode == str(account["pincode"]):
        return True
    return False
