# SPDX-FileCopyrightText: 2026 ARMSX2 Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Search and compare immutable PINE captures in the current session."""

from array import array
from bisect import bisect_left
from collections import OrderedDict
from dataclasses import dataclass, replace
import hashlib
import json
import math
import re
import secrets
import struct
from threading import RLock


_MIB = 1 << 20
_SPACE = {"ee.ram": 128 * _MIB, "iop.ram": 8 * _MIB}
_FORMAT = dict(zip("u8 i8 u16 i16 u32 i32 u64 i64 f32 f64".split(), "BbHhIiQqfd"))
_STRUCT = {name: struct.Struct("<" + fmt) for name, fmt in _FORMAT.items()}
_EPS = _STRUCT["f32"].unpack(_STRUCT["f32"].pack(1e-5))[0]
_LITERAL = {"eq", "ne", "gt", "ge", "lt", "le"}
_PREVIOUS = {"changed": "ne", "unchanged": "eq", "increased": "gt", "decreased": "lt"}
_DELTA = {"increasedBy", "decreasedBy", "changedBy"}


def _check(ok, error):
    if not ok:
        raise ValueError(error)


def _int(value, low, high):
    _check(type(value) is int and low <= value <= high, "integer out of range")
    return value


def _text(value, limit=128, *, empty=False):
    _check(isinstance(value, str) and (empty or value) and "\0" not in value and
           len(value.encode()) <= limit, "invalid text or length")
    return value


