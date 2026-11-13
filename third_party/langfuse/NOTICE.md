# Langfuse extraction

Source: https://github.com/langfuse/langfuse
Revision: be1ddf5d142712e8245d4216452b1b57dfc905dc (2026-11-10 inventory).

`apps/gui/evaluation-frontend/src/research/measureNode.ts` is adapted from
`web/src/features/trace-graph-view/layout/measureNode.ts` (blob
80e74156de9fbf208ab0dd075fb37697582c3b00). The only source adaptation replaces
the upstream graph type import with the single local label field it consumes.
Its constants and sizing/truncation logic remain intact. It has no runtime
package dependencies and is included by the actual Core frontend build.

Diana implements native source-linked review, typed scores, queues, immutable
case versions and frozen datasets against its existing result/scorer contracts.
Those implementations follow the OSS product behavior, rather than importing
Langfuse's server framework or Enterprise modules. No EE code is copied.
