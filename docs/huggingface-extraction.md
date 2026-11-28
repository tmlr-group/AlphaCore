# Optional Hugging Face generation mechanism

`alphacore.generation.huggingface.HFServerActor` owns model loading, padded token
batching, generation serialization, request abort bookkeeping and synchronized
weight loading. It returns a neutral `GenerationOutput`. Importing the module
requires only the standard library; the `huggingface` extra is needed to load
and run a model. The owner chooses the device and RPC transport. The previous
`alphacore.inference.huggingface` import continues to resolve to the same objects
for existing consumers.

The caller selects the device and sampling inputs. Explicit
`device="cpu", dtype="float32"` supports CPU execution; CUDA remains the default.
Hebe owns training adaptation, placement, collective updates and objectives.
Core imports neither Ray nor verl. CPU model checks do not establish CUDA IPC,
multi-GPU or distributed training support.

## Historical acceptance

<details>
<summary>Original Hugging Face extraction and CPU model checks</summary>

The implementation and 16 behavior checks moved from Apollo's HF rollout
server. Sampling signatures, EOS trimming, left padding, update brackets,
partial weight validation, queue failures and abort/resume semantics are
preserved. Explicit `device="cpu", dtype="float32"` adds a local verification
path while keeping the existing CUDA defaults. Hebe owns verl TokenOutput
conversion, rank/replica placement, collective weight-push policy, the training
runner and GRPO configuration. Core imports neither Ray nor verl.

The focused suite passed 18 tests on macOS arm64, including a locally created
GPT-2 model with real Transformers forwards: unequal-length batched prompts
match separate direct greedy generation, two weight chunks replace every
parameter, and subsequent generation matches the updated model. An isolated
import test rejects eager Torch, Transformers, Ray or verl imports. The model
and tests use no remote downloads. CUDA IPC, multi-GPU placement and actual
GPU training are not established by the CPU checks and remain hardware-specific
acceptance work.

</details>
