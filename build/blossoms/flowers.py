"""The close-ups: one kind of cherry for each app, as the user chose them (2026-12-22). Each takes t (0 to 1, round its loop) and returns an RGBA picture in art pixels."""
from petalwork import *
T = {'hanami':12.,'keytap':12.,'grabbit':12.,'dropshift':18.,'keyglow':10.,'panel':10.}      # s a loop
SIZE = {'hanami':(740,580),'keytap':(530,640),'grabbit':(250,290),'dropshift':(250,215),'keyglow':(206,336),'panel':(96,220)}      # even
# These two lie in the middle of their windows, twice as big: what comes to the middle, where that is in the
# drawing, how many times as big. The branch or the stalk goes on as far as a window's edge can be from there.
NEAR = {'hanami':((118,140),(215,396),2.),'keytap':((112,104),(230,215),2.1)}
MIDDLE = {**{k:v[1] for k,v in NEAR.items()}, 'panel':(48,104)}
def wave(t, k=1, ph=0.): return sin(tau*(k*t+ph))
def ease(x): x=np.clip(x,0,1); return x*x*(3-2*x)
def both(s): return (hexs(s),)*2
WOOD=both('2c1d27 4a3340 6b4b55 8d6a6e b08f8c'); THREAD=both('c07a98 dea0ba f3cad9'); GOLD=both('a8662a dc9a3c f7cf6a')

def pale(s,u): return .40+.50*np.minimum(s*1.6,1)
def single(sc, R, at, L, ramp, lift=14, wide=.43, notch=.12, bend=8, n=24, tone=pale, seed=0, spread=(12,52), st=.42, cal=None, cup=.38, q=.58, roll=0):
    if cal is not None: calyx(sc,R,at,L*.085,L*.30,cal)
    for i in range(5):
        petal(sc,R,at,-90+roll+72*i,L,wide=wide,lift=lift+3*((i*2)%5)/2,bend=bend,cup=cup,notch=notch,seed=i+seed,tone=tone,ramp=ramp,z0=((i*2)%5)*.7,q=q)
    if n: stamens(sc,R,at,n,L*st,spread,(1,2),seed=seed+3,size=max(.7,L/62))
def bud(sc, R, at, L, ramp, cal, tone=lambda s,u:.30+.35*s, seed=0, fat=.42):
    calyx(sc,R,at,L*.17,L*.55,cal)
    for i in range(5): petal(sc,R,at,72*i+20,L,wide=fat,lift=62,bend=62,cup=.9,notch=0,tone=tone,ramp=ramp,vein=0,seed=i,r0=1)
def hang(at, R, L): return np.asarray(at,float)+R @ np.array([0,0,-L])

def hanami(t):                      # Somei Yoshino: five nearly white petals, on long stalks from one spur
    sc=Near(*SIZE['hanami'],*NEAR['hanami']); a=wave(t); b=wave(t,2,.2); spur=np.array([196+a*1.2,74+b*.6,-30])
    tube(sc,(384,-62,-40),(262,52,-34),11,7,3,mid=(306,22,-38)); tube(sc,(262,52,-34),spur+(-4,2,0),7,4.5,3,mid=(228,80,-34)); tube(sc,spur+(4,-1,0),(132+a*2,62+b,-36),3.8,1.4,3,mid=(170,74,-34))
    ball(sc,spur+(-2,3,2),5.5,3,.5); ball(sc,(132+a*2,62+b,-35),2.4,5,.4)
    for (x,y,z),L,(nod,turn),sd,ph in (((80,138,0),58,(-10,-16),1,0),((160,160,18),50,(16,12),2,.17)):
        w=wave(t,1,ph); R=rot(nod+3*wave(t,1,ph+.2),turn+5*w,4*w+sd*11); at=np.array([x+4*w,y+2*wave(t,2,ph),z])
        e=hang(at,R,L*.30); tube(sc,spur,e,1.7,1.7,4,mid=((spur[0]+e[0])/2+8,(spur[1]+e[1])/2-10,min(spur[2],e[2])-6))
        single(sc,R,at,L,0,lift=11,seed=sd,cal=4,roll=sd*9)
    for x,y,L,ph in ((218,146,22,.4),(236,122,17,.55)):
        w=wave(t,1,ph); R=rot(-104+5*w,(x-214)*.8+6*w,0); at=np.array([x+3*w,y,-8]); tube(sc,spur,hang(at,R,L*.5),1.5,1.4,4,mid=(spur[0]+(x-spur[0])*.8,spur[1]+8,-20)); bud(sc,R,at,L,5,4)
    return sc
