"""UE 5.5.3 StaticMesh (.uasset/.uexp) binary rebuilder & Pak v11 builder for Tesla UnrealApViz."""

from __future__ import annotations

import hashlib
import math
import os
import struct
from typing import Sequence


def fstring(s: str) -> bytes:
    b = s.encode("utf-8") + b"\x00"
    return struct.pack("<i", len(b)) + b


def fnv64_ue(s: str, seed: int) -> int:
    data = s.lstrip("/").lower().encode("utf-16-le")
    h = (0xCBF29CE484222325 + seed) & 0xFFFFFFFFFFFFFFFF
    for b in data:
        h ^= b
        h = (h * 0x00000100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def build_pak_v11(
    mount_point: str,
    files: Sequence[tuple[str, bytes]],
    seed: int = 0x13572468,
) -> bytes:
    """Build an uncompressed, unencrypted UE 5.5 Pak v11 archive."""
    body = bytearray()
    encoded_entries = bytearray()
    ph_entries: list[tuple[int, int]] = []
    dirs: dict[str, list[tuple[str, int]]] = {}

    for rel_path, data in files:
        rel_clean = rel_path.lstrip("/")
        file_offset = len(body)
        sha1 = hashlib.sha1(data).digest()
        header = struct.pack("<QQQI", 0, len(data), len(data), 0) + sha1 + struct.pack("<BI", 0, 0)
        body += header
        body += data

        enc_off = len(encoded_entries)
        is_off_32 = 1 if file_offset < 0x80000000 else 0
        is_sz_32 = 1 if len(data) < 0x80000000 else 0
        flags = (is_off_32 << 31) | (is_sz_32 << 30) | (is_sz_32 << 29)
        encoded_entries += struct.pack("<I", flags)
        encoded_entries += struct.pack("<I" if is_off_32 else "<Q", file_offset)
        encoded_entries += struct.pack("<I" if is_sz_32 else "<Q", len(data))

        ph_entries.append((fnv64_ue(rel_clean, seed), enc_off))
        if "/" in rel_clean:
            dname, fname = rel_clean.rsplit("/", 1)
            dname = dname + "/"
        else:
            dname, fname = "/", rel_clean
        dirs.setdefault(dname, []).append((fname, enc_off))

    ph_buf = bytearray(struct.pack("<I", len(ph_entries)))
    for h, loc in ph_entries:
        ph_buf += struct.pack("<Qi", h, loc)
    ph_sha1 = hashlib.sha1(ph_buf).digest()

    fd_buf = bytearray(struct.pack("<I", len(dirs)))
    for dname, items in dirs.items():
        fd_buf += fstring(dname)
        fd_buf += struct.pack("<I", len(items))
        for fname, loc in items:
            fd_buf += fstring(fname)
            fd_buf += struct.pack("<i", loc)
    fd_sha1 = hashlib.sha1(fd_buf).digest()

    def make_primary_index(ph_off: int, fd_off: int) -> bytes:
        buf = bytearray()
        buf += fstring(mount_point)
        buf += struct.pack("<I", len(files))
        buf += struct.pack("<Q", seed)
        buf += struct.pack("<I", 1)
        buf += struct.pack("<QQ", ph_off, len(ph_buf)) + ph_sha1
        buf += struct.pack("<I", 1)
        buf += struct.pack("<QQ", fd_off, len(fd_buf)) + fd_sha1
        buf += struct.pack("<I", len(encoded_entries))
        buf += encoded_entries
        buf += struct.pack("<I", 0)
        return bytes(buf)

    idx_off = len(body)
    dummy = make_primary_index(0, 0)
    ph_off = idx_off + len(dummy)
    fd_off = ph_off + len(ph_buf)
    primary_idx = make_primary_index(ph_off, fd_off)
    footer = (
        b"\x00" * 17
        + struct.pack("<IIQQ", 0x5A6F12E1, 11, idx_off, len(primary_idx))
        + hashlib.sha1(primary_idx).digest()
        + b"\x00" * 160
    )
    return bytes(body) + primary_idx + bytes(ph_buf) + bytes(fd_buf) + footer


def pack_snorm8(v: float) -> int:
    c = max(-1.0, min(1.0, v))
    iv = int(round(c * 127.0))
    return iv & 0xFF


def compute_tangent(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
    # Pick a reference vector not parallel to normal
    if abs(nz) < 0.9:
        rx, ry, rz = 0.0, 0.0, 1.0
    else:
        rx, ry, rz = 1.0, 0.0, 0.0
    # Cross(ref, normal)
    tx = ry * nz - rz * ny
    ty = rz * nx - rx * nz
    tz = rx * ny - ry * nx
    ln = math.sqrt(tx * tx + ty * ty + tz * tz)
    if ln < 1e-8:
        return (1.0, 0.0, 0.0)
    return (tx / ln, ty / ln, tz / ln)


def float_to_f16_bytes(v: float) -> bytes:
    return struct.pack("<e", max(-65504.0, min(65504.0, v)))


def parse_uasset_exports(u: bytes):
    off = 28
    total_hdr = struct.unpack_from("<i", u, off)[0]
    off += 4
    plen = struct.unpack_from("<i", u, off)[0]
    off += 4 + plen + 4
    name_count, name_off = struct.unpack_from("<ii", u, off)
    off += 8
    off += 16
    exp_count, exp_off, imp_count, imp_off = struct.unpack_from("<iiii", u, off)
    return {
        "total_hdr": total_hdr,
        "name_count": name_count,
        "name_off": name_off,
        "exp_count": exp_count,
        "exp_off": exp_off,
        "imp_count": imp_count,
        "imp_off": imp_off,
    }


def rebuild_static_mesh(
    orig_uasset: bytes,
    orig_uexp: bytes,
    vertices: Sequence[tuple[float, float, float]],
    normals: Sequence[tuple[float, float, float]],
    uvs: Sequence[tuple[float, float]],
    sections: Sequence[tuple[int, Sequence[int]]],
    *,
    num_uv_channels: int | None = None,
    include_vertex_colors: bool | None = None,
) -> tuple[bytes, bytes]:
    """
    Rebuild a UE 5.5.3 cooked UStaticMesh (.uasset + .uexp) with 1 LOD from custom geometry.

    Automatically preserves original UV channel count, ColorVB presence, and pre-bounds flags (m-60)
    so every Tesla StaticMesh variant deserializes cleanly.
    """
    info = parse_uasset_exports(orig_uasset)
    exp_idx = info["exp_count"] - 1
    eo = info["exp_off"] + exp_idx * 96
    _, _, _, _, _, _, _, old_ser_size, old_ser_off = struct.unpack_from("<iiiiiiIQQ", orig_uasset, eo)
    sm_start_in_uexp = old_ser_off - len(orig_uasset)
    old_sm = orig_uexp[sm_start_in_uexp : sm_start_in_uexp + old_ser_size]

    # Locate BulkDataStartOffset in orig_uasset
    old_bulk = len(orig_uasset) + len(orig_uexp) - 4
    bulk_hits = [
        i for i in range(0, len(orig_uasset) - 8)
        if struct.unpack_from("<q", orig_uasset, i)[0] == old_bulk
    ]
    assert len(bulk_hits) == 1, f"Expected unique BulkDataStartOffset, got {bulk_hits}"
    bulk_off_pos = bulk_hits[0]

    # Find LODCount offset and parse original LOD0 metadata (num_uv, has_vcol)
    pos_hdr = old_sm.find(b"\x05\x08\x0c\x00\x00\x00")
    assert pos_hdr != -1, "Could not locate PosVB in original StaticMesh"
    lod_cnt_off = -1
    for lod_cnt in range(1, 8):
        pat = struct.pack("<I", lod_cnt) + b"\x05\x08"
        idx = old_sm.find(pat, 0x40, pos_hdr)
        if idx != -1:
            lod_cnt_off = idx
            break
    assert lod_cnt_off != -1, "Could not locate LODCount in original StaticMesh"

    # Inspect original PosVB -> StaticMeshVB -> ColorVB to auto-detect num_uv & vcol
    p_orig = pos_hdr + 2
    _, orig_nv, orig_es, orig_an = struct.unpack_from("<IIII", old_sm, p_orig)
    p_orig += 16 + orig_es * orig_an
    p_orig += 2  # SMVB strip flags
    orig_nuv, _, _, _ = struct.unpack_from("<IIII", old_sm, p_orig)
    p_orig += 16
    te, tn = struct.unpack_from("<II", old_sm, p_orig); p_orig += 8 + te * tn
    ue, un = struct.unpack_from("<II", old_sm, p_orig); p_orig += 8 + ue * un
    p_orig += 2  # ColorVB strip flags
    orig_cstride, _ = struct.unpack_from("<II", old_sm, p_orig)

    if num_uv_channels is None:
        num_uv_channels = orig_nuv
    if include_vertex_colors is None:
        include_vertex_colors = (orig_cstride == 4)

    # Locate trailing 4-byte marker `05 02 05 01` right before FBoxSphereBounds
    marker = b"\x05\x02\x05\x01"
    marker_pos = old_sm.rfind(marker)
    assert marker_pos != -1, "Could not locate trailing bounds marker in original StaticMesh"
    # Preserve the 65 bytes right before marker (NaniteStripFlags + ResourceFlags + m-60 flag + zeros)
    pre_marker_65 = bytes(old_sm[marker_pos - 65 : marker_pos])

    # Compute new FBoxSphereBounds (origin, box_extent, sphere_radius)
    if len(vertices) > 0:
        xs = [v[0] for v in vertices]
        ys = [v[1] for v in vertices]
        zs = [v[2] for v in vertices]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        min_z, max_z = min(zs), max(zs)
    else:
        min_x = max_x = min_y = max_y = min_z = max_z = 0.0
    ox, oy, oz = (min_x + max_x) * 0.5, (min_y + max_y) * 0.5, (min_z + max_z) * 0.5
    ex, ey, ez = (max_x - min_x) * 0.5, (max_y - min_y) * 0.5, (max_z - min_z) * 0.5
    rad = math.sqrt(ex * ex + ey * ey + ez * ez)
    bounds_bytes = struct.pack("<7d", ox, oy, oz, ex, ey, ez, rad)

    # Also update the early FBoxSphereBounds in the pre-LOD header (located at lod_cnt_off - 90 bytes? Let's verify via 07 00 00 00)
    prefix = bytearray(old_sm[:lod_cnt_off])
    # Update prefix bounds (7 doubles right after `07 00 00 00`, 56 bytes before `00 00 00 00 05 00 01 00 00 00`)
    early_end = prefix.rfind(b"\x00\x00\x00\x00\x05\x00\x01\x00\x00\x00")
    if early_end >= 56:
        prefix[early_end - 56 : early_end] = bounds_bytes

    # Build combined index buffer & FStaticMeshSection list
    nv = len(vertices)
    use_32bit = nv > 65535
    all_indices: list[int] = []
    sec_buf = bytearray()
    sec_count = len(sections)
    for mat_idx, tri_indices in sections:
        assert len(tri_indices) % 3 == 0
        first_idx = len(all_indices)
        num_tris = len(tri_indices) // 3
        if tri_indices:
            min_v = min(tri_indices)
            max_v = max(tri_indices)
        else:
            min_v = max_v = 0
        all_indices.extend(tri_indices)
        sec_buf += struct.pack(
            "<10I",
            mat_idx,
            first_idx,
            num_tris,
            min_v,
            max_v,
            1,  # bEnableCollision
            1,  # bCastShadow
            0,  # bForceOpaque
            1,  # bVisibleInRayTracing
            1,  # bAffectDistanceFieldLighting
        )

    # Build vertex buffers
    pos_data = bytearray()
    tan_data = bytearray()
    uv_data = bytearray()
    for i in range(nv):
        vx, vy, vz = vertices[i]
        nx, ny, nz = normals[i]
        ln = math.sqrt(nx * nx + ny * ny + nz * nz)
        if ln > 1e-8:
            nx, ny, nz = nx / ln, ny / ln, nz / ln
        else:
            nx, ny, nz = 0.0, 0.0, 1.0
        tx, ty, tz = compute_tangent(nx, ny, nz)
        pos_data += struct.pack("<fff", vx, vy, vz)
        tan_data += bytes([
            pack_snorm8(tx), pack_snorm8(ty), pack_snorm8(tz), 0x7F,
            pack_snorm8(nx), pack_snorm8(ny), pack_snorm8(nz), 0x7F,
        ])
        u_val, v_val = uvs[i]
        uv_pair = float_to_f16_bytes(u_val) + float_to_f16_bytes(v_val)
        uv_data += uv_pair * num_uv_channels

    if use_32bit:
        ib_bytes = struct.pack(f"<{len(all_indices)}I", *all_indices)
    else:
        ib_bytes = struct.pack(f"<{len(all_indices)}H", *all_indices)

    b32_flag = 1 if use_32bit else 0
    color_data = (b"\xFF\xFF\xFF\xFF" * nv) if include_vertex_colors else b""

    # Assemble LOD0
    lod = bytearray()
    lod += struct.pack("<I", 1)  # LODResources.Num() = 1
    lod += b"\x05\x08"  # FStripDataFlags
    lod += struct.pack("<I", sec_count) + sec_buf
    lod += struct.pack("<fIII", 0.0, 0, 1, 0)  # MaxDeviation, bIsLODCookedOut, bInlined, bHasRayTracingData
    lod += b"\x05\x08"  # SerializeBuffers FStripDataFlags
    # PosVB
    lod += struct.pack("<IIII", 12, nv, 12, nv) + pos_data
    # StaticMeshVB
    lod += b"\x05\x00"
    lod += struct.pack("<IIII", num_uv_channels, nv, 0, 0)
    lod += struct.pack("<II", 8, nv) + tan_data
    lod += struct.pack("<II", 4, nv * num_uv_channels) + uv_data
    # ColorVB
    lod += b"\x05\x00"
    if include_vertex_colors:
        lod += struct.pack("<IIII", 4, nv, 4, nv) + color_data
    else:
        lod += struct.pack("<II", 0, 0)
    # IndexBuffer
    lod += struct.pack("<III", b32_flag, 1, len(ib_bytes)) + ib_bytes + struct.pack("<I", 0)
    # ReversedIndexBuffer (empty)
    lod += struct.pack("<IIII", 0, 1, 0, 0)
    # DepthOnlyIndexBuffer (copy of IB)
    lod += struct.pack("<III", b32_flag, 1, len(ib_bytes)) + ib_bytes + struct.pack("<I", 0)
    # ReversedDepthOnlyIndexBuffer (empty)
    lod += struct.pack("<IIII", 0, 1, 0, 0)
    # AreaWeightedSamplers: (1 + sec_count) * 12 bytes of zeros
    lod += b"\x00" * ((1 + sec_count) * 12)
    # BuffersSize + IndexBufferSize + flags
    buffers_size = len(pos_data) + len(tan_data) + len(uv_data) + len(color_data) + len(ib_bytes) * 2
    lod += struct.pack("<II", buffers_size, len(ib_bytes))
    lod += b"\x00\x00\x00\x00\x01\x05"
    lod += pre_marker_65

    # Trailing section from marker_pos onward, with Bounds updated & ScreenSize[1..7] zeroed for 1-LOD!
    tail = bytearray(old_sm[marker_pos:])
    tail[4 : 4 + 56] = bounds_bytes
    # After Bounds (offset 60): bLODsShareStaticLighting(4) + ScreenSize[0..7] (each 8 bytes: 01 00 00 00 <float32>)
    # Keep ScreenSize[0] (offset 64..72), zero ScreenSize[1..7] float values (offsets 76, 84, 92, 100, 108, 116, 124)
    for k in range(1, 8):
        ss_off = 64 + k * 8
        if ss_off + 8 <= len(tail) and tail[ss_off : ss_off + 4] == b"\x01\x00\x00\x00":
            tail[ss_off + 4 : ss_off + 8] = b"\x00\x00\x00\x00"

    new_sm = bytes(prefix) + bytes(lod) + bytes(tail)

    # Reassemble .uexp
    new_uexp = (
        orig_uexp[:sm_start_in_uexp]
        + new_sm
        + orig_uexp[sm_start_in_uexp + old_ser_size :]
    )

    # Update .uasset: Export[last].SerialSize AND BulkDataStartOffset
    new_uasset = bytearray(orig_uasset)
    struct.pack_into("<Q", new_uasset, eo + 28, len(new_sm))
    new_bulk = len(new_uasset) + len(new_uexp) - 4
    struct.pack_into("<q", new_uasset, bulk_off_pos, new_bulk)

    return bytes(new_uasset), new_uexp


def zero_pos_vb_in_bytes(data: bytes) -> tuple[bytes, int]:
    """Zero out all float32 vertex position buffers (stride=12, arr_stride=12) in-place."""
    out = bytearray(data)
    count = 0
    idx = 0
    while True:
        idx = out.find(b"\x0c\x00\x00\x00", idx)
        if idx == -1 or idx + 16 > len(out):
            break
        s1, n1, s2, n2 = struct.unpack_from("<IIII", out, idx)
        if s1 == 12 and s2 == 12 and n1 == n2 and 3 <= n1 < 500000 and idx + 16 + n1 * 12 <= len(out):
            # Zero out all n1 * 12 bytes of positions (collapses mesh to origin point, zero-area tris)
            out[idx + 16 : idx + 16 + n1 * 12] = b"\x00" * (n1 * 12)
            count += 1
            idx += 16 + n1 * 12
        else:
            idx += 4
    return bytes(out), count
