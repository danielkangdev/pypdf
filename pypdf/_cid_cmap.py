"""
CMaps that map the character codes of a composite font to CIDs (ISO 32000-2:2020, 9.7.5).

A string that is shown with a composite font is split into character codes, and the CMap in the
/Encoding of the font gives the CID of each code. The CID selects the glyph and its width in /W.
"""

import zipfile
from functools import lru_cache
from pathlib import Path

from ._cmap import _parse_cid_cmap, _parse_embedded_cmap, _predefined_cmap
from .generic import StreamObject

_ARCHIVE = Path(__file__).parent / "_codecs" / "predefined_cmaps.zip"

# The CMaps that give the Unicode text of the CIDs in a character collection, by a prefix of the
# CMaps that use this collection. The Unicode CMaps do not need it: their codes are the text.
_UNICODE_CMAPS = {
    "GB": "UniGB-UTF16-H",
    **dict.fromkeys(("B5", "HKscs", "ETen", "CNS"), "UniCNS-UTF16-H"),
    **dict.fromkeys(("83pv", "90ms", "90pv", "Add", "EUC", "Ext", "H", "V"), "UniJIS-UTF16-H"),
    "KSC": "UniKS-UTF16-H",
}

# Blocks with characters that look like a preferred one: radicals, private use and compatibility ideographs.
_AVOIDED_BLOCKS = ((0x2E80, 0x2FDF), (0xE000, 0xFAFF), (0x2F800, 0x2FA1F), (0xF0000, 0x10FFFF))

_REPLACEMENT_CHARACTER = "\ufffd"


class CIDCMap:
    """
    A CMap that maps character codes to CIDs.

    Font uses strings with one character per character code. The character of a code of one or two
    bytes is chr(code), as in the keys of a /ToUnicode map. A UTF-16 surrogate pair is the character
    that it encodes, and the other codes of more than two bytes get a character in a private use plane.
    """

    def __init__(
        self,
        code_space_ranges: dict[bytes, bytes],
        cids: dict[bytes, int],
        codec: str | None = None,
        unicode_cmap_name: str | None = None,
    ) -> None:
        self.code_space_ranges = code_space_ranges
        self.cids = cids
        self.codec = codec
        self.unicode_cmap_name = unicode_cmap_name
        self._shortest_code = min(map(len, code_space_ranges))
        # Mostly, the first byte tells the length of a code. The other first bytes are left out.
        lengths: dict[int, set[int]] = {}
        for low, high in code_space_ranges.items():
            for first_byte in range(low[0], high[0] + 1):
                lengths.setdefault(first_byte, set()).add(len(low))
        self._lengths = {first_byte: next(iter(items)) for first_byte, items in lengths.items() if len(items) == 1}
        self._first_bytes = {first_byte: min(items) for first_byte, items in lengths.items()}
        self.has_single_byte_space = self._get_code_length(b" ", 0) == 1 and self._shortest_code == 1
        long_codes = sorted(code for code in cids if len(code) > 2 and self._get_supplementary(code) is None)
        self._long_codes = {code: chr(0x100000 + index) for index, code in enumerate(long_codes[:0xFFFE])}
        self._codes_of_long_characters = {character: code for code, character in self._long_codes.items()}

    @property
    def space_character(self) -> str:
        """The character that stands for the code of the space, or an empty string if it is not known."""
        is_known = self.codec is not None or self.unicode_cmap_name is not None
        return " " if is_known and (b" " in self.cids or b"\x00 " in self.cids) else ""

    @staticmethod
    def _get_supplementary(code: bytes) -> str | None:
        """Get the character that a UTF-16 surrogate pair encodes."""
        if len(code) == 4 and 0xD8 <= code[0] <= 0xDB and 0xDC <= code[2] <= 0xDF:
            return code.decode("utf-16-be")
        return None

    def _get_code_length(self, data: bytes, position: int) -> int:
        first_byte = data[position]
        if first_byte in self._lengths:
            return self._lengths[first_byte]
        for low, high in sorted(self.code_space_ranges.items(), key=lambda item: len(item[0])):
            code = data[position:position + len(low)]
            if len(code) == len(low) and all(a <= b <= c for a, b, c in zip(low, code, high, strict=True)):
                return len(low)
        # An invalid code takes as many bytes as the shortest codes that it could belong to
        # (ISO 32000-2:2020, 9.7.6.3).
        return self._first_bytes.get(first_byte, self._shortest_code)

    def split(self, data: bytes) -> list[bytes]:
        """Split the bytes of a shown string into character codes."""
        codes = []
        position = 0
        while position < len(data):
            length = self._get_code_length(data, position)
            codes.append(data[position:position + length])
            position += length
        return codes

    def get_character(self, code: bytes) -> str:
        """Get the character that stands for a character code."""
        if len(code) <= 2:
            return chr(int.from_bytes(code, "big"))
        return self._get_supplementary(code) or self._long_codes.get(code, _REPLACEMENT_CHARACTER)

    def decode(self, data: bytes) -> str:
        """Split the bytes of a shown string into character codes, with one character per code."""
        codes = self.split(data)
        # The string may end within a code.
        incomplete = bool(codes) and len(codes[-1]) < self._get_code_length(codes[-1], 0)
        characters = "".join(map(self.get_character, codes[:-1] if incomplete else codes))
        return characters + _REPLACEMENT_CHARACTER if incomplete else characters

    def get_widths(self, cid_widths: dict[str, float]) -> dict[str, float]:
        """Get the widths by the character that stands for a code, from the widths by chr(CID)."""
        return {
            self.get_character(code): cid_widths[chr(cid)]
            for code, cid in self.cids.items()
            if chr(cid) in cid_widths
        }

    def get_text(self, character: str) -> str:
        """
        Get the text of a character code without a /ToUnicode map.

        Args:
            character: The character that stands for the code.

        Returns:
            The text of the code in a predefined CMap. This is the character itself for an embedded
            CMap, which does not tell the text.

        """
        if self.codec is None and self.unicode_cmap_name is None:
            return character
        return _get_text(self, character)

    def _get_code(self, character: str) -> bytes | None:
        if character in self._codes_of_long_characters:
            return self._codes_of_long_characters[character]
        value = ord(character)
        if value > 0xFFFF:
            return character.encode("utf-16-be")
        if value <= 0xFF and self._shortest_code == 1:
            return bytes([value])
        return value.to_bytes(2, "big")