def panel(t):                       # Somei Yoshino again, a slim twig of it: Hanami's edge panel is 140 px wide
    sc=Scene(*SIZE['panel']); a=wave(t); spur=np.array([60+a,62+.5*wave(t,2,.2),-30])
    tube(sc,(106,6,-38),spur,4.2,2.6,3,mid=(74,30,-36)); tube(sc,spur,(20+a*1.5,44+a,-36),2.2,1,3,mid=(40,56,-34)); ball(sc,spur,3.2,3,.5)
    for (x,y,z),L,(nod,turn),sd,ph in (((44,106,0),36,(-10,-16),1,0),((62,160,-12),27,(14,16),2,.17)):
        w=wave(t,1,ph); R=rot(nod+3*wave(t,1,ph+.2),turn+6*w,4*w+sd*11); at=np.array([x+2.5*w,y+1.2*wave(t,2,ph),z]); e=hang(at,R,L*.3)
        tube(sc,spur,e,1.2,1.2,4,mid=((spur[0]+e[0])/2+8,(spur[1]+e[1])/2-6,min(spur[2],e[2])-6)); single(sc,R,at,L,0,lift=12,n=18,seed=sd,cal=4,roll=sd*9)
    for x,y,L,ph in ((82,104,12,.4),(22,62,10,.55)):
        w=wave(t,1,ph); R=rot(-104+5*w,(x-50)*.5+6*w,0); at=np.array([x+2*w,y,-8]); foot=spur if x>50 else np.array([24+a*1.5,45+a,-35])
        tube(sc,foot,hang(at,R,L*.5),1.1,1,4,mid=(x,(foot[1]+y)/2-4,-20)); bud(sc,R,at,L,5,4)
    return sc
def keytap(t):                      # Kikuzakura: a hundred narrow petals
    sc=Near(*SIZE['keytap'],*NEAR['keytap']); a=wave(t); at=np.array([112+a*2,112+1.5*wave(t,2),0]); R=rot(-16+3*wave(t,1,.2),12+4*a,3*a)
    N=112; gold=137.508
    tube(sc,(172,308,-60),(130,220,-60),3.8,3.4,4,mid=(158,246,-60)); tube(sc,(130,220,-60),hang(at,R,18),3.4,2.4,4,mid=(96,190,-56))
    for ph,L,s_,x,y in ((-62,96,1,176,138),(82,74,2,150,144),(166,128,3,150,146)): leaf(sc,rot(-10,2*wave(t,1,ph/360)),(x,y,-56),ph+2*wave(t,1,.1),L,3,seed=s_)
    g=np.random.default_rng(8); J=g.uniform(-1,1,(N,5))
    for i in range(N):
        k=i/(N-1); j=J[i]
        petal(sc,R,at,i*gold+13*j[3],(76-46*k**.8)*(1+.11*j[0]),twist=26*j[4],wide=.21+.05*k,lift=-14+90*k**.85+13*j[1],bend=-10+34*k+26*j[2],cup=.6,notch=.12,nw=.06,ruffle=.06,
              r0=9*(1-k)+1,z0=k*20,seed=i,vein=.0,ramp=0,tone=lambda s,u,k=k:.18+.16*(1-k)+.52*s**1.1+.05*((i%3)-1),blush=lambda s,u:np.clip(.30-.35*s,0,1),dens=.62)
    return sc
def grabbit(t):                     # weeping cherry: a few flowers on two thin branches that hang and sway
    sc=Scene(*SIZE['grabbit'])
    # each branch: foot, length, depth, phase; its flowers: how far down, side, size, nod, turn; its buds
    for x0,ln,z,ph,flowers,buds in (
            (186,266,0,0,((.27,1,34,-26,24),(.50,-1,46,-22,-20),(.72,1,40,-30,26)),((.85,-1,17),(1,0,16))),
            (74,196,-26,.3,((.36,-1,27,-24,-22),(.54,1,25,-30,22),(.74,-1,31,-26,-24)),((.88,1,13),(1,0,12)))):
        k=np.linspace(0,1,int(ln*2.2))
        c=np.stack([x0-ln*.10*np.sin(pi*k*.5)+ln*.06*k**1.5*np.sin(tau*(t+ph-.20*k))+ln*.018*k*np.sin(tau*(2*t+ph-.35*k)),-8+ln*k,np.full_like(k,z)],1)
        wide(sc,c,2.5-1.5*k,3,.55); sl=np.gradient(c[:,0],c[:,1])
        for j,(f,side,L,nod,turn) in enumerate(flowers):
            i=int(f*(len(c)-1)); p=c[i]; w=wave(t,1,ph-.2*f+.08); at=p+np.array([side*L*.62+2.5*w,L*.55,10])
            R=rot(nod+4*w,turn+7*w,np.degrees(np.arctan(sl[i]))+side*8)
            tube(sc,p,hang(at,R,L*.3),1.3,1.3,4,sag=-6); single(sc,R,at,L,0,lift=18,wide=.36,notch=.13,n=16,seed=j,cal=4,st=.46,q=.62,roll=j*31+12)
        for f,side,L in buds:
            i=int(f*(len(c)-1)); p=c[i]; w=wave(t,1,ph-.2*f); at=p+np.array([side*L*.8+2*w,L*(1.15 if side else .55),4]); R=rot(-100+4*w,side*14+8*w,0)
            tube(sc,p,hang(at,R,L*.5),1.1,1.1,4,sag=-3 if side else 0); bud(sc,R,at,L,5,4)
    return sc
