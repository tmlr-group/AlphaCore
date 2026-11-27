"""Checkpoint parity command presentation over Hebe numerical operations."""

import sys


def main(argv=None):
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument(
        "--decoder-ckpt",
        default=None,
        help="mcore dist-checkpoint dir for the decoder weights-parity gate",
    )
    p.add_argument("--num-layers", type=int)
    p.add_argument("--hidden", type=int)
    p.add_argument("--num-heads", type=int)
    p.add_argument("--num-query-groups", type=int)
    p.add_argument("--ffn-hidden", type=int)
    p.add_argument(
        "--hf-modeling-dir",
        default=None,
        help="dir with the HF modeling_causal_mlp.py "
        "(default: the packaged CausalMLP modeling implementation)",
    )
    p.add_argument("--skip-decoder", action="store_true")
    p.add_argument("--skip-causal-mlp", action="store_true")
    a = p.parse_args(argv)

    if not a.skip_decoder:
        required = (
            "decoder_ckpt",
            "num_layers",
            "hidden",
            "num_heads",
            "num_query_groups",
            "ffn_hidden",
        )
        missing = ["--" + name.replace("_", "-") for name in required if getattr(a, name) is None]
        if missing:
            p.error("decoder parity requires explicit " + ", ".join(missing))

    ran, skipped = {}, []
    if not a.skip_decoder:
        from ._hebe_provider import operation

        decoder_weights_parity = operation("decoder_weights_parity")

        ran["decoder"] = decoder_weights_parity(
            a.decoder_ckpt, a.num_layers, a.hidden, a.num_heads, a.num_query_groups, a.ffn_hidden
        )
    if not a.skip_causal_mlp:
        from ._hebe_provider import operation

        causal_mlp_logit_parity = operation("causal_mlp_logit_parity")

        r = causal_mlp_logit_parity(a.hf_modeling_dir)
        if r is None:  # SKIP (fixture missing) — must NOT be counted as PASS
            skipped.append("causal_mlp")
        else:
            ran["causal_mlp"] = r
    print("=" * 60)
    verdict = "PASS" if (ran and all(ran.values())) else ("FAIL" if ran else "SKIP")
    msg = f"PARITY GATE: {verdict}"
    if skipped:
        msg += f"   (skipped: {skipped} — HF fixture missing, NOT counted as PASS)"
    print(msg)
    sys.exit(0 if (ran and all(ran.values())) else 1)


if __name__ == "__main__":
    main()
