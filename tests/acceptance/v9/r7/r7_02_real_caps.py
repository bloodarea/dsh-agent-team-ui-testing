"""Recess generated facial skin and socket closures behind the retained surface."""
import numpy as np
from r7_02_anime_caps import _check


def recess(co, hubs, fans, meta, *, eye=False):
    if hubs is None or not len(hubs):
        return hubs, fans, meta
    nv = len(co)
    hubs = hubs.copy()
    v = co[fans[:, :2]]
    x,y,z = v.transpose(2,0,1)
    front = (x>.010)&(np.abs(y)<.078)&(z>.300)&(z<.486)
    selected = np.ones(len(hubs), dtype=bool) if eye else np.zeros(len(hubs), dtype=bool)
    selected[fans[front.any(axis=1),2]-nv] = True
    use = selected[fans[:,2]-nv]
    if not use.any():
        return hubs,fans,meta
    rim=fans[use]
    a,b,c=rim.T
    keys=(c[:,None].astype(np.int64)<<32)+rim[:,:2]
    unique, inv, count=np.unique(keys.ravel(),return_inverse=True,return_counts=True)
    if not np.all(count==2):
        raise ValueError('expected simple closure fans')
    vi=(unique&0xffffffff).astype(np.int32)
    hi=(unique>>32).astype(np.int32)-nv
    p=co[vi].astype(np.float64)
    x,y,z=p.T
    weight=np.clip(np.minimum.reduce([(x+.030)/.025,(.087-abs(y))/.009,
                                    (z-.270)/.030,(.50-z)/.014]),0,1)
    if eye:
        weight.fill(1)
    depth=.043 if eye else .027
    target=np.full(len(x),depth)
    if not eye:
        outer=np.clip(np.maximum((abs(y)-.018)/.012,(.37-z)/.025),0,1)
        target-=.042*outer
    whole=selected.copy()
    whole[hi[weight<1]]=False
    hubs[whole,0]=np.minimum(hubs[whole,0],depth)
    if not eye:
        # The giant fringe/temple loop has a hub at x=20.765mm,z=333mm.
        # Rays through the lower hair hit its BACK fan 9-30mm before original hair;
        # retreat the facial hubs and outer ring behind the side/neck hair.
        facial=selected&(hubs[:,2]>.27)&(hubs[:,2]<.49)
        hubs[facial,0]=np.minimum(hubs[facial,0],-.015)
    inner=p+(hubs[hi]-p)*(.025*(1-weight)+.0003*weight)[:,None]
    inner[:,0]-=weight*np.maximum(.002,x-target)
    inner=inner.astype(np.float32)
    ia,ib=(inv.reshape(-1,2).astype(np.int32)+nv+len(hubs)).T
    walls=np.concatenate([np.column_stack((a,b,ib)),np.column_stack((a,ib,ia)),np.column_stack((ia,ib,c))])
    extra=np.concatenate([hubs,inner])
    xyz=np.concatenate([co,extra])
    if _check(rim,walls,xyz)!=len(rim):
        raise ValueError('closure rim changed')
    original=fans[~use]
    t=np.concatenate([original,walls])
    n,k=len(original),len(rim)
    q=xyz[t].astype(np.float64)
    area=.5*np.linalg.norm(np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0]),axis=1)
    rec=dict(meta,cap_tris=len(t),link_tris=n+2*k,cap_area=float(area.sum()),cap_area_max_tri=float(area.max()),
             collar_loops=int(selected.sum()),collar_rim_edges=k,collar_depth_x_m=depth,
             collar_check='rim preserved, paired interior edges, no duplicate or zero-area wall faces',
             face_ranges_local={'original_fans':[0,n],'rim_wall':[n,n+k],'inner_wall':[n+k,n+2*k],'back_fan':[n+2*k,n+3*k]})
    return extra,t,rec
