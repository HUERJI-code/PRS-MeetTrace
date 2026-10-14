"""Real local-only full decode in a disposable bounded worker process."""
import json
import math
from pathlib import Path
import struct
import sys
import wave
from fractions import Fraction
from .types import PreparedAudio

class AudioFailure(Exception):
    def __init__(self,code):self.code=code


def decoder_available():
    try:
        import av,numpy
        if av.__version__!='18.1.0' or numpy.__version__!='2.3.4':return False
        for codec in ('pcm_s16le','flac','mp3','aac'):av.codec.Codec(codec,'r')
        return True
    except (ImportError,Exception):return False


def mp4_boxes(file,start,end):
    count=0
    position=start
    while position<end:
        count+=1
        if count>4096:raise AudioFailure('unsupported_audio')
        if end-position<8:raise AudioFailure('audio_decode_failed')
        file.seek(position);header=file.read(8);size,kind=struct.unpack('>I4s',header);length=8
        if size==1:
            extended=file.read(8)
            if len(extended)!=8:raise AudioFailure('audio_decode_failed')
            size=struct.unpack('>Q',extended)[0];length=16
        elif size==0:size=end-position
        if size<length or position+size>end:raise AudioFailure('audio_decode_failed')
        yield kind,position+length,position+size
        position+=size


def validate_mp4_references(file,start,end,depth=0):
    if depth>8:raise AudioFailure('unsupported_audio')
    for kind,content,stop in mp4_boxes(file,start,end):
        if kind in (b'moov',b'trak',b'mdia',b'minf',b'dinf',b'edts'):
            validate_mp4_references(file,content,stop,depth+1)
        elif kind==b'elst':
            file.seek(content);head=file.read(8)
            if len(head)!=8 or head[0] not in (0,1):raise AudioFailure('audio_decode_failed')
            count=struct.unpack('>I',head[4:])[0]
            if count!=1:raise AudioFailure('unsupported_audio')
            entry=file.read(20 if head[0] else 12)
            if len(entry)!=(20 if head[0] else 12):raise AudioFailure('audio_decode_failed')
            media_time=struct.unpack('>q' if head[0] else '>i',entry[8:16] if head[0] else entry[4:8])[0]
            if media_time<0 or entry[-4:]!=b'\0\1\0\0':raise AudioFailure('unsupported_audio')
        elif kind==b'dref':
            file.seek(content);head=file.read(8)
            if len(head)!=8:raise AudioFailure('audio_decode_failed')
            count=struct.unpack('>I',head[4:])[0]
            if count>16:raise AudioFailure('unsupported_audio')
            seen=0
            for entry,payload,limit in mp4_boxes(file,content+8,stop):
                seen+=1
                file.seek(payload);flags=file.read(4)
                if entry!=b'url ' or len(flags)!=4 or int.from_bytes(flags,'big')!=1 or limit-payload!=4:
                    raise AudioFailure('unsupported_audio')
            if count!=seen:raise AudioFailure('audio_decode_failed')


