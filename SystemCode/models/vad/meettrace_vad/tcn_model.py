"""Frozen residual TCN architecture for the epoch-6 bundle."""
import torch
from torch import nn

class Residual(nn.Module):
    def __init__(self, dilation):
        super().__init__()
        self.net = nn.Sequential(nn.Conv1d(24,24,3,padding=dilation,dilation=dilation),nn.ReLU(),nn.Conv1d(24,24,1))
    def forward(self,x):
        return torch.relu(x+self.net(x))

class TCN(nn.Module):
    def __init__(self):
        super().__init__()
        self.net=nn.Sequential(nn.Conv1d(40,24,1),nn.ReLU(),*[Residual(d) for d in (1,2,4,8,16)],nn.Conv1d(24,1,1))
    def forward(self,x):
        return self.net(x).squeeze(1)
