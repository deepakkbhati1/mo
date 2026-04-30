"""
Quick test for phone number normalization.
Run this to verify phone numbers are being normalized correctly.
"""

from custom_dedup import normalize_phone, generate_call_id


def test_phone_normalization():
    """Test various phone number formats."""

    test_cases = [
        ("+91 9876543210", "9876543210"),
        ("+919876543210", "9876543210"),
        ("09876543210", "9876543210"),
        ("9876543210", "9876543210"),
        ("+91-9876-543-210", "9876543210"),
        ("+91 (987) 654-3210", "9876543210"),
        ("(0987) 654-3210", "9876543210"),
    ]

    print("=" * 70)
    print("PHONE NORMALIZATION TEST")
    print("=" * 70)

    all_passed = True
    for input_phone, expected in test_cases:
        result = normalize_phone(input_phone)
        status = "✓ PASS" if result == expected else "✗ FAIL"

        if result != expected:
            all_passed = False

        print(
            f"{status} | Input: {input_phone:25s} → {result:12s} (expected: {expected})")

    print("\n" + "=" * 70)
    print("DEDUPLICATION TEST")
    print("=" * 70)

    # Test that different formats of same number generate same call_id
    phone_variants = [
        "+91 9876543210",
        "+919876543210",
        "09876543210",
        "9876543210",
    ]

    timestamp = "2024-04-27 14:30:00"
    call_ids = [generate_call_id(phone, timestamp) for phone in phone_variants]

    # All should generate the same call_id
    if len(set(call_ids)) == 1:
        print("✓ PASS | All phone variants generate same call_id (dedup works!)")
        print(f"Call ID: {call_ids[0]}")
    else:
        print("✗ FAIL | Phone variants generate different call_ids (dedup broken!)")
        for phone, cid in zip(phone_variants, call_ids):
            print(f"  {phone}: {cid}")
        all_passed = False

    print("\n" + "=" * 70)
    if all_passed:
        print("✓ ALL TESTS PASSED!")
    else:
        print("✗ SOME TESTS FAILED!")
    print("=" * 70 + "\n")

    return all_passed


if __name__ == "__main__":
    test_phone_normalization()
