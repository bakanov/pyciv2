"""Explicit signed 64-bit arithmetic for deterministic native algorithms."""

_MINIMUM = -9223372036854775808
_LOW_MASK = (1 << 32) - 1


def wrapping_neg(value: int) -> int:
    if value == _MINIMUM:
        return _MINIMUM
    return -value


def wrapping_add(left: int, right: int) -> int:
    low = (left & _LOW_MASK) + (right & _LOW_MASK)
    high = (left >> 32) + (right >> 32) + (low >> 32)
    high = (high + (1 << 31)) % (1 << 32) - (1 << 31)
    return (high << 32) | (low & _LOW_MASK)


def wrapping_sub(left: int, right: int) -> int:
    return wrapping_add(left, wrapping_neg(right))


def wrapping_mul(left: int, right: int) -> int:
    if right == _MINIMUM:
        return _MINIMUM if left & 1 else 0
    if right < 0:
        return wrapping_neg(wrapping_mul(left, wrapping_neg(right)))
    result = 0
    factor = left
    while right > 0:
        if right & 1:
            result = wrapping_add(result, factor)
        factor = wrapping_add(factor, factor)
        right >>= 1
    return result
