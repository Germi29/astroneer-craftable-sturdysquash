#!/usr/bin/env python3
"""
Craftable Sturdysquash Mod Builder for Astroneer (UE 4.27 / AstroModIntegrator v2).

Extracts the exact Sturdysquash Seed ItemType asset from your installed Astroneer
pakchunk0-WindowsNoEditor.pak, patches its ConstructionRecipe to cost the chosen
resource (default: 1 Organic), writes a UE4 PAK v4 mod with AstroModIntegrator
metadata.json injecting the seed into the Backpack Printer, and builds a ready-to-import
r2modman / Thunderstore .zip package.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import zipfile
import zlib
from pathlib import Path
from typing import Dict, Tuple

MOD_ID = "CraftableSturdysquash"
MOD_NAME = "Craftable Sturdysquash"
MOD_AUTHOR = "MaNaM"
MOD_VERSION = "1.0.0"
GAME_BUILD = "1.45.1.0"
WEBSITE_URL = "https://github.com/Germi29/astroneer-craftable-sturdysquash"
MOD_DESCRIPTION = (
    "Allows crafting Sturdysquash Seeds in the Backpack Printer for 1 Organic. "
    "Works on both new and existing saves (Base Game & Glitchwalkers)."
)

DEFAULT_GAME_PAKS = [
    Path(r"C:\Program Files (x86)\Steam\steamapps\common\ASTRONEER\Astro\Content\Paks\pakchunk0-WindowsNoEditor.pak"),
    Path(r"D:\SteamLibrary\steamapps\common\ASTRONEER\Astro\Content\Paks\pakchunk0-WindowsNoEditor.pak"),
    Path(r"E:\SteamLibrary\steamapps\common\ASTRONEER\Astro\Content\Paks\pakchunk0-WindowsNoEditor.pak"),
]

STURDYSQUASH_IT_PATH = "Astro/Content/Scenarios/Limited/Pumpkins/Pumpkin_Seed_Offspring_01_IT"
STURDYSQUASH_IT_GAME_PATH = "/Game/Scenarios/Limited/Pumpkins/Pumpkin_Seed_Offspring_01_IT"
STURDYSQUASH_BP_GAME_PATH = "/Game/Scenarios/Limited/Pumpkins/Pumpkin_Seed_Offspring_01_BP"

# Built-in map of common Astroneer resources -> relative asset path under Astro/Content/
RESOURCE_MAP = {
    "organic": "Items/ItemTypes/Minables/Organic",
    "compound": "Items/ItemTypes/Minables/Compound",
    "resin": "Items/ItemTypes/Minables/Resin",
    "clay": "Items/ItemTypes/Minables/Clay",
    "quartz": "Items/ItemTypes/Minables/Quartz",
    "ammonium": "Items/ItemTypes/Minables/Ammonium",
    "graphite": "Items/ItemTypes/Minables/Graphite",
    "carbon": "Items/ItemTypes/Smelted/Carbon",
}


class PakV11Reader:
    """Minimal pure-Python reader for UE4.27 PAK v11 (Zlib / uncompressed)."""

    def __init__(self, pak_path: Path):
        self.pak_path = pak_path
        self.f = open(pak_path, "rb")
        self.f.seek(0, os.SEEK_END)
        size = self.f.tell()

        found = None
        for footer_size in (221, 205, 204, 188):
            if size < footer_size:
                continue
            self.f.seek(size - footer_size)
            footer = self.f.read(footer_size)
            magic_off = footer.find(b"\xe1\x12\x6f\x5a")
            if magic_off != -1:
                ver, idx_off, idx_size = struct.unpack_from("<IQQ", footer, magic_off + 4)
                found = (ver, idx_off, idx_size, footer, magic_off)
                break
        if not found:
            raise RuntimeError(f"Could not find UE4 PAK footer in {pak_path}")

        self.version, idx_off, idx_size, footer, magic_off = found
        if self.version < 10:
            raise RuntimeError(f"Expected PAK v10/v11 for game pak, got v{self.version}")

        comp_off = magic_off + 44
        self.compression_methods = [
            footer[comp_off + i * 32 : comp_off + (i + 1) * 32].split(b"\x00", 1)[0].decode("ascii", "replace")
            for i in range(5)
        ]

        self.f.seek(idx_off)
        idx = self.f.read(idx_size)
        pos = 0
        self.mount_point, pos = self._read_fstring(idx, pos)
        pos += 4  # entry count
        pos += 8  # path hash seed
        (has_ph,) = struct.unpack_from("<I", idx, pos)
        pos += 4
        if has_ph:
            pos += 36
        (has_fd,) = struct.unpack_from("<I", idx, pos)
        pos += 4
        if not has_fd:
            raise RuntimeError("PAK does not contain FullDirectoryIndex")
        fd_off, fd_size = struct.unpack_from("<QQ", idx, pos)
        pos += 36
        (enc_size,) = struct.unpack_from("<I", idx, pos)
        pos += 4
        self.encoded_entries = idx[pos : pos + enc_size]

        self.f.seek(fd_off)
        fd = self.f.read(fd_size)
        fp = 0
        (dir_count,) = struct.unpack_from("<I", fd, fp)
        fp += 4
        self.files: Dict[str, int] = {}
        for _ in range(dir_count):
            dname, fp = self._read_fstring(fd, fp)
            (fcount,) = struct.unpack_from("<I", fd, fp)
            fp += 4
            for _ in range(fcount):
                fname, fp = self._read_fstring(fd, fp)
                (eoff,) = struct.unpack_from("<I", fd, fp)
                fp += 4
                self.files[dname + fname] = eoff

    @staticmethod
    def _read_fstring(buf: bytes, p: int) -> Tuple[str, int]:
        (n,) = struct.unpack_from("<i", buf, p)
        p += 4
        if n == 0:
            return "", p
        if n > 0:
            return buf[p : p + n - 1].decode("utf-8", "replace"), p + n
        return buf[p : p + (-n - 1) * 2].decode("utf-16-le", "replace"), p + (-n) * 2

    def extract(self, rel_path: str) -> bytes:
        if rel_path not in self.files:
            raise FileNotFoundError(f"Asset not found in pak: {rel_path}")
        eo = self.files[rel_path]
        (flags,) = struct.unpack_from("<I", self.encoded_entries, eo)
        ep = eo + 4
        comp_method = (flags >> 23) & 0x3F
        is_off_32 = (flags >> 31) & 1
        is_uncomp_32 = (flags >> 30) & 1
        is_size_32 = (flags >> 29) & 1
        block_count = (flags >> 6) & 0xFFFF

        if is_off_32:
            (offset,) = struct.unpack_from("<I", self.encoded_entries, ep)
            ep += 4
        else:
            (offset,) = struct.unpack_from("<Q", self.encoded_entries, ep)
            ep += 8

        if is_uncomp_32:
            (uncomp_size,) = struct.unpack_from("<I", self.encoded_entries, ep)
            ep += 4
        else:
            (uncomp_size,) = struct.unpack_from("<Q", self.encoded_entries, ep)
            ep += 8

        if comp_method != 0:
            if is_size_32:
                (comp_size,) = struct.unpack_from("<I", self.encoded_entries, ep)
                ep += 4
            else:
                (comp_size,) = struct.unpack_from("<Q", self.encoded_entries, ep)
                ep += 8
        else:
            comp_size = uncomp_size

        hdr_size = 53 + (4 + block_count * 16 if comp_method != 0 else 0)
        self.f.seek(offset)
        raw_hdr = self.f.read(hdr_size)
        if comp_method == 0:
            return self.f.read(uncomp_size)

        method_name = self.compression_methods[comp_method - 1]
        if method_name != "Zlib":
            raise RuntimeError(f"Unsupported compression method: {method_name}")
        if block_count == 1:
            return zlib.decompress(self.f.read(comp_size))

        out = bytearray()
        for bi in range(block_count):
            bstart, bend = struct.unpack_from("<QQ", raw_hdr, 52 + bi * 16)
            self.f.seek(offset + bstart)
            out.extend(zlib.decompress(self.f.read(bend - bstart)))
        return bytes(out)

    def close(self) -> None:
        self.f.close()


def parse_uasset_layout(buf: bytes) -> dict:
    """Parse UE4.27 FPackageFileSummary and NameMap offsets cleanly."""
    pos = 0
    tag, legacy_ver = struct.unpack_from("<Ii", buf, pos)
    if tag != 0x9E2A83C1:
        raise RuntimeError(f"Invalid UAsset magic: 0x{tag:08X}")
    pos += 8
    if legacy_ver != -4:
        pos += 4  # LegacyUE3Version
    pos += 8  # FileVersionUE4, FileVersionLicenseeUE4
    if legacy_ver <= -2:
        (cv_count,) = struct.unpack_from("<I", buf, pos)
        pos += 4 + cv_count * 20

    off_total_header_size = pos
    (total_header_size,) = struct.unpack_from("<I", buf, pos)
    pos += 4

    (fg_len,) = struct.unpack_from("<i", buf, pos)
    pos += 4 + (fg_len if fg_len >= 0 else (-fg_len) * 2)

    (pkg_flags, name_count, name_off) = struct.unpack_from("<III", buf, pos)
    pos += 12

    off_gtd_off = pos + 4
    off_exp_cnt = pos + 8
    off_exp_off = pos + 12
    off_imp_cnt = pos + 16
    off_imp_off = pos + 20
    off_dep_off = pos + 24
    off_spr_off = pos + 32
    off_sn_off = pos + 36
    off_thumb_off = pos + 40

    (
        gtd_cnt, gtd_off,
        exp_cnt, exp_off,
        imp_cnt, imp_off,
        dep_off,
        spr_cnt, spr_off,
        sn_off, thumb_off,
    ) = struct.unpack_from("<11I", buf, pos)
    pos += 44 + 16  # + Guid

    (gen_cnt,) = struct.unpack_from("<I", buf, pos)
    pos += 4 + gen_cnt * 8

    # SavedByEngineVersion & CompatibleWithEngineVersion
    for _ in range(2):
        pos += 10
        (slen,) = struct.unpack_from("<i", buf, pos)
        pos += 4 + (slen if slen >= 0 else (-slen) * 2)

    pos += 16  # CompressionFlags, CompressedChunksCount, PackageSource, AdditionalPackagesToCookCount

    off_ar_off = pos
    off_bulk_off = pos + 4
    off_wt_off = pos + 12
    (ar_off, bulk_off, wt_off, chunk_cnt) = struct.unpack_from("<IqII", buf, pos)
    pos += 20 + chunk_cnt * 4

    off_preload_off = pos + 4
    (preload_cnt, preload_off) = struct.unpack_from("<II", buf, pos)
    pos += 8

    # Parse NameMap entries
    names = []
    p = name_off
    for i in range(name_count):
        entry_start = p
        (n,) = struct.unpack_from("<i", buf, p)
        p += 4
        if n > 0:
            s = buf[p : p + n - 1].decode("utf-8")
            p += n
        elif n < 0:
            s = buf[p : p + (-n - 1) * 2].decode("utf-16-le")
            p += (-n) * 2
        else:
            s = ""
        h1, h2 = struct.unpack_from("<HH", buf, p)
        p += 4
        names.append({"index": i, "str": s, "h1": h1, "h2": h2, "start": entry_start, "end": p})

    return {
        "total_header_size": total_header_size,
        "off_total_header_size": off_total_header_size,
        "name_count": name_count,
        "name_off": name_off,
        "name_end": p,
        "names": names,
        "exp_cnt": exp_cnt,
        "exp_off": exp_off,
        "off_exp_off": off_exp_off,
        "imp_cnt": imp_cnt,
        "imp_off": imp_off,
        "off_imp_off": off_imp_off,
        "dep_off": dep_off,
        "off_dep_off": off_dep_off,
        "gtd_off": gtd_off,
        "off_gtd_off": off_gtd_off,
        "spr_off": spr_off,
        "off_spr_off": off_spr_off,
        "sn_off": sn_off,
        "off_sn_off": off_sn_off,
        "thumb_off": thumb_off,
        "off_thumb_off": off_thumb_off,
        "ar_off": ar_off,
        "off_ar_off": off_ar_off,
        "bulk_off": bulk_off,
        "off_bulk_off": off_bulk_off,
        "wt_off": wt_off,
        "off_wt_off": off_wt_off,
        "preload_cnt": preload_cnt,
        "preload_off": preload_off,
        "off_preload_off": off_preload_off,
    }


def patch_itemtype_recipe(
    seed_uasset: bytes,
    seed_uexp: bytes,
    target_res_uasset: bytes,
    target_res_rel_path: str,
    count: float,
) -> Tuple[bytes, bytes]:
    """
    Patch Pumpkin_Seed_Offspring_01_IT's ConstructionRecipe ingredient from
    Compound -> target resource (e.g. Organic) and set its Count float.
    """
    seed_layout = parse_uasset_layout(seed_uasset)
    res_layout = parse_uasset_layout(target_res_uasset)

    # Extract exact UE4 FName hashes directly from the target resource's own cooked uasset!
    res_name_map = {e["str"]: (e["h1"], e["h2"]) for e in res_layout["names"]}
    res_basename = target_res_rel_path.rsplit("/", 1)[-1]
    res_game_path = "/Game/" + target_res_rel_path
    res_cls = f"{res_basename}_C"
    res_cdo = f"Default__{res_basename}_C"

    for required in (res_game_path, res_cls, res_cdo):
        if required not in res_name_map:
            raise RuntimeError(f"Required FName {required!r} not found in {target_res_rel_path}.uasset")

    replacements = {
        "/Game/Items/ItemTypes/Minables/Compound": (res_game_path, *res_name_map[res_game_path]),
        "Compound_C": (res_cls, *res_name_map[res_cls]),
        "Default__Compound_C": (res_cdo, *res_name_map[res_cdo]),
    }

    # Rebuild NameMap bytes cleanly
    new_namemap = bytearray()
    replaced_count = 0
    for entry in seed_layout["names"]:
        s = entry["str"]
        if s in replacements:
            new_s, h1, h2 = replacements[s]
            replaced_count += 1
        else:
            new_s, h1, h2 = s, entry["h1"], entry["h2"]
        raw = new_s.encode("utf-8") + b"\x00"
        new_namemap.extend(struct.pack("<i", len(raw)))
        new_namemap.extend(raw)
        new_namemap.extend(struct.pack("<HH", h1, h2))

    if replaced_count != 3:
        raise RuntimeError(f"Expected to replace 3 Compound FNames, replaced {replaced_count}")

    old_namemap_len = seed_layout["name_end"] - seed_layout["name_off"]
    delta = len(new_namemap) - old_namemap_len

    # Assemble new uasset bytes: Summary + new NameMap + remainder (ImportMap, ExportMap, Depends, AssetReg, Preload)
    out_uasset = bytearray()
    out_uasset.extend(seed_uasset[: seed_layout["name_off"]])
    out_uasset.extend(new_namemap)
    out_uasset.extend(seed_uasset[seed_layout["name_end"] :])

    # Update every uint32 offset field in FPackageFileSummary that points past NameMap
    def shift_u32(field_off: int, old_val: int) -> None:
        if old_val > seed_layout["name_off"]:
            struct.pack_into("<I", out_uasset, field_off, old_val + delta)

    shift_u32(seed_layout["off_total_header_size"], seed_layout["total_header_size"])
    shift_u32(seed_layout["off_gtd_off"], seed_layout["gtd_off"])
    shift_u32(seed_layout["off_exp_off"], seed_layout["exp_off"])
    shift_u32(seed_layout["off_imp_off"], seed_layout["imp_off"])
    shift_u32(seed_layout["off_dep_off"], seed_layout["dep_off"])
    shift_u32(seed_layout["off_spr_off"], seed_layout["spr_off"])
    shift_u32(seed_layout["off_sn_off"], seed_layout["sn_off"])
    shift_u32(seed_layout["off_thumb_off"], seed_layout["thumb_off"])
    shift_u32(seed_layout["off_ar_off"], seed_layout["ar_off"])
    shift_u32(seed_layout["off_wt_off"], seed_layout["wt_off"])
    shift_u32(seed_layout["off_preload_off"], seed_layout["preload_off"])

    # Update int64 BulkDataStartOffset
    if seed_layout["bulk_off"] > seed_layout["name_off"]:
        struct.pack_into("<q", out_uasset, seed_layout["off_bulk_off"], seed_layout["bulk_off"] + delta)

    # Update SerialOffset in every FObjectExport (104 bytes each; SerialOffset is int64 at +36)
    new_exp_off = seed_layout["exp_off"] + delta
    for i in range(seed_layout["exp_cnt"]):
        e_off = new_exp_off + i * 104
        (old_ser_off,) = struct.unpack_from("<q", out_uasset, e_off + 36)
        struct.pack_into("<q", out_uasset, e_off + 36, old_ser_off + delta)

    # Sanity-check new header size matches file length
    (new_total_hdr,) = struct.unpack_from("<I", out_uasset, seed_layout["off_total_header_size"])
    if new_total_hdr != len(out_uasset):
        raise RuntimeError(f"Header size mismatch: {new_total_hdr} != {len(out_uasset)}")

    # Patch Count float in uexp if different from 1.0
    out_uexp = bytearray(seed_uexp)
    if abs(count - 1.0) > 1e-6:
        name_to_idx = {e["str"]: e["index"] for e in seed_layout["names"]}
        count_pat = struct.pack("<IIII", name_to_idx["Count"], 0, name_to_idx["FloatProperty"], 0)
        hit = out_uexp.find(count_pat)
        if hit == -1:
            raise RuntimeError("Could not locate Count FloatProperty in uexp")
        # Layout after (Name:8, Type:8): Size(4), ArrayIdx(4), HasGuid(1), Value(4)
        val_off = hit + 16 + 4 + 4 + 1
        struct.pack_into("<f", out_uexp, val_off, float(count))

    return bytes(out_uasset), bytes(out_uexp)


def write_pak_v4(output_pak: Path, entries: Dict[str, bytes], mount_point: str = "../../../") -> None:
    """
    Write a clean, uncompressed UE4 PAK v4 archive (identical format to
    AstroModIntegrator's output pak, compatible with UE 4.27 and AstroModIntegrator).
    """
    output_pak.parent.mkdir(parents=True, exist_ok=True)

    def pack_fstring(s: str) -> bytes:
        b = s.encode("utf-8") + b"\x00"
        return struct.pack("<i", len(b)) + b

    index_records = []
    with open(output_pak, "wb") as f:
        for rel_path, data in entries.items():
            file_offset = f.tell()
            size = len(data)
            sha1 = hashlib.sha1(data).digest()
            # PAK v4 inline FPakEntry header (offset field is 0 inside inline header):
            # Offset(8=0), Size(8), UncompressedSize(8), CompressionMethod(4=0), Hash(20), Flags(1=0), CompressionBlockSize(4=0)
            inline_hdr = struct.pack("<QQQI", 0, size, size, 0) + sha1 + struct.pack("<BI", 0, 0)
            f.write(inline_hdr)
            f.write(data)
            index_records.append((rel_path, file_offset, size, sha1))

        index_offset = f.tell()
        idx_buf = bytearray()
        idx_buf.extend(pack_fstring(mount_point))
        idx_buf.extend(struct.pack("<I", len(index_records)))
        for rel_path, file_offset, size, sha1 in index_records:
            idx_buf.extend(pack_fstring(rel_path))
            idx_buf.extend(struct.pack("<QQQI", file_offset, size, size, 0))
            idx_buf.extend(sha1)
            idx_buf.extend(struct.pack("<BI", 0, 0))

        index_size = len(idx_buf)
        index_hash = hashlib.sha1(idx_buf).digest()
        f.write(idx_buf)

        # PAK v4 footer (44 bytes): Magic(4), Version(4=4), IndexOffset(8), IndexSize(8), IndexHash(20)
        footer = struct.pack("<IIQQ", 0x5A6F12E1, 4, index_offset, index_size) + index_hash
        f.write(footer)


def generate_pumpkin_icon_png(size: int = 256) -> bytes:
    """Generate a crisp 256x256 pumpkin/seed PNG icon using pure Python stdlib."""
    raw_rows = bytearray()
    cx, cy = size / 2.0, size / 2.0
    for y in range(size):
        raw_rows.append(0)  # PNG filter type 0
        for x in range(size):
            dx = (x - cx) / (size * 0.42)
            dy = (y - cy) / (size * 0.42)
            r2 = dx * dx + dy * dy
            # Background gradient (deep Astroneer space blue-indigo)
            bg_r = int(20 + 25 * (y / size))
            bg_g = int(26 + 34 * (y / size))
            bg_b = int(56 + 44 * (y / size))
            r, g, b, a = bg_r, bg_g, bg_b, 255

            # Outer subtle glow ring
            if 0.85 < r2 < 1.05:
                r, g, b = 235, 145, 45

            # Stem at top
            if abs(dx) < 0.11 and -0.92 < dy < -0.52:
                r, g, b = 76, 154, 68

            # Pumpkin body (3 overlapping ellipses for lobes)
            in_center = (dx / 0.42) ** 2 + ((dy - 0.06) / 0.62) ** 2 <= 1.0
            in_left = ((dx + 0.34) / 0.42) ** 2 + ((dy - 0.08) / 0.56) ** 2 <= 1.0
            in_right = ((dx - 0.34) / 0.42) ** 2 + ((dy - 0.08) / 0.56) ** 2 <= 1.0
            if in_left or in_right:
                r, g, b = 222, 108, 28
            if in_center:
                r, g, b = 246, 134, 34
                # Highlight
                if ((dx + 0.12) / 0.12) ** 2 + ((dy + 0.18) / 0.24) ** 2 <= 1.0:
                    r, g, b = 255, 184, 88

            # Little green leaf
            if ((dx - 0.22) / 0.22) ** 2 + ((dy + 0.68) / 0.11) ** 2 <= 1.0:
                r, g, b = 96, 188, 82

            raw_rows.extend((r, g, b, a))

    def png_chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), 9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", idat)
        + png_chunk(b"IEND", b"")
    )


def find_game_pak(explicit_path: str | None) -> Path:
    if explicit_path:
        p = Path(explicit_path)
        if not p.exists():
            raise FileNotFoundError(f"Specified game pak not found: {p}")
        return p
    for candidate in DEFAULT_GAME_PAKS:
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        "Could not auto-locate Astroneer's pakchunk0-WindowsNoEditor.pak. "
        "Pass it explicitly via --game-pak."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the Craftable Sturdysquash mod for Astroneer.")
    parser.add_argument("--game-pak", type=str, default=None, help="Path to pakchunk0-WindowsNoEditor.pak")
    parser.add_argument(
        "--ingredient",
        type=str,
        default="organic",
        choices=sorted(RESOURCE_MAP.keys()),
        help="Resource required to print 1 Sturdysquash Seed (default: organic)",
    )
    parser.add_argument("--count", type=float, default=1.0, help="Ingredient count (default: 1)")
    parser.add_argument(
        "--printer",
        type=str,
        default="backpack",
        choices=["backpack", "small", "both"],
        help="Which printer can craft the seed (default: backpack)",
    )
    parser.add_argument("--out-dir", type=str, default="dist", help="Output directory (default: dist)")
    args = parser.parse_args()

    game_pak = find_game_pak(args.game_pak)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/4] Reading game pak: {game_pak}")
    reader = PakV11Reader(game_pak)
    try:
        seed_uasset = reader.extract(STURDYSQUASH_IT_PATH + ".uasset")
        seed_uexp = reader.extract(STURDYSQUASH_IT_PATH + ".uexp")
        res_rel = RESOURCE_MAP[args.ingredient]
        res_uasset = reader.extract("Astro/Content/" + res_rel + ".uasset")
    finally:
        reader.close()

    print(f"[2/4] Patching Sturdysquash Seed recipe -> {args.count:g}x {args.ingredient.capitalize()}")
    patched_uasset, patched_uexp = patch_itemtype_recipe(
        seed_uasset, seed_uexp, res_uasset, res_rel, args.count
    )

    # Verify our patched uasset parses cleanly with our layout parser
    check_layout = parse_uasset_layout(patched_uasset)
    assert check_layout["total_header_size"] == len(patched_uasset)

    # Build metadata.json for AstroModIntegrator
    item_list_entries = {
        "/Game/InitialUnlocks_Generous": {
            "ItemTypes": [STURDYSQUASH_IT_GAME_PATH]
        },
        "/Game/U32_Expansion/GW_InitialUnlocks": {
            "ItemTypes": [STURDYSQUASH_IT_GAME_PATH]
        },
    }
    if args.printer in ("backpack", "both"):
        item_list_entries["/Game/Items/BackpackRail"] = {
            "PrinterComponent.Blueprints": [STURDYSQUASH_BP_GAME_PATH]
        }
    if args.printer in ("small", "both"):
        item_list_entries["/Game/Components_Small/Printer_Breadboards_T1"] = {
            "PrinterComponent.Blueprints": [STURDYSQUASH_BP_GAME_PATH]
        }

    metadata = {
        "schema_version": 2,
        "name": MOD_NAME,
        "mod_id": MOD_ID,
        "author": MOD_AUTHOR,
        "description": MOD_DESCRIPTION,
        "version": MOD_VERSION,
        "astro_build": GAME_BUILD,
        "game_build": GAME_BUILD,
        "sync": "serverclient",
        "homepage": WEBSITE_URL,
        "download": {
            "type": "thunderstore",
            "namespace": MOD_AUTHOR,
            "name": MOD_ID,
        },
        "integrator": {
            "item_list_entries": item_list_entries,
        },
    }
    metadata_bytes = json.dumps(metadata, indent=2).encode("utf-8")

    pak_filename = f"000-{MOD_ID}-{MOD_VERSION}_P.pak"
    pak_path = out_dir / pak_filename
    print(f"[3/4] Writing mod pak: {pak_path}")
    write_pak_v4(
        pak_path,
        {
            "metadata.json": metadata_bytes,
            STURDYSQUASH_IT_PATH + ".uasset": patched_uasset,
            STURDYSQUASH_IT_PATH + ".uexp": patched_uexp,
        },
    )

    # Also build Thunderstore / r2modman .zip package
    manifest = {
        "name": MOD_ID,
        "version_number": MOD_VERSION,
        "website_url": WEBSITE_URL,
        "description": MOD_DESCRIPTION,
        "dependencies": [
            "Thunderstore-unreal_shimloader-1.1.7",
            "atenfyr-AutoIntegrator-1.0.11",
        ],
    }
    project_root = Path(__file__).parent
    readme_file = project_root / "README.md"
    changelog_file = project_root / "CHANGELOG.md"
    readme_text = (
        readme_file.read_text(encoding="utf-8")
        if readme_file.exists()
        else f"# {MOD_NAME}\n\n{MOD_DESCRIPTION}\n"
    )
    changelog_text = (
        changelog_file.read_text(encoding="utf-8")
        if changelog_file.exists()
        else f"# Changelog\n\n## {MOD_VERSION}\n- Initial release.\n"
    )
    icon_bytes = generate_pumpkin_icon_png(256)

    zip_path = out_dir / f"{MOD_AUTHOR}-{MOD_ID}-{MOD_VERSION}.zip"
    lua_script_path = project_root / "scripts" / "main.lua"
    print(f"[4/4] Writing r2modman/Thunderstore zip: {zip_path}")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
        zf.writestr("README.md", readme_text)
        zf.writestr("CHANGELOG.md", changelog_text)
        zf.writestr("icon.png", icon_bytes)
        zf.write(pak_path, pak_filename)
        if lua_script_path.exists():
            zf.writestr("mod/enabled.txt", "true\n")
            zf.write(lua_script_path, "mod/Scripts/main.lua")

    print("\nBuild complete!")
    print(f"  PAK: {pak_path.resolve()}")
    print(f"  ZIP: {zip_path.resolve()}")


if __name__ == "__main__":
    main()
