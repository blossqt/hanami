"""Close-up cherry blossoms in fine pixel art: petals are small curved sheets in space, seen on a grid of
art pixels and coloured from a short ramp of flat tones. Everything is made of numpy points."""
import numpy as np
from math import tau, pi, sin, cos, radians as rad
LIGHT = np.array([-.42, -.55, .72]); LIGHT = LIGHT/np.linalg.norm(LIGHT)

def rot(ax=0, ay=0, az=0):
    """degrees: nod (about x), turn (about y), roll (about z)"""
    a, b, c = rad(ax), rad(ay), rad(az)
    X = np.array([[1,0,0],[0,cos(a),-sin(a)],[0,sin(a),cos(a)]])
    Y = np.array([[cos(b),0,sin(b)],[0,1,0],[-sin(b),0,cos(b)]])
    Z = np.array([[cos(c),-sin(c),0],[sin(c),cos(c),0],[0,0,1]])
    return Z @ Y @ X

class Scene:
    def __init__(self, w, h):
        self.w, self.h, self.bits, self.n = w, h, [], 0
    def add(self, p, tone, ramp, blush=0., own=None):
        """p: n x 3 (x right, y down, z to the eye), in art pixels"""
        n = len(p)
        if own is None: self.n += 1; own = self.n
        self.bits.append((p, np.broadcast_to(np.asarray(tone, float), n), np.full(n, ramp),
                          np.broadcast_to(np.asarray(blush, float), n), np.full(n, own)))
    def draw(self, ramps, shade=1.0, edge=0.):
        """ramps: list of (colours fresh, colours blushed), each k x 3 from dark to light -> RGBA"""
        P, T, R, B, O = (np.concatenate(c) for c in zip(*self.bits))
        x, y = np.floor(P[:,0]).astype(int), np.floor(P[:,1]).astype(int)
        ok = (x>=0)&(x<self.w)&(y>=0)&(y<self.h)
        x, y, z, T, R, B, O = x[ok], y[ok], P[ok,2], T[ok], R[ok], B[ok], O[ok]
        o = np.argsort(z, kind='stable'); x, y, z, T, R, B, O = (a[o] for a in (x,y,z,T,R,B,O))
        shape = (self.h, self.w)
        own = np.zeros(shape, int); dep = np.full(shape, -1e9); tone = np.zeros(shape); ramp = np.zeros(shape, int); bl = np.zeros(shape)
        own[y,x]=O; dep[y,x]=z; tone[y,x]=T; ramp[y,x]=R; bl[y,x]=B
        dark = np.zeros(shape)
        for dx, dy, k in ((1,0,.20),(-1,0,.13),(0,1,.20),(0,-1,.13),(2,2,.12),(3,4,.09),(5,6,.06)):
            o2, d2 = np.roll(own,(dy,dx),(0,1)), np.roll(dep,(dy,dx),(0,1))     # what is up and left of it shades it
            dark += k*((o2!=own)&(o2>0)&(d2>dep+.8))
        tone = tone - np.minimum(dark,.42)*shade
        if edge:                              # a rim that shows on a bright window
            for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)): tone = np.where(np.roll(own,(dy,dx),(0,1))==0, np.minimum(tone,edge), tone)
        out = np.zeros(shape+(4,), np.uint8)
        for i,(a,b) in enumerate(ramps):
            m = (own>0)&(ramp==i)
            if not m.any(): continue
            a, b = np.asarray(a,float), np.asarray(b,float); k = len(a)
            q = np.clip(np.round(tone[m]*(k-1)),0,k-1).astype(int)
            s = (np.round(np.clip(bl[m],0,1)*6)/6)[:,None]
            out[m,:3] = np.round(a[q]*(1-s)+b[q]*s); out[m,3]=255
        return out

class Near(Scene):
    """the same, k times as big: mid, in the drawing's own measure, comes to lie at (x, y)"""
    def __init__(self, w, h, mid, at, k):
        super().__init__(w, h); self.mid, self.at, self.k = np.array([*mid,0.]), np.array([*at,0.]), k
    def add(self, p, tone, ramp, blush=0., own=None):
        self.n += 1; q = (p-self.mid)*self.k+self.at
        for dx in (0,.95):                    # four of each point, so that none of the bigger grid is missed
            for dy in (0,.95): super().add(q+np.array([dx,dy,0.]), tone, ramp, blush, own=self.n)

