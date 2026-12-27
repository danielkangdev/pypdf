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

# The CMaps that give the text of the CIDs in the character collections of Adobe: the Unicode CMap,
# and one whose single-byte codes are the half-width glyphs, which the Unicode CMap does not have.
_COLLECTION_CMAPS = {
    "GB1": ("UniGB-UTF16-H", "GBK-EUC-H"),
    "CNS1": ("UniCNS-UTF16-H", "ETen-B5-H"),
    "Japan1": ("UniJIS-UTF16-H", "90ms-RKSJ-H"),
    "Korea1": ("UniKS-UTF16-H", "KSCms-UHC-HW-H"),
}
# The character collection by a prefix of the CMaps that use it. The Unicode CMaps do not need it:
# their codes are the text.
_COLLECTIONS = {
    "GB": "GB1",
    **dict.fromkeys(("B5", "HKscs", "ETen", "CNS"), "CNS1"),
    **dict.fromkeys(("83pv", "90ms", "90pv", "Add", "EUC", "Ext", "H", "V"), "Japan1"),
    "KSC": "Korea1",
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
        collection: str | None = None,
        base: "CIDCMap | None" = None,
    ) -> None:
        """
        Initialize the CMap.

        Args:
            code_space_ranges: The upper bounds of the code space ranges by their lower bounds.
            cids: The CIDs by the character codes, including those of the base.
            codec: The Python codec that decodes the character codes.
            collection: The character collection of the CIDs, for the text of codes without a codec.
            base: The predefined CMap that this CMap is based on. It tells the text of the codes that
                this CMap does not change, and of glyphs without a character of their own, such as
                those for vertical writing.

        """
        self.code_space_ranges = code_space_ranges
        self.cids = cids
        self.codec = codec
        self.collection = collection
        self.base = base
        self._texts: dict[str, str] = {}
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
        return " " if self._knows_text and (b" " in self.cids or b"\x00 " in self.cids) else ""

    @property
    def _knows_text(self) -> bool:
        return self.codec is not None or self.collection is not None or self.base is not None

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
            The text of the code, or the character itself if neither the CMap nor the character
            collection of the font tells the text.

        """
        if not self._knows_text:
            return character
        if character not in self._texts:
            self._texts[character] = self._find_text(character)
        return self._texts[character]

    def _find_text(self, character: str) -> str:
        code = self._get_code(character)
        if character == _REPLACEMENT_CHARACTER or code is None:
            return _REPLACEMENT_CHARACTER
        cid = self.cids.get(code)
        base_text = self.base.get_text(self.base.get_character(code)) if self.base else _REPLACEMENT_CHARACTER
        if self.base and self.base.cids.get(code) == cid:
            return base_text
        if self.codec:
            try:
                text = code.decode(self.codec, "surrogatepass")
                if len(text) == 1:
                    return text
            except UnicodeDecodeError:
                pass
        if self.collection and cid is not None:
            return _get_text_by_cid(self.collection).get(cid, base_text)
        return base_text

    def _get_code(self, character: str) -> bytes | None:
        if character in self._codes_of_long_characters:
            return self._codes_of_long_characters[character]
        value = ord(character)
        if value > 0xFFFF:
            return character.encode("utf-16-be")
        if value <= 0xFF and self._shortest_code == 1:
            return bytes([value])
        return value.to_bytes(2, "big")


@lru_cache(maxsize=4)
def _get_text_by_cid(collection: str) -> dict[int, str]:
    """
    Get the text of the CIDs in a character collection.

    A CID with several characters gets the first one that is not a lookalike.
    """
    unicode_cmap, half_width_cmap = map(get_predefined_cid_cmap, _COLLECTION_CMAPS[collection])
    assert unicode_cmap is not None, "mypy"
    assert half_width_cmap is not None, "mypy"
    characters: dict[int, str] = {}
    lookalikes: dict[int, str] = {}
    for code, cid in sorted(unicode_cmap.cids.items()):
        character = code.decode("utf-16-be", "surrogatepass")
        is_lookalike = any(first <= ord(character) <= last for first, last in _AVOIDED_BLOCKS)
        (lookalikes if is_lookalike else characters).setdefault(cid, character)
    half_width = {
        cid: code.decode(half_width_cmap.codec or "ascii", "replace")
        for code, cid in half_width_cmap.cids.items()
        if len(code) == 1 and code != b"\xa0"  # cp932 has a private use character there.
    }
    return half_width | lookalikes | characters


def _get_collection(name: str) -> str | None:
    """Get the character collection of a predefined CMap, or None for the Unicode CMaps."""
    return next((collection for prefix, collection in _COLLECTIONS.items() if name.startswith(prefix)), None)


@lru_cache(maxsize=16)
def get_predefined_cid_cmap(name: str) -> CIDCMap | None:
    """Get a predefined CMap by its name without the slash, or None if pypdf does not have it."""
    with zipfile.ZipFile(_ARCHIVE) as archive:
        try:
            data = archive.read(name)
        except KeyError:
            return None
    code_space_ranges, cids, base_name = _parse_cid_cmap(data)
    base = get_predefined_cid_cmap(base_name) if base_name else None
    if base:
        code_space_ranges = base.code_space_ranges | code_space_ranges
        cids = base.cids | cids
    if name.startswith("Uni"):
        return CIDCMap(code_space_ranges, cids, codec="utf-16-be")
    codec = _predefined_cmap.get(f"/{name}")
    codec = None if codec == "utf-16-be" else codec
    if base and name.endswith("V"):
        # A glyph for vertical writing has the text of the horizontal one.
        return CIDCMap(code_space_ranges, cids, codec=codec, base=base)
    return CIDCMap(code_space_ranges, cids, codec=codec, collection=_get_collection(name))


def get_cid_cmap(encoding: object, collection: object = None) -> CIDCMap | None:
    """
    Get the CMap of a composite font.

    Args:
        encoding: The resolved /Encoding of the font.
        collection: The /Ordering in the /CIDSystemInfo of the font. It tells the text of an embedded
            CMap (ISO 32000-2:2020, 9.10.2).

    Returns:
        The CMap. None if the codes are the CIDs, as in Identity-H, or if the CMap is not usable.

    """
    if isinstance(encoding, StreamObject):
        collection = collection if isinstance(collection, str) and collection in _COLLECTION_CMAPS else None
        parsed = _parse_embedded_cmap(encoding)
        code_space_ranges, cids = parsed["codespacerange"], parsed["cids"]
        if parsed["base"] in ("Identity", "Identity-H", "Identity-V"):
            code_space_ranges = {b"\x00\x00": b"\xff\xff"} | code_space_ranges
            cids = {cid.to_bytes(2, "big"): cid for cid in range(0x10000)} | cids
        elif parsed["base"] and (base := get_predefined_cid_cmap(parsed["base"])):
            code_space_ranges = base.code_space_ranges | code_space_ranges
            return CIDCMap(
                code_space_ranges, base.cids | cids, collection=_get_collection(parsed["base"]) or collection, base=base
            )
        return CIDCMap(code_space_ranges, cids, collection=collection) if code_space_ranges and cids else None
    if isinstance(encoding, str) and not encoding.startswith("/Identity"):
        return get_predefined_cid_cmap(encoding[1:])
    return None
