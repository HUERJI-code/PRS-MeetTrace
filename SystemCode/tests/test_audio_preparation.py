import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from fractions import Fraction
import io
import json
import math
import os
from pathlib import Path
import struct
import threading
import time
import wave
import av
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from meettrace_backend import create_app
from meettrace_backend.settings import RuntimeSettings
from meettrace_backend.audio.decoder import decode,AudioFailure,preflight,decoder_available
from meettrace_backend.audio.process import execute_decode
from meettrace_backend.audio.runner import AudioRunner,ACTIVE,ACTIVE_LOCK,process_stamp
from meettrace_backend.audio.types import ClipMap,PreparedAudio


def pcm(path,rate=44100,channels=1,seconds=.2,samples=None):
    count=round(rate*seconds) if samples is None else samples
    values=np.zeros((channels,count),dtype=np.int16)
    if count>10:
        start=int(count/2);values[:,start:start+max(1,rate//1000)]=16384
    with wave.open(str(path),'wb') as file:
        file.setnchannels(channels);file.setsampwidth(2);file.setframerate(rate);file.writeframes(values.T.astype('<i2').tobytes())
    return values


def encoded(path,kind='m4a',rate=44100,channels=1,positive_pts=0,extra_audio=False,video=False,gap=False):
    codec={'wav':'pcm_s16le','flac':'flac','mp3':'mp3','m4a':'aac'}[kind]
    format={'wav':'wav','flac':'flac','mp3':'mp3','m4a':'mp4'}[kind]
    count=round(rate*.2)
    with av.open(str(path),'w',format=format) as output:
        streams=[output.add_stream(codec,rate=rate)]
        if extra_audio:streams.append(output.add_stream(codec,rate=rate))
        for stream in streams:stream.layout='mono' if channels==1 else 'stereo'
        video_stream=None
        if video:
            video_stream=output.add_stream('mpeg4',rate=25);video_stream.width=16;video_stream.height=16;video_stream.pix_fmt='yuv420p'
        for stream in streams:
            values=np.zeros((channels,count),dtype=np.float32);values[:,int(rate*.1):int(rate*.101)]=.5
            if not gap:
                frames=[(values,positive_pts)]
            else:
                frames=[(values[:,:4096],0),(values[:,4096:],rate)]
            for values,pts in frames:
                frame=av.AudioFrame.from_ndarray(values,format='fltp',layout=stream.layout.name);frame.sample_rate=rate;frame.pts=pts;frame.time_base=Fraction(1,rate)
                for packet in stream.encode(frame):output.mux(packet)
            for packet in stream.encode(None):output.mux(packet)
        if video:
            stream=video_stream
            frame=av.VideoFrame.from_ndarray(np.zeros((16,16,3),dtype=np.uint8),format='rgb24');frame.pts=0;frame.time_base=Fraction(1,25)
            for packet in stream.encode(frame):output.mux(packet)
            for packet in stream.encode(None):output.mux(packet)


def read_wave(path):
    with wave.open(str(path),'rb') as file:
        assert (file.getframerate(),file.getnchannels(),file.getsampwidth(),file.getcomptype())==(16000,1,2,'NONE')
        values=np.frombuffer(file.readframes(file.getnframes()),dtype='<i2')
        return values

@pytest.mark.parametrize('kind', ['wav','flac','mp3','m4a'])
@pytest.mark.parametrize('channels', [1,2])
def test_real_four_format_encoding_full_decode(kind,channels,tmp_path):
    source=tmp_path/('audio.'+kind);encoded(source,kind,channels=channels)
    target=tmp_path/'normalized.wav';meta=decode(source,target,max_duration=.2)
    assert meta.format==kind and meta.original_channels==channels
    assert meta.duration_sec==pytest.approx(.2,abs=1/44100)
    samples=read_wave(target);assert len(samples)==3200
    peak=np.argmax(np.abs(samples))
    assert peak/16000==pytest.approx(.1,abs=.003)

@pytest.mark.parametrize('rate',[8000,44100,48000,96000])
def test_supported_input_rates_preserve_pulse_time(rate,tmp_path):
    source=tmp_path/'audio.wav';pcm(source,rate=rate,seconds=1)
    meta=decode(source,tmp_path/'out.wav')
    samples=read_wave(tmp_path/'out.wav')
    assert meta.original_sample_rate_hz==rate and meta.normalized_samples==16000
    active=np.flatnonzero(np.abs(samples)>8000)
    assert active[0]/16000==pytest.approx(.5,abs=.0005)


def test_arithmetic_stereo_mean_not_energy_downmix(tmp_path):
    source=tmp_path/'stereo.wav'
    values=np.zeros((3200,2),dtype='<i2');values[500:2500,0]=20000;values[500:2500,1]=-10000
    with wave.open(str(source),'wb') as file:file.setnchannels(2);file.setsampwidth(2);file.setframerate(16000);file.writeframes(values.tobytes())
    decode(source,tmp_path/'out.wav')
    assert np.all(read_wave(tmp_path/'out.wav')[700:2300]==5000)


def test_silence_and_initial_silence_are_not_removed(tmp_path):
    source=tmp_path/'silence.wav'
    with wave.open(str(source),'wb') as file:file.setnchannels(1);file.setsampwidth(2);file.setframerate(16000);file.writeframes(b'\0\0'*16000)
    meta=decode(source,tmp_path/'silence-out.wav');assert meta.duration_sec==1 and not read_wave(tmp_path/'silence-out.wav').any()
    source=tmp_path/'late.wav';values=pcm(source,rate=16000,seconds=2)
    decode(source,tmp_path/'late-out.wav');assert np.argmax(np.abs(read_wave(tmp_path/'late-out.wav')))/16000==pytest.approx(1,abs=.001)


def test_quantized_short_duration_mapping_clamps_only_end(tmp_path):
    source=tmp_path/'short.wav';pcm(source,samples=18)
    meta=decode(source,tmp_path/'short-out.wav');assert meta.normalized_samples==7
    mapping=ClipMap(original_duration_sec=meta.duration_sec,offset_sec=0.0,duration_sec=meta.duration_sec)
    interval=mapping.map_interval(6/16000,7/16000)
    assert interval.start_sec==6/16000 and interval.end_sec==meta.duration_sec
    cropped=ClipMap(original_duration_sec=2.0,offset_sec=.5,duration_sec=.2)
    result=cropped.map_interval(.1,.15);assert result.start_sec==pytest.approx(.6) and result.end_sec==pytest.approx(.65)
    with pytest.raises(ValidationError):ClipMap(original_duration_sec=1.0,offset_sec=.9,duration_sec=.2)
    with pytest.raises(ValueError):cropped.map_interval(.1,float('inf'))


def test_aac_padding_boundary_is_cross_validated(tmp_path):
    source=tmp_path/'audio.m4a';encoded(source)
    meta=decode(source,tmp_path/'out.wav',max_duration=.2)
    assert meta.original_timeline_samples==8820 and meta.duration_sec==.2 and len(read_wave(tmp_path/'out.wav'))==3200


def test_positive_pts_empty_edit_is_explicitly_unsupported(tmp_path):
    source=tmp_path/'edited.m4a';encoded(source,positive_pts=44100)
    with pytest.raises(AudioFailure) as error:decode(source,tmp_path/'out.wav')
    assert error.value.code=='unsupported_audio' and not (tmp_path/'out.wav').exists()


def test_internal_pts_gap_is_not_silently_concatenated(tmp_path):
    source=tmp_path/'gap.m4a';encoded(source,gap=True)
    # This real AAC fixture has PTS gaps inconsistent with declared presentation
    # duration. Reject it rather than flattening or trusting the shorter header.
    with pytest.raises(AudioFailure) as error:decode(source,tmp_path/'out.wav')
    assert error.value.code=='audio_decode_failed'
    assert not (tmp_path/'out.wav').exists()

@pytest.mark.parametrize('kind',['wav','flac','mp3','m4a'])
def test_truncated_real_media_never_succeeds(kind,tmp_path):
    source=tmp_path/('audio.'+kind);encoded(source,kind)
    source.write_bytes(source.read_bytes()[:-5])
    with pytest.raises(AudioFailure):decode(source,tmp_path/'out.wav')
    assert not (tmp_path/'out.wav').exists()


def test_unknown_flac_duration_uses_full_decoded_samples(tmp_path):
    source=tmp_path/'unknown.flac';encoded(source,'flac')
    contents=bytearray(source.read_bytes())
    value=int.from_bytes(contents[18:26],'big')&~((1<<36)-1);contents[18:26]=value.to_bytes(8,'big')
    source.write_bytes(contents)
    meta=decode(source,tmp_path/'out.wav');assert meta.duration_sec==.2 and meta.original_timeline_samples==8820


def test_actual_duration_limit_and_output_limit_cleanup(tmp_path):
    source=tmp_path/'audio.wav';pcm(source,rate=16000,seconds=.2)
    with pytest.raises(AudioFailure) as error:decode(source,tmp_path/'long.wav',max_duration=.199)
    assert error.value.code=='duration_exceeded'
    with pytest.raises(AudioFailure):decode(source,tmp_path/'large.wav',max_output_bytes=100)
    assert not (tmp_path/'long.wav').exists() and not (tmp_path/'large.wav').exists()

@pytest.mark.parametrize('mode',['channels','rate','codec','extra_audio','video'])
def test_actual_stream_encoding_restrictions(mode,tmp_path):
    source=tmp_path/'input.wav'
    if mode=='channels':pcm(source,channels=3)
    elif mode=='rate':pcm(source,rate=4000)
    elif mode=='codec':
        with av.open(str(source),'w',format='wav') as output:
            stream=output.add_stream('pcm_mulaw',rate=8000);stream.layout='mono'
            frame=av.AudioFrame.from_ndarray(np.zeros((1,800),dtype='float32'),format='fltp',layout='mono');frame.sample_rate=8000
            for packet in stream.encode(frame):output.mux(packet)
            for packet in stream.encode(None):output.mux(packet)
    else:encoded(source,'m4a',extra_audio=mode=='extra_audio',video=mode=='video')
    with pytest.raises(AudioFailure) as error:decode(source,tmp_path/'out.wav')
    assert error.value.code=='unsupported_audio'


def test_playlist_magic_rejected_before_demux_or_external_access(tmp_path,monkeypatch):
    source=tmp_path/'pretend.wav';source.write_text('#EXTM3U\nhttp://127.0.0.1:1/SECRET\nfile:///SECRET',encoding='utf-8')
    def forbidden(*args,**kwargs):raise AssertionError('Demuxer must not open a playlist.')
    monkeypatch.setattr(av,'open',forbidden)
    with pytest.raises(AudioFailure) as error:decode(source,tmp_path/'out.wav')
    assert error.value.code=='unsupported_audio'


def test_mov_external_reference_and_huge_dref_rejected(tmp_path):
    source=tmp_path/'normal.m4a';encoded(source)
    contents=bytearray(source.read_bytes());url=contents.index(b'url ')
    external=bytearray(contents);external[url+4:url+8]=b'\0\0\0\0';source.write_bytes(external)
    with pytest.raises(AudioFailure) as error:decode(source,tmp_path/'out.wav')
    assert error.value.code=='unsupported_audio'
    original=bytearray(contents);dref=original.index(b'dref');original[dref+8:dref+12]=(2**31).to_bytes(4,'big');source.write_bytes(original)
    with pytest.raises(AudioFailure):decode(source,tmp_path/'huge.wav')

@pytest.fixture
def application(tmp_path):
    return create_app(RuntimeSettings(database_path=tmp_path/'db.sqlite3',storage_path=tmp_path/'meetings'),_audio_enabled=False)


def uploaded(app,payload,title='Real audio'):
    return app.state.files.create_uploaded(title,'audio.wav',io.BytesIO(payload))[0]


def runner(app,timeout=120):return AudioRunner(app.state.repository,app.state.files,app.state.request_logger,timeout=timeout)


def test_runner_real_preparation_idempotency_and_corruption_validation(application,tmp_path):
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(application):
        mid=uploaded(application,source.read_bytes());job=runner(application)
        assert job.run_one() and not job.run_one()
        status=application.state.repository.get_status(mid)
        assert status.stage=='vad' and status.status=='queued' and status.transcript_revision is None
        audio=application.state.repository.get_meeting(mid)['audio'];assert not audio.is_demo
        record,meta=job.normalized(mid);assert record['kind']=='processed' and meta.normalized_samples==3200
        c=application.state.database.connection
        assert c.execute("SELECT count(*) FROM files WHERE meeting_id=? AND kind='processed'",(mid,)).fetchone()[0]==1
        wrong=meta.model_dump();wrong['normalized_samples']=3201
        c.execute('UPDATE normalized_audio SET metadata_json=? WHERE meeting_id=?',(json.dumps(wrong),mid))
        with pytest.raises(ValueError):job.normalized(mid)
        c.execute('UPDATE normalized_audio SET metadata_json=? WHERE meeting_id=?',(meta.model_dump_json(),mid))
        original=c.execute("SELECT file_id FROM files WHERE meeting_id=? AND kind='original'",(mid,)).fetchone()[0]
        c.execute('UPDATE normalized_audio SET file_id=? WHERE meeting_id=?',(original,mid))
        with pytest.raises(AudioFailure):job.normalized(mid)
        job.close()


def test_failed_decode_preserves_original_without_fake_metadata(application):
    with TestClient(application):
        mid=uploaded(application,b'bad media SECRET')
        job=runner(application);assert job.run_one()
        status=application.state.repository.get_status(mid)
        assert status.status=='failed' and status.stage=='audio' and status.error.code=='unsupported_audio'
        assert application.state.repository.get_meeting(mid)['audio'] is None
        assert application.state.database.connection.execute("SELECT count(*) FROM files WHERE kind='processed'").fetchone()[0]==0
        assert not list(job.work_root.iterdir());job.close()


def test_result_registration_failure_rolls_back_only_new_output(application,tmp_path):
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(application):
        mid=uploaded(application,source.read_bytes())
        application.state.database.connection.execute("CREATE TRIGGER fail_normalized BEFORE INSERT ON normalized_audio BEGIN SELECT RAISE(FAIL,'SECRET'); END")
        job=runner(application);assert job.run_one()
        assert application.state.repository.get_status(mid).status=='failed'
        assert application.state.repository.get_meeting(mid)['audio'] is None
        assert application.state.database.connection.execute("SELECT count(*) FROM files WHERE kind='processed'").fetchone()[0]==0
        assert not list((application.state.files.root/mid/'processed').iterdir());job.close()


def test_mkdir_failure_leaves_failed_not_processing(application,tmp_path,monkeypatch):
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(application):
        mid=uploaded(application,source.read_bytes());job=runner(application)
        original=Path.mkdir
        def fail(path,*args,**kwargs):
            if path.parent==job.work_root:raise OSError('PRIVATE_SECRET')
            return original(path,*args,**kwargs)
        monkeypatch.setattr(Path,'mkdir',fail)
        assert job.run_one()
        assert application.state.repository.get_status(mid).status=='failed'
        assert not list(job.work_root.iterdir());job.close()


def test_live_owner_cannot_be_stolen_after_lease_expiry(application,tmp_path):
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(application):
        mid=uploaded(application,source.read_bytes());first=runner(application);second=runner(application)
        claim=first._claim();assert claim is not None
        application.state.database.connection.execute('UPDATE audio_jobs SET lease_until=0')
        assert second._claim() is None
        first._release(*claim)
        with ACTIVE_LOCK:ACTIVE.discard(claim[1])
        assert second.run_one();first.close();second.close()


def test_restart_recovers_dead_claim_and_orphan_workspace(application,tmp_path):
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(application):
        mid=uploaded(application,source.read_bytes());job=runner(application);claim=job._claim()
        application.state.database.connection.execute("UPDATE audio_jobs SET owner_pid=2147483000,owner_stamp='dead'")
        work=job.work_root/claim[1];work.mkdir();(work/'normalized.wav').write_bytes(b'partial')
        with ACTIVE_LOCK:ACTIVE.discard(claim[1])
        job.close()
        resumed=runner(application);assert not work.exists();assert resumed.run_one();assert application.state.repository.get_status(mid).stage=='vad';resumed.close()


def test_concurrent_runners_only_one_prepares(application,tmp_path):
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(application):
        from meettrace_backend.persistence import Database,Repository,FileStore
        mid=uploaded(application,source.read_bytes())
        other=Database(application.state.database.path);repo=Repository(other)
        files=FileStore(application.state.files.root,repo)
        jobs=[runner(application),AudioRunner(repo,files,application.state.request_logger)]
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda job:job.run_one(),jobs))
            assert results.count(True)==1
            assert application.state.database.connection.execute('SELECT count(*) FROM normalized_audio').fetchone()[0]==1
        finally:
            for job in jobs:job.close()
            other.close()


