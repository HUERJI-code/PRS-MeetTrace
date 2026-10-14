"""Small synthetic examples, never model output or live API evidence."""
from . import (AudioRecord, ErrorResponse, MeetingDetail, ProcessingStatus,
               TranscriptResult, SummaryResult)

def examples():
    audio = AudioRecord(meeting_id="mt_demo", title="Synthetic meeting", original_filename="demo.wav", format="wav", upload_bytes=640044, duration_sec=20.0, original_sample_rate_hz=16000, original_channels=1, audio_url="/api/v1/meetings/mt_demo/audio", is_demo=True)
    transcript = TranscriptResult(meeting_id="mt_demo", duration_sec=20.0, model_version="mock-asr-speaker-v1", transcript_revision=1, speakers=[{"speaker_id":"spk_1", "label":"Speaker 1"}], segments=[{"segment_id":"seg_1", "text":"Prepare the demo.", "start_sec":10.0, "end_sec":12.0, "alignment_status":"aligned", "speaker_id":"spk_1"}, {"segment_id":"seg_2", "text":"Okay.", "start_sec":None, "end_sec":None, "alignment_status":"failed", "speaker_id":None, "uncertain":True, "needs_review":True}])
    summary = SummaryResult(meeting_id="mt_demo", transcript_revision=1, summary_revision=1, model_version="mock-summary-v1", key_points=[], decisions=[], action_items=[{"item_id":"a_1", "text":"Prepare the demo.", "source_segment_ids":["seg_1"], "owner":None, "due_date":None}])
    status = ProcessingStatus(meeting_id="mt_demo",stage="done",status="completed",summary_status="completed",transcript_revision=1,summary_revision=1)
    normal = MeetingDetail(audio=audio,processing=status,transcript=transcript,summary=summary)
    silent_transcript = TranscriptResult(meeting_id="mt_demo",duration_sec=20.0,model_version="mock-silence-v1",transcript_revision=1,speakers=[],segments=[])
    silent_summary = SummaryResult(meeting_id="mt_demo",transcript_revision=1,summary_revision=1,model_version="no-speech-v1",key_points=[],decisions=[],action_items=[])
    silent = MeetingDetail(audio=audio,processing=status,transcript=silent_transcript,summary=silent_summary)
    failed_status = ProcessingStatus(meeting_id="mt_demo",stage="asr",status="failed",summary_status="not_started",transcript_revision=None,summary_revision=None,error=ErrorResponse(code="processing_failed",message="Synthetic ASR failure"))
    failed = MeetingDetail(audio=audio,processing=failed_status,transcript=None,summary=None)
    partial_status = ProcessingStatus(meeting_id="mt_demo",stage="summary",status="partial_success",summary_status="failed",transcript_revision=1,summary_revision=None,error=ErrorResponse(code="summary_failed",message="Synthetic summary provider failure"))
    partial = MeetingDetail(audio=audio,processing=partial_status,transcript=transcript,summary=None)
    return {"normal":normal,"silence":silent,"processing_failed":failed,"summary_failed":partial}

if __name__ == "__main__":
    import json
    from pathlib import Path
    target = Path(__file__).resolve().parents[2] / "config" / "contract.examples.json"
    target.write_text(json.dumps({"synthetic":True,"scenarios":{k:v.model_dump(mode="json") for k,v in examples().items()}},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
