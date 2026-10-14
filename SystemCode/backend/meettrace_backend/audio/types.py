"""Internal sample-derived preparation metadata and original-time mapping."""
from typing import Annotated, Literal
from pydantic import Field, model_validator
from meettrace_contracts import Contract, Sec, Interval

class PreparedAudio(Contract):
    format: Literal['wav','flac','mp3','m4a']
    original_sample_rate_hz: Annotated[int,Field(ge=8000,le=96000)]
    original_channels: Literal[1,2]
    duration_sec: Annotated[float,Field(gt=0,le=3600,allow_inf_nan=False)]
    original_timeline_samples: Annotated[int,Field(gt=0)]
    normalized_samples: Annotated[int,Field(gt=0)]
    sample_rate_hz: Literal[16000]=16000
    channels: Literal[1]=1
    subtype: Literal['PCM16']='PCM16'
    pts_origin_sec: Annotated[float,Field(allow_inf_nan=False)]
    decoder_version: str

    @model_validator(mode='after')
    def sample_consistency(self):
        import math
        if abs(self.duration_sec-self.original_timeline_samples/self.original_sample_rate_hz)>1e-9 or self.normalized_samples!=max(1,math.floor(self.original_timeline_samples*16000/self.original_sample_rate_hz+0.5)):
            raise ValueError('Prepared sample counts and duration differ.')
        return self

class ClipMap(Contract):
    original_duration_sec: Annotated[float,Field(gt=0,le=3600,allow_inf_nan=False)]
    offset_sec: Sec
    duration_sec: Annotated[float,Field(gt=0,allow_inf_nan=False)]

    @model_validator(mode='after')
    def bounds(self):
        if self.offset_sec>=self.original_duration_sec or self.offset_sec+self.duration_sec>self.original_duration_sec+1/16000:
            raise ValueError('Clip exceeds original recording.')
        return self

    def map_interval(self,start_sec,end_sec):
        value=Interval(start_sec=start_sec,end_sec=end_sec)
        if value.end_sec>self.duration_sec+1/16000:raise ValueError('Local time exceeds clip.')
        end=min(self.offset_sec+value.end_sec,self.offset_sec+self.duration_sec,self.original_duration_sec)
        return Interval(start_sec=self.offset_sec+value.start_sec,end_sec=end)
