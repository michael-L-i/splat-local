"""The `da3` command, with attention that fits in a Mac's memory.

On Apple GPUs PyTorch computes an attention matrix whole. Depth Anything 3 attends across every
frame at once, so 90 frames asks for a single 94 GiB buffer and fails. Each row of that matrix is
independent, so working through them in slices gives the same result without ever holding it all.
"""
import sys

import torch
import torch.nn.functional as F

_MAX_BYTES = 2 * 1024**3

_whole = F.scaled_dot_product_attention


def sliced_attention(query, key, value, attn_mask=None, dropout_p=0.0, is_causal=False, **kwargs):
    rows, columns = query.shape[-2], key.shape[-2]
    row_bytes = query[..., 0, 0].numel() * columns * 4
    step = max(1, _MAX_BYTES // row_bytes)
    if rows <= step or is_causal:
        return _whole(query, key, value, attn_mask=attn_mask, dropout_p=dropout_p,
                      is_causal=is_causal, **kwargs)
    slices = []
    for start in range(0, rows, step):
        mask = attn_mask
        if mask is not None and mask.shape[-2] != 1:
            mask = mask[..., start:start + step, :]
        slices.append(_whole(query[..., start:start + step, :], key, value, attn_mask=mask,
                             dropout_p=dropout_p, **kwargs))
    return torch.cat(slices, dim=-2)


if __name__ == "__main__":
    F.scaled_dot_product_attention = sliced_attention
    from depth_anything_3.cli import app

    sys.argv[0] = "da3"
    app()