def test_pid_reuse_recovers_claim(application,tmp_path):
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(application):
        mid=uploaded(application,source.read_bytes());job=runner(application);claim=job._claim()
        application.state.database.connection.execute("UPDATE audio_jobs SET owner_stamp='different-process-creation'")
        resumed=runner(application)
        try:assert resumed.run_one() and application.state.repository.get_status(mid).stage=='vad'
        finally:
            with ACTIVE_LOCK:ACTIVE.discard(claim[1])
            job.close();resumed.close()


def test_unsupported_platform_is_not_ready(application,monkeypatch):
    import meettrace_backend.audio.runner as module
    monkeypatch.setattr(module.sys,'platform','unsupported')
    with TestClient(application):
        job=runner(application)
        assert not job.available and module.process_stamp(os.getpid()) is None
        job.close()


def test_zombie_process_is_not_live(monkeypatch):
    import meettrace_backend.audio.runner as module
    monkeypatch.setattr(module.sys,'platform','linux')
    monkeypatch.setattr(module.os,'kill',lambda *args:None)
    monkeypatch.setattr(Path,'read_text',lambda self,*args,**kwargs:'123 (worker name) Z '+ '0 '*21)
    assert module.process_stamp(123) is None


def test_missing_process_identity_keeps_audio_not_ready(application,monkeypatch):
    import meettrace_backend.audio.runner as module
    monkeypatch.setattr(module,'process_stamp',lambda pid:None)
    with TestClient(application):
        job=runner(application)
        assert not job.available and not job.run_one()
        job.close()