def dropshift(t):                   # Ukon: a dozen and more cream-green petals whose heart turns pink with age
    sc=Scene(*SIZE['dropshift']); a=wave(t); age=float(ease((t-.10)/.45)-ease((t-.74)/.24))
    spur=np.array([206,196,-40]); tube(sc,(262,190,-44),spur,6,4.5,3,mid=(236,206,-44)); ball(sc,spur,5,3,.5)
    for ph,L,x,y,s_ in ((-172,78,204,197,1),(-78,92,207,194,2),(-140,60,205,194,4)): leaf(sc,rot(12,5*wave(t,1,ph/360)),(x,y,-42 if s_<4 else -46),ph+3*wave(t,1,.2+ph/400),L,5,seed=s_,wide_=.19)
    def bloom(at,R,L,age,sd):
        calyx(sc,R,at,L*.09,L*.3,4)
        for r,(n,ln,lift,bend,z) in enumerate(((5,1,3,6,0),(5,.90,18,6,3),(4,.70,36,8,6),(2,.50,54,14,8))):
            for i in range(n):
                f=360*i/n+r*37+sd*20; bl=lambda s,u,r=r:np.clip(age*(1.25+.12*r-1.55*s**.8),0,1)
                petal(sc,R,at,f,L*ln,wide=.41,lift=lift+3*(i%2),bend=bend,cup=.42,notch=.07,nw=.07,ruffle=.02,z0=z+(i%2)*1.2,ramp=0,seed=i+r*5+sd,tone=lambda s,u,r=r:.44+.44*np.minimum(s*1.3,1)-.02*r,blush=bl)
        stamens(sc,R,at,15,L*.30,(5,40),(1,2),seed=sd,z0=8,size=1.2)
    for (x,y,z),L,(nod,turn),sd,ph,late in (((96,92,6),72,(-14,-14),1,0,0),((186,86,-14),50,(-24,26),2,.2,.12)):
        w=wave(t,1,ph); R=rot(nod+3*wave(t,1,ph+.2),turn+4*w,3*w); at=np.array([x+2.5*w,y+1.5*wave(t,2,ph),z])
        tube(sc,spur,hang(at,R,L*.3),2,1.8,4,mid=(x*.4+spur[0]*.6,y+80,-30)); bloom(at,R,L,float(ease((t-.10-late)/.42)-ease((t-.76)/.22)),sd)
    return sc
def keyglow(t):                     # Kawazu: vivid pink bells, before the leaves; one of them very near
    sc=Scene(*SIZE['keyglow']); a=wave(t); spur=np.array([98+a,40,-44])
    tube(sc,(-10,26,-48),spur,6,4,3,mid=(48,58,-48)); tube(sc,spur+(-3,1,0),(142+a,24+a,-48),3.4,1.6,3,mid=(122,44,-48)); ball(sc,spur+(0,3,2),4.8,3,.5); ball(sc,(44,44,-42),4.5,3,.5)
    deep=lambda s,u:.28+.52*np.minimum(s*1.35,1)
    w=a; R=rot(-14+3*wave(t,1,.2),18+5*w,8+3*w); at=np.array([62+3*w,218+2*wave(t,2),6]); e=hang(at,R,30)
    tube(sc,(44,45,-44),e,2.2,2.2,4,mid=(40,100,-44)); single(sc,R,at,84,0,lift=20,bend=8,wide=.42,notch=.08,seed=1,cal=4,tone=deep,st=.50,n=34,cup=.55)
    for x,y,L,turn,ph in ((104,102,40,14,.18),(70,76,30,-20,.33)):
        w=wave(t,1,ph); R=rot(-74+5*w,turn+7*w,0); at=np.array([x+3*w,y,-8 if L>35 else -26]); tube(sc,spur,hang(at,R,L*.32),1.7,1.7,4,sag=2)
        single(sc,R,at,L,0,lift=52,bend=-8,wide=.42,notch=.09,seed=int(x),cal=4,tone=deep,st=.85,n=16,cup=.6,spread=(2,24),roll=20)
    w=wave(t,1,.45); R=rot(-100+5*w,12+6*w,0); at=np.array([140+3*w,68,-10]); tube(sc,(136+a,27+a,-46),hang(at,R,10),1.5,1.4,4); bud(sc,R,at,20,0,4)
    return sc