def hexs(s): return [tuple(int(c[i:i+2],16) for i in (0,2,4)) for c in s.split()]

def petal(sc, R, at, phi, L, wide=.42, lift=20, bend=-10, cup=.5, notch=.10, nw=.10, ruffle=0., r0=2, z0=0,
          tone=None, ramp=0, blush=None, vein=.13, seed=0, twist=0, rise=1.45, dens=.55, q=.58, lo=.0):
    """lift: degrees up out of the flower's plane at its foot, and bend: more of it by the tip"""
    ns, nt = max(6,int(L/dens)), max(6,int(2*wide*L/dens))
    s, t = np.meshgrid((np.arange(ns)+.5)/ns, ((np.arange(nt)+.5)/nt*2-1)*wide*L)
    s, t = s.ravel(), t.ravel()
    h = wide*L*np.sin(pi*np.minimum(s**rise,1))**q
    h = np.maximum(h, wide*L*.17*(s<.35))
    if ruffle: h = h*(1+ruffle*np.sin(s*23+seed*1.7))
    tip = 1-notch*np.maximum(0,1-(np.abs(t)/(nw*L))**.8)
    if ruffle: tip = tip-ruffle*.45*(1+np.sin(t/L*34+seed*2.1))*.5
    k = (np.abs(t)<=h)&(s<=tip); s, t, h = s[k], t[k], h[k]
    e = np.radians(lift)+np.radians(bend)*s
    g = np.linspace(0,1,65); eg = np.radians(lift)+np.radians(bend)*g
    cr = np.concatenate([[0],np.cumsum((np.cos(eg[1:])+np.cos(eg[:-1]))/2)/64]); cz = np.concatenate([[0],np.cumsum((np.sin(eg[1:])+np.sin(eg[:-1]))/2)/64])
    r, z = r0+L*np.interp(s,g,cr), z0+L*np.interp(s,g,cz)
    d = cup*t*t/L + (ruffle*1.2*np.sin(t/L*17+seed)*s*s*L*.12 if ruffle else 0)
    r, z = r-np.sin(e)*d, z+np.cos(e)*d
    tw = np.radians(twist)*s; tt = t*np.cos(tw); z = z+t*np.sin(tw)
    c, si = cos(rad(phi)), sin(rad(phi))
    p = np.stack([r*c-tt*si, r*si+tt*c, z],1)
    sl = 2*cup*t/L
    N = np.stack([-np.sin(e)*c+sl*si, -np.sin(e)*si-sl*c, np.cos(e)],1); N /= np.linalg.norm(N,axis=1)[:,None]
    p = p @ R.T + np.asarray(at,float); N = N @ R.T
    back = N[:,2]<0; lit = np.abs(N @ LIGHT)
    u = t/np.maximum(h,1e-6)
    far = np.hypot(s,t/L)                     # from the flower's middle, so its shades lie in rings
    v = tone(far,u) if tone else .5+.3*far
    v = v+.42*(lit-.72)-.10*back
    if vein:                                  # fine veins fanning from the foot
        w = np.abs(((u*2.5+.5)%1)-.5)*np.maximum(h,1)/2.5
        v = v-vein*((w<.5)&(np.abs(u)<.93)&(s>.14)&(s<.62+.13*np.cos(np.round(u*2.5)*2.3+seed)))
    v = v+.07*((h-np.abs(t)<1.2)|(tip[k]-s<1.3/L))*(~back)      # a light rim
    sc.add(p, np.clip(v,0,1), ramp, 0 if blush is None else blush(far,u))

def tube(sc, a, b, r0, r1, ramp, tone=.5, sag=0, mid=None, n=None):
    """a stalk or a branch from a to b, thick r0 to r1; mid: what it bends toward"""
    a, b = np.asarray(a,float), np.asarray(b,float); L = np.linalg.norm(b-a)
    m = (a+b)/2+np.array([0,sag,0]) if mid is None else np.asarray(mid,float)
    k = np.linspace(0,1,max(3,int(L*2.2)))[:,None]; c = (1-k)**2*a+2*k*(1-k)*m+k*k*b
    wide(sc, c, r0+(r1-r0)*k[:,0], ramp, tone)
    return c