def preflight(file):
    size=file.seek(0,2);file.seek(0);header=file.read(16)
    if not 0<size<=209715200:raise AudioFailure('unsupported_audio')
    expected=None
    if header[:4] in (b'RIFF',b'RIFX') and header[8:12]==b'WAVE':
        endian='<' if header[:4]==b'RIFF' else '>'
        if struct.unpack(endian+'I',header[4:8])[0]+8!=size:raise AudioFailure('audio_decode_failed')
        position=12;align=None;data_size=None
        while position<size:
            if size-position<8:raise AudioFailure('audio_decode_failed')
            file.seek(position);kind,length=struct.unpack(endian+'4sI',file.read(8))
            if position+8+length>size:raise AudioFailure('audio_decode_failed')
            if kind==b'fmt ':
                if length<16:raise AudioFailure('audio_decode_failed')
                info=file.read(16);align=struct.unpack(endian+'H',info[12:14])[0]
            if kind==b'data':
                if data_size is not None:raise AudioFailure('unsupported_audio')
                data_size=length
            position+=8+length+(length%2)
        if align is None or not align or data_size is None or data_size%align:raise AudioFailure('audio_decode_failed')
        expected=data_size//align
        kind='wav';demuxer='wav'
    elif header[:4]==b'fLaC':
        file.seek(4);meta=file.read(4);length=int.from_bytes(meta[1:],'big')
        if len(meta)!=4 or meta[0]&127!=0 or length!=34:raise AudioFailure('audio_decode_failed')
        block=file.read(34)
        if len(block)!=34:raise AudioFailure('audio_decode_failed')
        expected=int.from_bytes(block[10:18],'big')&((1<<36)-1)
        kind='flac';demuxer='flac'
    elif header[4:8]==b'ftyp':
        validate_mp4_references(file,0,size)
        kind='m4a';demuxer='mov'
    elif header[:3]==b'ID3' or len(header)>=2 and header[0]==255 and header[1]&224==224:
        # Verify every complete Layer III frame so truncated final packets cannot
        # be silently accepted by FFmpeg's otherwise tolerant MP3 demuxer.
        position=0
        if header[:3]==b'ID3':
            if any(v&128 for v in header[6:10]):raise AudioFailure('audio_decode_failed')
            position=10+sum(v<<(7*(3-i)) for i,v in enumerate(header[6:10]))+(10 if header[5]&16 else 0)
        frames=0
        while position<size:
            file.seek(position);frame=file.read(4)
            if size-position==128 and frame[:3]==b'TAG':position=size;break
            if len(frame)!=4 or frame[0]!=255 or frame[1]&224!=224:raise AudioFailure('audio_decode_failed')
            version=(frame[1]>>3)&3;layer=(frame[1]>>1)&3;rate_index=(frame[2]>>2)&3;bitrate_index=frame[2]>>4
            if version==1 or layer!=1 or rate_index==3 or bitrate_index not in range(1,15):raise AudioFailure('unsupported_audio')
            rates=(44100,48000,32000);rate=rates[rate_index]//(1 if version==3 else 2 if version==2 else 4)
            bitrates=(0,32,40,48,56,64,80,96,112,128,160,192,224,256,320) if version==3 else (0,8,16,24,32,40,48,56,64,80,96,112,128,144,160)
            length=(144000 if version==3 else 72000)*bitrates[bitrate_index]//rate+((frame[2]>>1)&1)
            if position+length>size:raise AudioFailure('audio_decode_failed')
            position+=length;frames+=1
        if frames==0:raise AudioFailure('audio_decode_failed')
        kind='mp3';demuxer='mp3'
    else:raise AudioFailure('unsupported_audio')
    file.seek(0)
    return kind,demuxer,expected