@lru_cache(maxsize=10_000)
def _get_text(cmap: CIDCMap, character: str) -> str:
    code = cmap._get_code(character)
    if character == _REPLACEMENT_CHARACTER or code is None:
        return _REPLACEMENT_CHARACTER
    if cmap.codec:
        try:
            text = code.decode(cmap.codec, "surrogatepass")
            if len(text) == 1:
                return text
        except UnicodeDecodeError:
            pass
    if cmap.unicode_cmap_name and code in cmap.cids:
        # The Unicode CMaps do not have the CIDs of all half-width glyphs, but all CMaps with
        # single-byte codes have ASCII there.
        text = chr(code[0]) if len(code) == 1 and 0x20 <= code[0] < 0x7F else _REPLACEMENT_CHARACTER
        return _get_unicode_by_cid(cmap.unicode_cmap_name).get(cmap.cids[code], text)
    return _REPLACEMENT_CHARACTER


@lru_cache(maxsize=4)
def _get_unicode_by_cid(unicode_cmap_name: str) -> dict[int, str]:
    """Invert a Unicode CMap. A CID with several characters gets the first one that is not a lookalike."""
    cmap = get_predefined_cid_cmap(unicode_cmap_name)
    assert cmap is not None, "mypy"
    characters: dict[int, str] = {}
    lookalikes: dict[int, str] = {}
    for code, cid in sorted(cmap.cids.items()):
        character = code.decode("utf-16-be", "surrogatepass")
        is_lookalike = any(first <= ord(character) <= last for first, last in _AVOIDED_BLOCKS)
        (lookalikes if is_lookalike else characters).setdefault(cid, character)
    return lookalikes | characters


@lru_cache(maxsize=16)
def get_predefined_cid_cmap(name: str) -> CIDCMap | None:
    """Get a predefined CMap by its name without the slash, or None if pypdf does not have it."""
    with zipfile.ZipFile(_ARCHIVE) as archive:
        try:
            data = archive.read(name)
        except KeyError:
            return None
    code_space_ranges, cids, base_name = _parse_cid_cmap(data)
    if base_name and (base := get_predefined_cid_cmap(base_name)):
        code_space_ranges = base.code_space_ranges | code_space_ranges
        cids = base.cids | cids
    if name.startswith("Uni"):
        return CIDCMap(code_space_ranges, cids, codec="utf-16-be")
    codec = _predefined_cmap.get(f"/{name}")
    unicode_cmap_name = next(cmap for prefix, cmap in _UNICODE_CMAPS.items() if name.startswith(prefix))
    return CIDCMap(
        code_space_ranges, cids, codec=None if codec == "utf-16-be" else codec, unicode_cmap_name=unicode_cmap_name
    )


def get_cid_cmap(encoding: object) -> CIDCMap | None:
    """
    Get the CMap of a composite font.

    Args:
        encoding: The resolved /Encoding of the font.

    Returns:
        The CMap. None if the codes are the CIDs, as in Identity-H, or if the CMap is not usable.

    """
    if isinstance(encoding, StreamObject):
        parsed = _parse_embedded_cmap(encoding)
        code_space_ranges, cids = parsed["codespacerange"], parsed["cids"]
        if parsed["base"] in ("Identity", "Identity-H", "Identity-V"):
            code_space_ranges = {b"\x00\x00": b"\xff\xff"} | code_space_ranges
            cids = {cid.to_bytes(2, "big"): cid for cid in range(0x10000)} | cids
        elif parsed["base"] and (base := get_predefined_cid_cmap(parsed["base"])):
            code_space_ranges = base.code_space_ranges | code_space_ranges
            return CIDCMap(
                code_space_ranges, base.cids | cids, codec=base.codec, unicode_cmap_name=base.unicode_cmap_name
            )
        return CIDCMap(code_space_ranges, cids) if code_space_ranges and cids else None
    if isinstance(encoding, str) and not encoding.startswith("/Identity"):
        return get_predefined_cid_cmap(encoding[1:])
    return None