def wide(sc, c, r, ramp, tone=.5):
    d = np.gradient(c,axis=0); d /= np.maximum(np.linalg.norm(d,axis=1),1e-6)[:,None]
    n = np.stack([-d[:,1],d[:,0],0*d[:,0]],1); n/=np.maximum(np.linalg.norm(n,axis=1),1e-6)[:,None]
    n = np.where(n[:,1:2]>0,-n,n)             # to the top, where the light is
    m = max(3,int(np.max(r)*4)); j = np.linspace(-1,1,m)
    p = c[:,None]+n[:,None]*(j[None,:,None]*np.asarray(r)[:,None,None]); p[...,2]+=np.sqrt(1-j*j)*np.asarray(r)[:,None]
    sc.add(p.reshape(-1,3), np.clip(np.broadcast_to(tone+.34*j,(len(c),m)),0,1).ravel(), ramp)

def ball(sc, at, r, ramp, tone=.6):
    n = max(5,int(r*4)); g = np.linspace(-r,r,n); x,y = np.meshgrid(g,g); k = x*x+y*y<=r*r+.05; x,y=x[k],y[k]
    z = np.sqrt(np.maximum(r*r-x*x-y*y,0)); sc.add(np.stack([x,y,z],1)+np.asarray(at,float), np.clip(tone-.25*(x+y)/max(r,1),0,1), ramp)

def stamens(sc, R, at, n, L, spread, ramps, seed=1, r0=1.5, z0=1, size=1.25, sway=0):
    g = np.random.default_rng(seed)
    for i in range(n):
        f = tau*(i+g.uniform(-.3,.3))/n; a = rad(g.uniform(*spread)); l = L*g.uniform(.72,1.05)
        k = np.linspace(0,1,int(l*2)+2)[:,None]
        way = np.array([cos(f)*sin(a),sin(f)*sin(a),cos(a)]); foot = np.array([cos(f)*r0,sin(f)*r0,z0])
        c = foot+way*l*k+np.array([0,0,1])*(k*k)*l*.12
        c = c @ R.T + np.asarray(at,float); wide(sc,c,np.full(len(c),.5),ramps[0],.62)
        ball(sc,c[-1]+np.array([0,0,.6]),size,ramps[1],.62)

def calyx(sc, R, at, r, L, ramp, star=5, phi0=18, tone=.45, shape='funnel', lift=10, bend=0, long=3.1, slim=.21):
    """The cup under a flower and its pointed sepals, which lie against the backs of the petals: lift is theirs.
    shape: 'slim' a narrow tube, 'funnel', 'bell', or 'urn': round, with a narrower mouth."""
    k = np.linspace(0,1,int(L*2.5)+3)[:,None]; c = np.array([0,0,-1])*(1-k)*L; c = c @ R.T + np.asarray(at,float)
    j = k[:,0]                                # 0 at the stalk, 1 at the petals
    prof = {'slim':.55+.30*np.sin(pi*np.minimum(j*.9+.05,1)), 'funnel':.34+.62*j**1.3, 'bell':.40+.55*np.sin(pi/2*np.minimum(j*1.5,1)),
            'urn':.42+1.0*np.sin(pi*np.minimum(j*.72+.10,1))**1.2-.22*j}[shape]
    wide(sc,c,r*prof,ramp,tone)
    for i in range(star): petal(sc,R,at,phi0+72*i,r*long,wide=slim,lift=lift,bend=bend,cup=.4,notch=0,r0=r*.55,z0=-1.6,ramp=ramp,vein=0,tone=lambda s,u:.55-.2*s,q=.8)

def through(pts, n):
    """a smooth line through these points"""
    p = np.array(pts,float); p = np.vstack([2*p[0]-p[1],p,2*p[-1]-p[-2]]); o = []
    for a,b,c,d in zip(p,p[1:],p[2:],p[3:]):
        k = np.linspace(0,1,60,endpoint=False)[:,None]; o.append(.5*(2*b+(c-a)*k+(2*a-5*b+4*c-d)*k*k+(3*b-a-3*c+d)*k**3))
    o = np.vstack(o+[p[-2:-1]]); s = np.r_[0,np.cumsum(np.linalg.norm(np.diff(o,axis=0),axis=1))]; g = np.linspace(0,s[-1],n)
    return np.column_stack([np.interp(g,s,o[:,q]) for q in range(3)])

