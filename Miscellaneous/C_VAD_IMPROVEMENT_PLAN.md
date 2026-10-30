# C: VAD improvement directions and experiments

Updated: 2026-10-25. Previously, only one Tiny CNN architecture had been trained; v1/v2 denote threshold-search rounds. The energy threshold is a non-neural baseline.

## Research and selection

| Direction | Evidence | Project plan |
| --- | --- | --- |
| Longer temporal context, residual convolution | [Wang et al., Interspeech 2023](https://www.isca-archive.org/interspeech_2023/wang23k_interspeech.html) study convolutional encoding and residual decoding for VAD | First round trains a lightweight dilated residual TCN with 63-frame context; inspiration only, without claiming paper reproduction |
| Convolution with recurrent memory | [Gudepu et al., Interspeech 2023](https://www.isca-archive.org/interspeech_2023/gudepu23_interspeech.html) study a dynamic RNN using long context | First round trains CNN+GRU; this does not reproduce the paper's DE-RNN |
| External pretrained reference | The [official Silero project](https://github.com/snakers4/silero-vad) provides pretrained VAD | A possible later independent external baseline, without replacing self-training; its weights are not introduced this round |

These directions may improve errors caused by short context, but paper results cannot be treated as project improvements.

## First-round comparison principles

Retain the existing energy baseline and Tiny CNN; add TCN and CNN+GRU. All use the original 40-dimensional log-Mel features, 20 ms frames, train-only normalization, six training epochs and identical seed/optimizer/loss/threshold grid. TCN expands the receptive field; CNN+GRU adds recurrent state. Their parameter counts differ and must be reported; do not attribute every change solely to architecture.

Freeze train to ES2002/ES2005 and dev to ES2011 (each a–d); do not read test ES2004. Select by dev micro F1, Recall, then lower threshold, reporting all four dev meetings. One seed and one dev series support only exploratory conclusions; multiple seeds and downstream validation are needed later.

Treat further gain/noise augmentation, smoothing and boundary expansion as separate ablations, without mixing them into the initial architecture changes. Protecting short responses requires observing recall and downstream ASR together, rather than optimizing F1 alone.

## Delivery and integration criteria

Experiment details, code, training logs, checkpoints and per-run results stay local in `Dataset/local-research/vad/` and `SystemCode/experiments/vad/`, following repository rules. This file maintains directions and collaboration agreements only. Deliver results separately in a local experiment report, without writing the final project report.

New candidates must pass silence, chunk consistency, timeline and inference-resource checks. C then provides runtime adaptation, locked weights and versions, and A/B perform downstream integration tests. The already delivered CNN runtime service and model.lock remain unchanged; do not place experimental checkpoints directly into the existing NumPy runner.
