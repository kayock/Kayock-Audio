"""Standalone host verifies the actual DLL. Never touches Windows audio."""
import ctypes as c
import math
from pathlib import Path
import random
import sys

IP=c.c_ssize_t
I=c.c_int32
P=c.c_void_p
F=c.c_float
BF=c.POINTER(c.POINTER(F))
DISP=c.CFUNCTYPE(IP,P,I,I,IP,P,F)
PROCESS=c.CFUNCTYPE(None,P,BF,BF,I)
SET=c.CFUNCTYPE(None,P,I,F)
GET=c.CFUNCTYPE(F,P,I)

class Fx(c.Structure):
    _fields_=[("magic",I),("dispatch",DISP),("process",PROCESS),("set",SET),("get",GET),
              *[(n,I) for n in ("programs","params","inputs","outputs","flags")],
              ("r1",IP),("r2",IP),("delay",I),("rq",I),("oq",I),("ratio",F),
              ("obj",P),("user",P),("uid",I),("ver",I),("replace",PROCESS),("rD",P),("reserved",c.c_char*56)]

@DISP
def host(*args):
    return 2400 if args[1]==1 else 0

def load(file):
    dll=c.CDLL(str(Path(file).resolve()))
    entry=dll.VSTPluginMain
    entry.argtypes=[DISP]
    entry.restype=c.POINTER(Fx)
    return dll,entry(host)

def process(fx, left, right, alias=False):
    assert len(left)==len(right)
    n=len(left)
    a,b=(F*n)(*left),(F*n)(*right)
    inp=(c.POINTER(F)*2)(a,b)
    l,r=(a,b) if alias else ((F*n)(),(F*n)())
    out=(c.POINTER(F)*2)(l,r)
    fx.contents.replace(fx,inp,out,n)
    return list(l),list(r)

def main(file):
    life,fx=load(file)
    assert fx and c.sizeof(Fx)==192 and fx.contents.magic==0x56737450
    assert (fx.contents.inputs,fx.contents.outputs,fx.contents.params,fx.contents.delay)==(2,2,1,0)
    assert fx.contents.flags&16
    name=c.create_string_buffer(8)
    fx.contents.dispatch(fx,8,0,0,name,0)
    assert name.value==b"Gain"
    assert fx.contents.dispatch(fx,58,0,0,None,0)==2400
    checks=0
    try:
        for sr in (44100,48000,96000):
            fx.contents.dispatch(fx,10,0,0,None,sr)
            for norm, expected in ((0,0),(.5,3),(1,6)):
                fx.contents.dispatch(fx,12,0,1,None,0)
                fx.contents.set(fx,0,norm)
                l,r=process(fx,[.1]*128,[.05]*128,alias=True)
                assert abs(20*math.log10(l[0]/.1)-expected)<.002
                assert abs(l[-1]/r[-1]-2)<1e-5
                checks+=2
            fx.contents.dispatch(fx,12,0,1,None,0)
            l,r=process(fx,[.99,0,.1,.1],[.495,1.,.05,.05])
            assert abs(l[0]-.7943282347)<1e-6
            assert abs(l[0]/r[0]-2)<1e-5 and 0.79432<r[1]<.79434
            assert l[3]>=l[2] and l[3]<.199
            checks+=4
        rng=random.Random(7)
        for n in (1,7,64,512,8192):
            xs=[rng.uniform(-3,3) for _ in range(n)]
            ys=xs[::-1]
            l,r=process(fx,xs,ys)
            assert all(math.isfinite(v) and abs(v)<=.794329 for v in l+r)
            checks+=1
        l,r=process(fx,[float("nan"),float("inf")],[0,float("-inf")])
        assert all(v==0 for v in l+r)
        checks+=1
        for bad,expect in ((-1,0),(2,1),(float("nan"),1)):
            fx.contents.set(fx,0,bad)
            assert abs(fx.contents.get(fx,0)-expect)<1e-5
            checks+=1
    finally:
        fx.contents.dispatch(fx,1,0,0,None,0)
    print(f"{checks} standalone DLL checks passed. No Windows audio session used.")
if __name__=="__main__":
    main(sys.argv[1])
