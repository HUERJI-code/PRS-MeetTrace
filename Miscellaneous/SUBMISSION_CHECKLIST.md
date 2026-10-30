# Final submission checklist

Group 7, MeetTrace. Deadline: **31 October 2026**. The PRS Practice Module briefing (pages 15–16) asks for one team ZIP, with individual reports submitted separately through Canvas.

## Included in the repository

- [x] Application source, configuration, regression tests and CI.
- [x] [Installation and user guide](../ProjectReport/INSTALLATION_AND_USER_GUIDE.md).
- [x] [Group roster](../members.txt), including names, student IDs and responsibilities.
- [x] [Final report](../ProjectReport/PRS-Group7-MeetTrace-Final-Report.docx): tools/techniques, design/models, performance, findings/discussion.
- [x] [Initial and final slide decks](../ProjectReport/README.md).
- [x] [Dataset instructions and real licensed sample](../Dataset/README.md): sources, roles, preparation, directory structure, attribution and checksums.
- [x] A's pinned public Hugging Face bundle and automatic acquisition; B's versioned asset instructions; C's selected TCN runtime assets.

## Finish before submitting

- [ ] Add the final 10–15 minute presentation/demo video and record its duration in [Video](../Video/README.md).
- [ ] Prepare and inspect one team ZIP with the code, report, both slide decks, roster, data materials and video.
- [ ] Make B's fine-tuned `epoch-16.safetensors` accessible to the assessor. Its current GitHub Release requires repository access; include the verified file in the course ZIP or provide assessor access. Follow the [speaker setup](../SystemCode/models/speaker/README.md).
- [ ] Check the course's dataset/model delivery arrangement: the source checkout includes a sample and acquisition instructions, not the full corpus or all downloaded weights. Add any required offline assets to the course ZIP, outside Git.
- [ ] Verify the final ZIP's startup instructions and sample processing after extraction. Check paths, model acquisition and summary configuration; never include an API key or a populated private meeting database.

## Individual submissions

- [ ] Each member submits their 1–2 page individual report separately. Hu Erji's report is retained locally; B/C submit their own copies.
- [ ] Each member completes the course Peer Review.

Accuracy experiments, their per-run documents and local caches stay outside the shared repository. The final report contains the model-adjustment history and results. A new integrated DER result still requires B's original scoring implementation; existing report figures retain their stated evaluation protocol.