def test_clip_start_cannot_use_end_quantization_tolerance():
    with pytest.raises(ValidationError):ClipMap(original_duration_sec=1.0,offset_sec=1.000001,duration_sec=.000001)


def test_worker_exit_failure_leaves_no_output(tmp_path):
    output=tmp_path/'normalized.wav'
    with pytest.raises(AudioFailure):execute_decode(tmp_path/'missing.wav',output,threading.Event())
    assert not output.exists()


def test_timeout_terminates_decoder_and_cleans_work(application,tmp_path):
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(application):
        mid=uploaded(application,source.read_bytes());job=runner(application,timeout=.0001)
        assert job.run_one()
        assert application.state.repository.get_status(mid).error.code=='audio_decode_failed'
        assert not list(job.work_root.iterdir());job.close()


def test_active_runner_waits_for_original_registration(tmp_path):
    app=create_app(RuntimeSettings(database_path=tmp_path/'db.sqlite3',storage_path=tmp_path/'meetings'))
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(app):
        mid=app.state.repository.create_meeting('Delayed file','audio.wav')
        time.sleep(.3)
        assert app.state.repository.get_status(mid).stage=='upload' and app.state.repository.get_status(mid).status=='queued'
        app.state.files.save_file(mid,'original',io.BytesIO(source.read_bytes()))
        deadline=time.monotonic()+10
        while app.state.repository.get_status(mid).stage!='vad':
            assert time.monotonic()<deadline;time.sleep(.05)
        assert app.state.repository.get_meeting(mid)['audio'] is not None