# ramps: 0 petals (fresh, aged) 1 threads 2 anthers 3 wood 4 calyx and stalks 5 extra
RED=both('4a1f30 6e3044 964a58 b87070'); OLIVE=both('4c4a2c 6c6a3a 8f8a4e b0a868')
INK={'hanami':[both('9a5a7c c886a4 e2aac0 f0c8d6 f8e0e8 fff3f5'),THREAD,GOLD,WOOD,RED,both('a4486e cc7094 e79ab4 f5c0d0')],
 'keytap':[(hexs('8e4470 b8648f d58bb0 e8b0ca f4cfde fce9ef'),hexs('6e1c48 962c62 bd4680 da6a9e ec94bc f7bfd6')),THREAD,GOLD,both('35502f 4d6d3c 6d8f4c 93b062'),OLIVE],
 'grabbit':[both('a04a78 c86c98 e08fb2 efb2ca f8d2df fdeaf0'),THREAD,GOLD,WOOD,RED,both('86234e b03a68 d05e86 e88aa8')],
 'dropshift':[(hexs('8a8c54 b0b070 cfcd90 e4e2b0 f1efcd fbfae6'),hexs('93385f bb5a80 d9829f eba6b8 f5c8d0 fce6e6')),both('a8a46a cfca92 ece8c0'),GOLD,WOOD,OLIVE,both('5a2c22 80432c a8623c c98a5a')],
 'keyglow':[both('7a1450 ac2468 d8408a ef69a8 fb97c4 ffc6de'),both('d0407e ee74a4 ffb4cf'),GOLD,WOOD,RED]}
INK['panel']=INK['hanami']
BAYER=np.array([[0,8,2,10],[12,4,14,6],[3,11,1,9],[15,7,13,5]])/16
def halo(w,h,x,y,r,power,ink,steps=7,top=.62):
    """light round a flower, in dithered steps"""
    X,Y=np.meshgrid(np.arange(w),np.arange(h)); d=np.hypot(X-x,(Y-y))/r
    v=np.clip(1-d,0,1)**1.5*power*steps; q=np.floor(v+BAYER[Y%4,X%4]*.999)
    o=np.zeros((h,w,4),np.uint8); o[...,:3]=ink; o[...,3]=np.round(np.clip(q/steps,0,1)*top*255); return o
def over(a,b):
    """b over a"""
    o=a.copy(); m=b[...,3]>0; o[m]=b[m]; return o
DUSK={k:np.array(v) for k,v in {'hanami':(.70,.53,.61),'keytap':(.58,.47,.53),'grabbit':(.68,.55,.61),'dropshift':(.80,.78,.68),'keyglow':(.80,.70,.74),'panel':(.70,.53,.61)}.items()}
def art(app, t, dark=True):
    im=globals()[app](t).draw(INK[app],edge=0 if dark else .36)
    if app=='keyglow':
        w,h=SIZE[app]; p=.62+.38*wave(t,1,-.1)
        im=over(halo(w,h,62+3*wave(t),216,138,p,(255,74,160) if dark else (255,120,182),top=.62 if dark else .5),im)
        lit=im[...,3]==255; im[lit,:3]=np.minimum(255,im[lit,:3]*(1+.10*round(p*4)/4)).astype(np.uint8)
    if dark:                                  # by dusk: dimmer and warmer than laid on thinly, which greys it
        k=im[...,3]==255; c=im[k,:3]*DUSK[app]
        if app in NEAR: g=c.mean(1,keepdims=True); c=np.clip((g+(c-g)*1.25)*.62,0,255)      # deeper still, right behind the words
        im[k,:3]=np.round(c).astype(np.uint8)
    return im
