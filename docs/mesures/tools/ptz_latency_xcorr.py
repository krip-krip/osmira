"""Lag between head speed (from #APC polls) and picture motion (frame differences)."""
import json, sys, numpy as np
d=json.load(open(sys.argv[1]))
fr=np.array(d["frames"]); 
polls=sorted(p for m in d["moves"][1:] for p in m["polls"])
t=np.array([p[0] for p in polls]); pan=np.array([int(p[1][3:7],16) for p in polls],float)
vel=np.abs(np.diff(pan)/np.diff(t)); tv=(t[1:]+t[:-1])/2
t0,t1=tv[0],tv[-1]
grid=np.arange(t0,t1,0.005)
v=np.interp(grid,tv,vel)
f=fr[(fr[:,0]>t0-2)&(fr[:,0]<t1+2)]
best=[]
for lag in np.arange(0,1.5,0.005):
    fd=np.interp(grid+lag,f[:,0],f[:,1])
    best.append((np.corrcoef(v,fd)[0,1],lag))
best.sort(reverse=True); print("best lag ms", [ (round(l*1000),round(c,3)) for c,l in best[:5]])
# show one move trace
m=d["moves"][2]; s=m["send"]
print("move", m["code"], "send=0; frames diff every 20ms:")
sel=fr[(fr[:,0]>s-0.1)&(fr[:,0]<s+2.0)]
print(" ".join(f"{int((a-s)*1000)}:{b:.1f}" for a,b in sel[::2]))
print("polls:", " ".join(f"{int((a-s)*1000)}:{p[3:7]}" for a,p in m["polls"][:20]))