def _address(value):
    _check(isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{8}", value), "expected eight hex digits")
    return int(value, 16)


def _hex(value):
    _check(isinstance(value, str) and 0 < len(value) <= 512 and
           re.fullmatch("(?:[0-9A-Fa-f]{2})+", value), "invalid hex bytes")
    return bytes.fromhex(value)


def _word(value):
    return f"{value:08x}"


def _typed(kind):
    if _text(kind, 32).endswith("*") and kind[:-1] in _STRUCT:
        return "u32", 1
    match = re.fullmatch(r"(\w+)(?:\[([1-9][0-9]{0,6})\])?", kind)
    _check(match and match[1] in _STRUCT, "unknown type")
    return match[1], int(match[2] or 1)


def _literal(kind, value):
    if kind == "bytes":
        return _hex(value)
    if kind == "text":
        _check(isinstance(value, str) and 0 < len(value.encode()) <= 256, "invalid UTF-8 length")
        return value.encode()
    if isinstance(value, str):
        _text(value, 64)
        if kind.startswith("f"):
            value = float(value)
        else:
            value = int(value, 16 if value.lower().lstrip("+-").startswith("0x") else 10)
    _check(type(value) in (int, float) and math.isfinite(value), "expected finite number")
    fmt = _STRUCT[kind]
    return fmt.unpack(fmt.pack(value))[0]


def _compare(kind, op, actual, target):
    if kind in ("f32", "f64"):
        if kind == "f32" and abs(target) > 3.4028234663852886e38:
            # A delta outside the finite host range cannot match a finite float.
            return op == "ne"
        lower, upper = target - _EPS, target + _EPS
        if kind == "f32":
            fmt = _STRUCT[kind]
            lower, upper = fmt.unpack(fmt.pack(lower))[0], fmt.unpack(fmt.pack(upper))[0]
        equal = lower < actual < upper
    else:
        lower = upper = target
        equal = actual == target
    if op == "eq":
        return equal
    if op == "ne":
        return not equal
    if op in ("ge", "le") and equal:
        return True
    return actual > upper if op in ("gt", "ge") else actual < lower


def _matches(kind, op, value, old, literal, mask, wrap):
    if mask is not None:
        value = int.from_bytes(value, "little") & mask
        if old is not None:
            old = int.from_bytes(old, "little") & mask
        if literal is not None:
            literal = int.from_bytes(literal, "little") & mask
    if op in _LITERAL:
        return _compare(kind, op, value, literal)
    if op in _PREVIOUS:
        return _compare(kind, _PREVIOUS[op], value, old)
    if wrap:
        modulus = 1 << (_STRUCT[kind].size * 8)
        up = (value - old) % modulus == literal
        down = (old - value) % modulus == literal
    else:
        up = _compare(kind, "eq", value, old + literal)
        down = _compare(kind, "eq", value, old - literal)
    return (op != "decreasedBy" and up) or (op != "increasedBy" and down)


def _value(data, kind):
    if kind in _STRUCT:
        value = _STRUCT[kind].unpack(data)[0]
        if isinstance(value, float) and not math.isfinite(value):
            value = "nonfinite host float"
        elif isinstance(value, int) and abs(value) >= 1 << 53:
            value = str(value)
    elif kind == "text":
        value = data.decode("utf-8", errors="replace")
    else:
        value = data.hex()
    return value


def _iop_offset(address):
    # Only the low, cached and uncached RAM windows are direct. The high
    # 6 MiB of each window depend on whether expanded RAM is enabled.
    for base in (0, 0x80000000, 0xa0000000):
        if base <= address < base + 8 * _MIB:
            return address - base
    return None


@dataclass(frozen=True)
class _Capture:
    key: str
    at: str
    space: str
    start: int
    data: bytes
    valid: bytes | None
    digest: str
    virtual: int | None = None

    @property
    def end(self):
        return self.start + len(self.data)

    @property
    def region(self):
        return self.space, self.start, self.end, self.at.split(".")[0]

    def location(self, address, *, physical=False, offsets=False):
        """Resolve against this image only. The caller checks the full width."""
        if physical:
            return address, "physical"
        if self.virtual is not None and self.virtual <= address < self.virtual + len(self.data):
            return self.start + address - self.virtual, "verified"
        if self.space == "iop.ram":
            direct = _iop_offset(address)
            if direct is not None and self.iop_capacity() == 2 * _MIB:
                direct %= 2 * _MIB
            return direct, "iopDirect"
        if offsets and self.virtual is None:
            return address, "offset"
        return None, None

    def iop_capacity(self):
        if self.end > 2 * _MIB:
            return 8 * _MIB
        if self.virtual is not None and _iop_offset(self.virtual) != self.start:
            return 2 * _MIB
        return None

    def check_mapping(self, old):
        if self.space == "iop.ram":
            a, b = self.iop_capacity(), old.iop_capacity()
            _check(not a or not b or a == b, "conflicting IOP RAM sizes at the same stop")
        if self.virtual is None or old.virtual is None:
            return
        # Even disjoint slices of one translated page must agree on its base.
        first = max(self.virtual, old.virtual)
        last = min(self.virtual + len(self.data), old.virtual + len(old.data)) - 1
        if first >> 12 <= last >> 12:
            _check(self.virtual - self.start == old.virtual - old.start, "conflicting mappings at the same stop")

    def available(self, address, size):
        offset = address - self.start
        return (0 <= offset and 0 < size <= len(self.data) - offset and
                (self.valid is None or self.valid.find(b"\0", offset, offset + size) == -1))

    def read(self, address, size):
        _check(self.available(address, size), "outside captured valid memory")
        offset = address - self.start
        return self.data[offset:offset + size]

    def pointer(self, address):
        source = _address(address) & ~3
        return _word(source), int.from_bytes(self.read(source, 4), "little")

    def row(self, address, kind, width, reverse=False):
        raw = self.read(address, width)
        data = raw[::-1] if reverse else raw
        value = _value(data, kind)
        return {"address": _word(address), "raw": raw.hex(), "value": value}


@dataclass(frozen=True)
class _Scan:
    capture: _Capture
    kind: str
    width: int
    positions: range | array
    invalid: int = 0
    rejected: int = 0
    mask: int | None = None
    comparison: str = "unknown"
    previous: str | None = None
    wrap: bool = False


def _filter(c, kind, width, positions, compare, value, prior, mask, wrap, overlap, cancelled):
    if cancelled():
        raise ValueError("scan cancelled")
    if compare == "unknown" and c.valid is None and overlap:
        return _Scan(c, kind, width, positions, mask=mask)
    found = array("I")
    invalid = 0
    next_allowed = c.start
    fmt = _STRUCT.get(kind)

    def get(image, offset):
        if fmt:
            return fmt.unpack_from(image.data, offset)[0]
        return image.data[offset:offset + width]

    for i, address in enumerate(positions):
        if not i % 4096 and cancelled():
            raise ValueError("scan cancelled")
        if address < next_allowed:
            continue
        if c.valid is not None and not c.available(address, width):
            invalid += 1
            continue
        offset = address - c.start
        if compare != "unknown":
            old = get(prior, offset) if prior else None
            if not _matches(kind, compare, get(c, offset), old, value, mask, wrap):
                continue
        _check(len(found) < 16 * _MIB, "candidate quota exceeded, narrow the range")
        found.append(address)
        if not overlap:
            next_allowed = address + width
    if len(found) == len(positions):
        found = positions
    return _Scan(c, kind, width, found, invalid, len(positions) - invalid - len(found), mask)


class Workspace:
    def __init__(self):
        self._lock = RLock()
        self._closed = False
        self._images = {}
        self._scans = {}
        self._cursors = OrderedDict()

    def close(self):
        with self._lock:
            self._closed = True
            self._images.clear()
            self._scans.clear()
            self._cursors.clear()

    def capture(self, at, space, address, data, *, valid=None, virtual=None):
        """Capture physical bytes. Only the stopped reader supplies a verified virtual base."""
        with self._lock:
            _check(not self._closed, "closed workspace")
            _check(re.fullmatch(r"[1-9][0-9]{0,9}\.[1-9][0-9]{0,9}", _text(at, 21)) and
                   all(int(i) <= 0xffffffff for i in at.split(".")), "invalid stop")
            base = _address(address)
            _check(isinstance(space, str) and space in _SPACE and isinstance(data, bytes)
                   and 0 < len(data) <= _SPACE[space] - base, "invalid capture range")
            guest = None
            if virtual is not None:
                guest = _address(virtual)
                _check(guest + len(data) <= 1 << 32 and (guest - base) % 4096 == 0, "invalid translated range")
                if space == "iop.ram":
                    direct = _iop_offset(guest)
                    _check(direct is not None and (direct == base or
                           (direct % (2 * _MIB) == base and base + len(data) <= 2 * _MIB)),
                           "invalid IOP RAM translation")
            _check(valid is None or (isinstance(valid, bytes) and len(valid) == len(data) and
                                    valid.count(0) + valid.count(1) == len(valid)), "invalid validity map")
            if valid is not None and 0 not in valid:
                valid = None
            usage = sum(len(c.data) + len(c.valid or b"") for c in self._images.values())
            _check(len(self._images) < 256 and usage + len(data) + len(valid or b"") <= 128 * _MIB,
                   "capture quota exceeded")
            if valid is not None:
                redacted = bytearray(data)
                for missing in re.finditer(b"\x00+", valid):
                    redacted[missing.start():missing.end()] = bytes(missing.end() - missing.start())
                data = bytes(redacted)
            digest = hashlib.sha256(data)
            if valid is not None:
                digest.update(valid)
            key = secrets.token_hex(16)
            image = _Capture(key, at, space, base, data, valid, digest.hexdigest(), guest)
            # Re-reading a stopped address must give one value. A missing byte in
            # either capture makes no assertion about the other capture's value.
            for old in self._images.values():
                if old.at != at or old.space != space:
                    continue
                image.check_mapping(old)
                start, end = max(base, old.start), min(base + len(data), old.end)
                if start >= end:
                    continue
                a = data[start - base:end - base]
                b = old.data[start - old.start:end - old.start]
                if a != b:
                    _check((valid is not None or old.valid is not None) and
                           all(x == y or (valid is not None and not valid[i - base]) or
                               (old.valid is not None and not old.valid[i - old.start])
                               for i, (x, y) in enumerate(zip(a, b), start)),
                           "conflicting bytes at the same stop")
            self._images[key] = image
            meta = dict(capture=key, space=space, at=at, address=address, size=len(data), sha256=image.digest)
            if guest is not None:
                meta["virtual"] = _word(guest)
            return meta

    def run(self, op, args, *, cancelled=lambda: False):
        with self._lock:
            _check(not self._closed, "closed workspace")
            args = args.copy()
            if op == "page":
                return self._page(**args)
            if op == "exclude":
                return self._exclude(**args)
            capture = self._images.get(args.pop("capture", None))
            _check(capture, "unknown capture")
            if op in ("search", "refine"):
                return self._scan(capture, op, cancelled, **args)
            if op == "inspect":
                return self._inspect(capture, **args)
            if op == "follow":
                return self._follow(capture, **args)
            raise ValueError("unknown analysis operation")

    def _scan(self, c, op, cancelled, *, compare="eq", type=None, value=None, stride=None,
              start=None, end=None, search=None, overlap=True, mask=None, wrap=False,
              width=None, radix=None, limit=5):
        _check(isinstance(wrap, bool) and isinstance(overlap, bool), "expected boolean flags")
        prior = None
        if op == "refine":
            previous = self._scans.get(search)
            _check(previous and previous.capture.region == c.region, "stale search or mismatched capture")
            _check(all(x is None for x in (type, stride, start, end, mask, width)) and overlap,
                   "refine inherits the original type and region")
            prior = previous.capture
            type, width, mask, positions = previous.kind, previous.width, previous.mask, previous.positions
            _check(compare in _LITERAL | _DELTA | _PREVIOUS.keys(), "invalid refinement")
        else:
            _check(search is None and compare in _LITERAL | {"unknown"}, "invalid initial comparison")
            _check(type in _STRUCT or type in ("bytes", "text"), "unknown search type")
        binary = type in ("bytes", "text")
        if binary:
            _check(compare in ("eq", "ne", "unknown", "changed", "unchanged"), "invalid byte comparison")
        _check(not wrap or (compare in _DELTA and not type.startswith("f")), "invalid wrap policy")
        if radix is not None:
            _check(isinstance(value, str) and radix in (2, 8, 10, 16) and type[0] in ("u", "i"),
                   "radix requires an integer string")
            value = int(_text(value, 128), radix)
        if type == "bytes" and isinstance(value, str) and "?" in value:
            _check(not prior and mask is None and len(value) <= 512 and
                   re.fullmatch(r"(?:[a-fA-F0-9]{2}|\?\?)+", value), "invalid wildcard pattern")
            mask = "".join("00" if value[i] == "?" else "ff" for i in range(0, len(value), 2))
            value = value.replace("??", "00")
        if compare in _LITERAL or compare in _DELTA:
            value = _literal(type, value)
            if compare in _DELTA:
                _check(value >= 0, "expected nonnegative delta")
        else:
            _check(value is None, "comparison takes no literal")
        if not prior:
            if binary:
                if value is not None:
                    _check(width is None, "width inferred from value")
                    width = len(value)
                _int(width, 1, 256)
                if mask is not None:
                    bits = _hex(mask)
                    _check(len(bits) == width, "mask length differs")
                    mask = int.from_bytes(bits, "little")
            else:
                _check(mask is None and width is None, "unexpected width or mask")
                width = _STRUCT[type].size
            lo = c.start if start is None else _address(start)
            hi = c.end if end is None else _address(end)
            _check(c.start <= lo < hi <= c.end, "invalid search interval")
            step = (1 if binary else width) if stride is None else _int(stride, 1, 0xffffffff)
            positions = range(lo, hi - width + 1, step)
        if binary and value is not None:
            _check(len(value) == width, "literal length differs")
        result = _filter(c, type, width, positions, compare, value, prior, mask, wrap, overlap, cancelled)
        return self._store(replace(result, comparison=compare, previous=search, wrap=wrap), limit)

    def _store(self, scan, limit):
        _int(limit, 1, 32)
        arrays = {id(s.positions): s.positions for s in (*self._scans.values(), scan)
                  if isinstance(s.positions, array)}
        _check(len(self._scans) < 256 and 4 * sum(map(len, arrays.values())) <= 128 * _MIB,
               "result quota exceeded")
        search = secrets.token_hex(16)
        self._scans[search] = scan
        return self._page(search, limit=limit)

    def _exclude(self, search, address, limit=5):
        old = self._scans.get(search)
        _check(old, "unknown search")
        addr = _address(address)
        index = bisect_left(old.positions, addr)
        _check(index < len(old.positions) and old.positions[index] == addr, "not a candidate")
        _check(len(old.positions) <= 16 * _MIB, "candidate quota exceeded")
        positions = array("I", old.positions)
        del positions[index]
        return self._store(_Scan(old.capture, old.kind, old.width, positions, rejected=1, mask=old.mask,
                                 comparison="exclude", previous=search), limit)

    def _page(self, search, cursor=None, limit=5):
        scan = self._scans.get(search)
        _check(scan, "unknown search")
        def row(i):
            address = scan.positions[i]
            result = scan.capture.row(address, scan.kind, scan.width)
            if scan.previous:
                result["previousRaw"] = self._scans[scan.previous].capture.read(address, scan.width).hex()
            return result
        fields = dict(compare=scan.comparison, width=scan.width, at=scan.capture.at, space=scan.capture.space)
        if scan.previous:
            fields["previous"] = scan.previous
        if scan.mask is not None:
            fields["mask"] = scan.mask.to_bytes(scan.width, "little").hex()
        if scan.comparison in _DELTA:
            fields["wrap"] = scan.wrap
        if scan.kind in ("f32", "f64"):
            fields["hostTolerance"] = _EPS
        return self._rows(("search", search), cursor, limit, len(scan.positions), row,
                          search=search, capture=scan.capture.key, type=scan.kind,
                          invalid=scan.invalid, rejected=scan.rejected, **fields)

    def _rows(self, key, cursor, limit, total, row, **fields):
        _int(limit, 1, 32)
        first = 0
        if cursor is not None:
            saved = self._cursors.get(cursor)
            _check(saved and saved[0] == key, "stale or mismatched cursor")
            first = saved[1]
        rows = []
        used = len(json.dumps(fields)) + 180
        for i in range(first, min(total, first + limit)):
            item = row(i)
            used += len(json.dumps(item)) + 2
            if used > 4096:
                _check(rows, "row exceeds reply limit")
                break
            rows.append(item)
        end = first + len(rows)
        if end < total:
            token = secrets.token_hex(16)
            self._cursors[token] = (key, end)
            if len(self._cursors) > 256:
                self._cursors.popitem(last=False)
            fields["cursor"] = token
        return dict(fields, total=total, omitted=total - len(rows), offset=first, rows=rows, complete=True)

    def _inspect(self, c, address, type="u8", count=1, reverse=False, cursor=None, limit=5):
        _check(isinstance(reverse, bool), "reverse must be a boolean")
        addr = _address(address)
        _int(count, 1, _MIB)
        if type in ("bytes", "text"):
            _int(count, 1, 256)
            width, count = count, 1
        else:
            kind, elements = _typed(type)
            _check(count == 1 or elements == 1, "nested counts")
            type, width, count = kind, _STRUCT[kind].size, count * elements
        _check(c.available(addr, count * width), "invalid inspection range")
        key = ("inspect", c.key, addr, type, count, width, reverse)
        return self._rows(key, cursor, limit, count, lambda i: c.row(addr + i * width, type, width, reverse),
                          capture=c.key, type=type, reverse=reverse)

    def _locate(self, c, target, address, size, *, physical=False, virtual=False):
        dest = c if target is None else self._images.get(target)
        _check(dest and dest.at == c.at and dest.space == c.space, "target capture and source mismatch")
        offset, kind = dest.location(address, physical=physical, offsets=dest is c and not virtual)
        _check(offset is not None and dest.available(offset, size), "invalid or uncaptured destination")
        result = dict(capture=dest.key, address=_word(offset), resolution=kind)
        if target is not None:
            result.update(sourceCapture=c.key, space=c.space, at=c.at)
        if kind in ("verified", "iopDirect"):
            result["virtual"] = _word(address)
        return result

    def _follow(self, c, address, targetCapture=None):
        source, value = c.pointer(address)
        return dict(self._locate(c, targetCapture, value, 1), source=source)