def test_default_http_runner_prepares_actual_format_and_reports_failed_media(tmp_path):
    app=create_app(RuntimeSettings(database_path=tmp_path/'db.sqlite3',storage_path=tmp_path/'meetings'))
    source=tmp_path/'audio.wav';pcm(source)
    with TestClient(app) as client:
        accepted=client.post('/api/v1/meetings',files={'file':('misnamed.mp3',source.read_bytes(),'audio/mpeg')})
        assert accepted.status_code==202 and accepted.json()['status']['status']=='queued'
        mid=accepted.json()['meeting_id'];deadline=time.monotonic()+10
        while True:
            status=client.get(f'/api/v1/meetings/{mid}/status').json()
            if status['stage']=='vad' or status['status']=='failed':break
            assert time.monotonic()<deadline;time.sleep(.05)
        assert status['stage']=='vad' and status['status']=='queued'
        detail=client.get(f'/api/v1/meetings/{mid}').json();assert detail['audio']['format']=='wav' and not detail['audio']['is_demo']
        assert client.get(f'/api/v1/meetings/{mid}/audio').content==source.read_bytes()
        assert client.get(f'/api/v1/meetings/{mid}/transcript').status_code==409
        assert client.get(f'/api/v1/meetings/{mid}/summary').status_code==409
        bad=client.post('/api/v1/meetings',files={'file':('bad.wav',b'PRIVATE_SECRET','audio/wav')}).json()['meeting_id']
        deadline=time.monotonic()+10
        while True:
            response=client.get(f'/api/v1/meetings/{bad}/status');status=response.json()
            if status['status']=='failed':break
            assert time.monotonic()<deadline;time.sleep(.05)
        assert response.status_code==200 and status['stage']=='audio' and status['error']['code']=='unsupported_audio'
        assert 'PRIVATE_SECRET' not in response.text
        assert client.get(f'/api/v1/meetings/{bad}').status_code==409
        assert client.get('/api/v1/health').json()['capabilities']['audio']['state']=='ready'
        assert not client.get('/api/v1/health').json()['processing_ready']
