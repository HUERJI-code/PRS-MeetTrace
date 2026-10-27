"""Architectures for the authorized experimental VAD weight bundles."""
import torch
from torch import nn

from meettrace_vad.tcn_model import TCN, Residual

class CRNN(nn.Module):
    def __init__(self):
        super().__init__()
        self.conv=nn.Conv1d(40,24,5,padding=2)
        self.gru=nn.GRU(24,24,batch_first=True)
        self.head=nn.Linear(24,1)
    def forward(self,x):
        h=torch.relu(self.conv(x)).transpose(1,2)
        h,_=self.gru(h)
        return self.head(h).squeeze(-1)
