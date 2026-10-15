# Model attribution and modifications

Whisper small: OpenAI, Apache-2.0, original revision 973afd24965f72e36ca33b3055d56a652f456b4d.
https://huggingface.co/openai/whisper-small/tree/973afd24965f72e36ca33b3055d56a652f456b4d
The ASR weights are locally fine-tuned by MeetTrace; selected epoch 1/update 66. The original architecture, processor and native generation policy are retained.

Wav2Vec2 large Robust ft Libri 960h: Meta/Facebook FAIR, Apache-2.0, unmodified official revision 5d28473cc25ef7b338c9f731fe55626c4b082f58.
https://huggingface.co/facebook/wav2vec2-large-robust-ft-libri-960h/tree/5d28473cc25ef7b338c9f731fe55626c4b082f58
Its original model card is retained at alignment/README.md.

Apache-2.0 license text is provided in LICENSE-APACHE-2.0. No training corpus, training state, audio, reference labels or predictions are distributed in this bundle. Model access and redistribution remain subject to their source licenses. AMI-derived fine-tuning provenance is recorded as metadata; AMI corpus attribution/license is documented by the project data README.
