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

def calyx(sc, R, at, r, L, ramp, star=5, back=True, phi0=36, lobes=True, tone=.45):
    """the cup under a flower, and its pointed sepals"""
    k = np.linspace(0,1,int(L*2.5))[:,None]; c = np.array([0,0,-1])*(1-k)*L; c = c @ R.T + np.asarray(at,float)
    prof = r*(.55+.45*np.sin(pi*(k[:,0]*.75+.12)))
    wide(sc,c,prof,ramp,tone)
    if lobes:
        for i in range(star): petal(sc,R,at,phi0+72*i,r*3.1,wide=.24,lift=2,bend=-25,cup=.4,notch=0,r0=r*.6,z0=-1.5,ramp=ramp,vein=0,tone=lambda s,u:.55-.2*s,q=.8)

def leaf(sc, R, at, phi, L, ramp, wide_=.2, lift=10, bend=-25, seed=0):
    def tone(s,u): return .5+.18*(u<0)-.26*(np.abs(u)<.07)-.13*((((s*7-np.abs(u)*1.1)%1)<.14))
    petal(sc,R,at,phi,L,wide=wide_,lift=lift,bend=bend,cup=.7,notch=0,ruffle=.03,ramp=ramp,vein=0,tone=tone,seed=seed,q=.95,rise=.85)