def decode(source,output,max_duration=3600.0,max_output_bytes=115200044):
    import av
    import numpy as np
    av.logging.set_level(av.logging.PANIC)
    output_created=False;success=False
    try:
        with Path(source).open('rb') as file:
            kind,demuxer,expected=preflight(file)
            # Explicit demuxer + custom local IO + empty protocol whitelist.
            # MOV references were already checked before opening the demuxer.
            with av.open(file,mode='r',format=demuxer,options={'protocol_whitelist':'','enable_drefs':'0','use_absolute_path':'0','err_detect':'explode'}) as container:
                if len(container.streams)!=1 or container.streams[0].type!='audio':raise AudioFailure('unsupported_audio')
                stream=container.streams.audio[0];codec=stream.codec_context
                name=codec.name
                allowed={'wav':{'pcm_u8','pcm_s16le','pcm_s24le','pcm_s32le','pcm_s16be','pcm_s24be','pcm_s32be'},'flac':{'flac'},'mp3':{'mp3','mp3float'},'m4a':{'aac'}}
                if name not in allowed[kind]:raise AudioFailure('unsupported_audio')
                rate=codec.sample_rate;channels=len(codec.layout.channels)
                if rate not in range(8000,96001) or channels not in (1,2):raise AudioFailure('unsupported_audio')
                codec.options={'err_detect':'explode'}
                codec.thread_count=1
                origin=Fraction(container.start_time,av.time_base) if container.start_time is not None else Fraction(stream.start_time or 0)*stream.time_base if stream.time_base is not None else Fraction(0)
                if kind=='m4a' and abs(float(origin))>1/rate:raise AudioFailure('unsupported_audio')
                converter=av.AudioResampler(format='fltp',layout=codec.layout.name,rate=rate)
                resampler=av.AudioResampler(format='s16',layout='mono',rate=16000)
                presentation_samples=math.floor(float(Fraction(stream.duration)*stream.time_base*rate)+0.5) if kind=='m4a' and stream.duration is not None and stream.time_base is not None else None
                packet_end_max=None
                cursor=0;decoded_count=0;written=0
                with Path(output).open('xb') as output_file, wave.open(output_file,'wb') as wav:
                    output_created=True
                    wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000)
                    def emit(samples):
                        nonlocal cursor,written
                        if not len(samples):return
                        if (cursor+len(samples))/rate>max_duration:raise AudioFailure('duration_exceeded')
                        frame=av.AudioFrame.from_ndarray(samples.reshape(1,-1).astype('float32'),format='fltp',layout='mono')
                        frame.sample_rate=rate;frame.time_base=Fraction(1,rate);frame.pts=cursor;cursor+=len(samples)
                        for normalized in resampler.resample(frame):
                            values=normalized.to_ndarray().astype('<i2',copy=False)
                            if 44+(written+normalized.samples)*2>max_output_bytes:raise AudioFailure('audio_decode_failed')
                            wav.writeframesraw(values.tobytes());written+=normalized.samples
                    for packet in container.demux(stream):
                        if packet.is_corrupt:raise AudioFailure('audio_decode_failed')
                        packet_end=None
                        if packet.pts is not None and packet.duration and packet.time_base is not None:
                            packet_end=math.floor(float((Fraction(packet.pts+packet.duration)*packet.time_base-origin)*rate)+0.5)
                            packet_end_max=packet_end if packet_end_max is None else max(packet_end_max,packet_end)
                        for frame in packet.decode():
                            if frame.sample_rate!=rate or len(frame.layout.channels)!=channels or frame.samples>65536 or frame.is_corrupt:raise AudioFailure('audio_decode_failed')
                            decoded_count+=frame.samples
                            for floating in converter.resample(frame):
                                samples=floating.to_ndarray().mean(axis=0,dtype=np.float64).astype(np.float32)
                                position=math.floor(float((Fraction(frame.pts)*frame.time_base-origin)*rate)+0.5) if frame.pts is not None and frame.time_base is not None else cursor
                                if position<cursor:
                                    overlap=cursor-position
                                    if cursor and overlap>1:raise AudioFailure('audio_decode_failed')
                                    samples=samples[min(overlap,len(samples)):]
                                elif position>cursor:
                                    gap=position-cursor
                                    if (cursor+gap)/rate>max_duration:raise AudioFailure('duration_exceeded')
                                    while gap:
                                        count=min(gap,65536);emit(np.zeros(count,dtype=np.float32));gap-=count
                                if presentation_samples is not None and position+len(samples)>presentation_samples:
                                    excess=position+len(samples)-presentation_samples
                                    if excess>1024 or packet_end is None or abs(packet_end-presentation_samples)>1:
                                        raise AudioFailure('audio_decode_failed')
                                    samples=samples[:max(0,presentation_samples-max(position,cursor))]
                                emit(samples)
                    if presentation_samples is not None and (abs(cursor-presentation_samples)>1 or packet_end_max is None or abs(packet_end_max-presentation_samples)>1):
                        raise AudioFailure('audio_decode_failed')
                    if expected and decoded_count!=expected:raise AudioFailure('audio_decode_failed')
                    if not cursor:raise AudioFailure('audio_decode_failed')
                    target=max(1,math.floor(cursor*16000/rate+0.5))
                    # Boundary zero-extension feeds the resampling filter even for
                    # sub-millisecond recordings; it never extends the output timeline.
                    padding=av.AudioFrame.from_ndarray(np.zeros((1,1024),dtype=np.float32),format='fltp',layout='mono')
                    padding.sample_rate=rate;padding.time_base=Fraction(1,rate);padding.pts=cursor
                    for normalized in [*resampler.resample(padding),*resampler.resample(None)]:
                        count=min(normalized.samples,max(0,target-written))
                        if 44+(written+count)*2>max_output_bytes:raise AudioFailure('audio_decode_failed')
                        if count:wav.writeframesraw(normalized.to_ndarray()[:,:count].astype('<i2',copy=False).tobytes());written+=count
                if abs(written-target)>1 or 44+target*2>max_output_bytes:raise AudioFailure('audio_decode_failed')
                # Correct only <=1-sample resampler rounding, never conceal missing frames.
                with Path(output).open('r+b') as result:
                    result.truncate(44+target*2)
                    result.seek(4);result.write(struct.pack('<I',36+target*2));result.seek(40);result.write(struct.pack('<I',target*2))
                with wave.open(str(output),'rb') as normalized:
                    if (normalized.getframerate(),normalized.getnchannels(),normalized.getsampwidth(),normalized.getnframes())!=(16000,1,2,target):raise AudioFailure('audio_decode_failed')
                prepared=PreparedAudio(format=kind,original_sample_rate_hz=rate,original_channels=channels,duration_sec=cursor/rate,
                                     original_timeline_samples=cursor,normalized_samples=target,pts_origin_sec=float(origin),decoder_version='PyAV 18.1.0')
                success=True
                return prepared
    except AudioFailure:raise
    except Exception:raise AudioFailure('audio_decode_failed') from None
    finally:
        if output_created and not success:Path(output).unlink(missing_ok=True)


def main():
    source,output=sys.argv[1:3]
    try:
        result=decode(source,output,float(sys.argv[3]),int(sys.argv[4]))
        print(json.dumps({'ok':True,'audio':result.model_dump(mode='json')}))
        return 0
    except AudioFailure as error:
        print(json.dumps({'ok':False,'code':error.code}))
        return 1
    except BaseException:
        print(json.dumps({'ok':False,'code':'audio_decode_failed'}))
        return 1

if __name__=='__main__':raise SystemExit(main())