def branch(sc, pts, r0, r1, ramp, knots=(.16,.37,.58,.79)):
    """a branch through these points, r0 thick to r1, a little uneven, with a ring where each old bud was"""
    c = through(pts,900); k = np.linspace(0,1,900)
    r = (r0+(r1-r0)*k**.8)*(1+.07*np.sin(k*41)*np.sin(k*17))+sum(.15*r0*np.exp(-((k-j)/.010)**2)*(1-.6*j) for j in knots)
    wide(sc,c,r,ramp,.46); return c

def leafbud(sc, at, way, L, ramp, fat=.26):
    """the slim pointed bud, of leaves, at a twig's end"""
    w = np.array([cos(rad(way)),sin(rad(way)),0]); k = np.linspace(0,1,int(L*4))
    wide(sc,np.asarray(at,float)+w*L*k[:,None],L*fat*np.sin(pi*np.minimum(k*.86+.14,1))**.8+.25,ramp,.5)

def sprig(sc, foot, phi, L, ramp, stem, seed=0, wd=.17, droop=30, sway=0.):
    """A young leaf: its stalk runs on as the midrib. Half folded, toothed, drawn out to a point, bent by its weight."""
    n = int(L*3)+20; k = np.linspace(0,1,n); f0 = np.radians(phi+sway); g = (np.radians(90)-f0+pi)%tau-pi
    f = f0+np.sign(g)*np.minimum(np.abs(g),np.radians(droop))*k**1.3
    c = np.zeros((n,3)); c[1:,0] = np.cumsum(np.cos(f[1:]))*L/n; c[1:,1] = np.cumsum(np.sin(f[1:]))*L/n; c += np.asarray(foot,float); c[:,2] += 4*k
    nr = np.stack([-np.sin(f),np.cos(f),0*f],1); nr *= np.where(nr[:,1:2]>0,1,-1)           # to its lower side
    q = np.clip((k-.17)/.83,0,1); h = wd*L*1.12*np.sin(pi*q**.70)**1.15*(1+.11*(((q*15+seed*.3)%1)-.5)*(q<.93))
    j = np.linspace(-1,1,int(wd*L*5)+6); w = np.where(j>0,.74,1.)*j
    p = c[:,None]+nr[:,None]*(w[None,:,None]*h[:,None,None]); p[...,2] -= .4+np.abs(w)*.8
    tn = np.where(j>0,.34,.62)[None]+.16*(1-np.abs(j))[None]-.20*(((q[:,None]*8-np.abs(j)[None]*1.3)%1)<.17)
    ok = (q>0)&(h>.12); sc.add(p[ok].reshape(-1,3),np.clip(tn[ok],0,1).ravel(),ramp)
    wide(sc,c+np.array([0,0,.8]),np.where(k<.18,L*.014+.2,L*.009*(1-k)+.02)*(k<.97),stem,.55)

def arch(sc, foot, at, R, neck, ramp, r=1.05, out=.4, sink=.35, bow=.4, grow=0.):
    """A flower's stalk, from the spur over and down to the foot of its calyx, neck behind the flower at `at`, which it
    meets in line. out, sink: how far across and down it first heads; bow: how early it turns to the flower;
    grow: how much thicker it ends, for a flower that comes near."""
    back = R @ np.array([0,0,-1.]); s = np.asarray(foot,float); e = np.asarray(at,float)+back*neck; d = e-s; L = np.linalg.norm(d)
    k = np.linspace(0,1,int(L*3)+8)[:,None]; a = s+np.array([d[0]*out,d[1]*sink,0]); b = e+(back*.6+np.array([-d[0]/L*.25,-.45,0]))*L*bow
    c = (1-k)**3*s+3*k*(1-k)**2*a+3*k*k*(1-k)*b+k**3*e; wide(sc,c,r*(1+grow*k[:,0]+.35*k[:,0]**6),ramp,.5); return c
