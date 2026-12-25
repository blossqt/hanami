"""The close-ups: one kind of cherry for each app, as the user chose them (2026-12-22). Each takes t (0 to 1, round its loop) and returns an RGBA picture in art pixels."""
from petalwork import *
T = {'phone':12.,'hanami':12.,'keytap':12.,'grabbit':12.,'keyglow':10.,'panel':10.}      # s a loop
SIZE = {'phone':(250,246),'hanami':(740,580),'keytap':(640,640),'grabbit':(250,290),'keyglow':(206,336),'panel':(96,220)}      # even
# These two lie in the middle of their windows, twice as big: what comes to the middle, where that is in the
# drawing, how many times as big. The branch or the stalk goes on as far as a window's edge can be from there.
NEAR = {'hanami':((118,140),(215,396),2.),'keytap':((112,104),(268,215),2.1)}
MIDDLE = {**{k:v[1] for k,v in NEAR.items()}, 'panel':(48,104)}
def wave(t, k=1, ph=0.): return sin(tau*(k*t+ph))
def ease(x): x=np.clip(x,0,1); return x*x*(3-2*x)
def both(s): return (hexs(s),)*2
WOOD=both('2c1d27 4a3340 6b4b55 8d6a6e b08f8c'); THREAD=both('c07a98 dea0ba f3cad9'); GOLD=both('a8662a dc9a3c f7cf6a')

def pale(s,u): return .40+.50*np.minimum((s+.10*np.abs(u)-.05)*1.6,1)       # darker in a tongue down each petal's middle
def single(sc, R, at, L, ramp, lift=14, wide=.43, notch=.12, bend=8, n=24, tone=pale, seed=0, spread=(12,52), st=.42, cup=.38, q=.58, roll=0,
           cal=4, shape='slim', tube_=(.075,.30), sepal=3.4):
    """five petals, the stamens, and behind them the calyx: its sepals show between the petals"""
    calyx(sc,R,at,L*tube_[0],L*tube_[1],cal,phi0=roll+18,shape=shape,lift=lift+7,bend=bend,long=sepal*(.8 if lift>20 else 1))
    for i in range(5):
        petal(sc,R,at,-90+roll+72*i,L,wide=wide,lift=lift+3*((i*2)%5)/2,bend=bend,cup=cup,notch=notch,seed=i+seed,tone=tone,ramp=ramp,z0=((i*2)%5)*.7,q=q)
    stamens(sc,R,at,n,L*st,spread,(1,2),seed=seed+3,size=max(.7,L/62))
def hang(at, R, L): return np.asarray(at,float)+R @ np.array([0,0,-L])

def hanami(t):                      # Somei Yoshino: nearly white, three flowers on hairy red stalks that leave one point of a spur
    sc=Near(*SIZE['hanami'],*NEAR['hanami']); spur=np.array([192,78,-30])
    branch(sc,((384,-62,-40),(322,-6,-39),(262,46,-37),(206,69,-35),(168,68,-36),(130,56,-37)),10,1.5,3,knots=(.2,.45,.63))
    leafbud(sc,(131,56.5,-36),200,8,3,.20); tube(sc,(196,72,-39),spur,4.2,3.0,3,.42); ball(sc,spur,3.0,3,.46)
    for (x,y,z),L,(nod,turn),sd,ph,o in (((80,138,0),58,(-10,-16),1,0,(.45,.22)),((160,164,18),51,(-20,12),2,.17,(.35,.4)),((236,134,-12),47,(-20,69),3,.36,(.35,.25))):
        w=wave(t,1,ph); R=rot(nod+3*wave(t,1,ph+.2),turn+5*w,4*w+(sd*11 if sd<3 else 8)); at=np.array([x+4*w,y+2*wave(t,2,ph),z])
        arch(sc,spur+(0,1,0),at,R,L*(.30 if sd<3 else .36),4,1.35,*o); single(sc,R,at,L,0,lift=11 if sd<3 else 22,seed=sd,roll=sd*9,tube_=(.075,.30) if sd<3 else (.085,.36))
    return sc
def panel(t):                       # Somei Yoshino again, a slim twig of it: Hanami's edge panel is 140 px wide
    sc=Scene(*SIZE['panel']); spur=np.array([60,60,-30])
    branch(sc,((106,2,-38),(84,26,-37),(62,50,-36),(40,50,-36),(20,43,-36)),4.2,1,3,knots=(.25,.62)); leafbud(sc,(20.5,43,-35),205,6,3,.2)
    tube(sc,(62,51,-36),spur,2.4,1.9,3)
    for (x,y,z),L,(nod,turn),sd,ph,o in (((43,108,0),35,(-10,-16),1,0,(.6,.1)),((58,149,-12),28,(-18,14),2,.17,(1.4,.4))):
        w=wave(t,1,ph); R=rot(nod+3*wave(t,1,ph+.2),turn+6*w,4*w+sd*11); at=np.array([x+2.5*w,y+1.2*wave(t,2,ph),z])
        arch(sc,spur,at,R,L*.3,4,1.05,*o); single(sc,R,at,L,0,lift=12,n=18,seed=sd,roll=sd*9)
    return sc
def keytap(t):                      # Kikuzakura: a hundred narrow petals, on a short stalk from a branch that rises to the left
    sc=Near(*SIZE['keytap'],*NEAR['keytap']); a=wave(t); b=wave(t,2); at=np.array([112+a*2,112+1.5*b,0]); R=rot(8+3*wave(t,1,.2),10+4*a,3*a)
    N=112; gold=137.508; foot=np.array([104,205,-62]); way=lambda d,o=0:(foot[0]+d*.857+o*.515,foot[1]+5+d*.515-o*.857,-70)
    branch(sc,(way(300,-6),way(190,5),way(90,-5),way(0,0),way(-70,5),way(-124,-2)),6.4,1.4,5,knots=(.30,.52,.715,.86)); leafbud(sc,way(-123,-2),206,8,5,.2)
    tube(sc,way(3,0),foot,3.6,2.7,5); tube(sc,foot,hang(at,R,16)+(0,0,-46),2.9,3.9,4,mid=foot+(-2,-40,0))
    for ph,L,s_,dr,p in ((-157,112,1,6,.1),(-27,106,2,8,.5),(-198,70,3,12,.8)): sprig(sc,foot+(0,0,-3-s_),ph,L,3,4,s_,.165,dr,2*wave(t,1,p))
    g=np.random.default_rng(8); J=g.uniform(-1,1,(N,5))
    for i in range(N):
        k=i/(N-1); j=J[i]
        petal(sc,R,at,i*gold+13*j[3],(76-46*k**.8)*(1+.055*j[0]),twist=16*j[4],wide=.225+.05*k,lift=-14+90*k**.85+12*j[1],bend=-10+34*k+18*j[2],cup=.6,notch=.08,nw=.09,ruffle=.012,
              r0=9*(1-k)+1,z0=k*20,seed=i,vein=.0,ramp=0,tone=lambda s,u,k=k:.18+.16*(1-k)+.52*s**1.1+.05*((i%3)-1),blush=lambda s,u:np.clip(.30-.35*s,0,1),dens=.62)
    return sc
def grabbit(t, phone=False):        # weeping cherry: threes of small flowers, each three from one point of a thin hanging twig
    sc=Scene(*SIZE['phone' if phone else 'grabbit'])
    # each twig: foot, length, depth, phase, where its flowers leave it; they: across and down from there, depth, size, nod, turn
    for x0,ln,z,ph,f,flowers in (
            (178,232,0,0,.52,((-56,50,12,37,-28,-26),(47,56,4,34,-20,67),(-20,104,18,41,-36,-8))),
            (76,150,-30,.3,.50,((-35,30,3,24,-20,-58),(33,42,8,25,-28,28),(-14,70,14,27,-36,-10))))[:1 if phone else 2]:
        if phone: x0,ln,flowers=146,250,[(x*1.3,y*1.12,dz,L*1.27,nod,turn) for x,y,dz,L,nod,turn in flowers]
        k=np.linspace(0,1,int(ln*2.2)); s=ln/232
        c=np.stack([x0-ln*.10*np.sin(pi*k*.5)+ln*.06*k**1.5*np.sin(tau*(t+ph-.20*k))+ln*.018*k*np.sin(tau*(2*t+ph-.35*k)),(-62 if phone else -8)+ln*k,np.full_like(k,z)],1)
        c[:,0]+=(70 if s>.8 else 12)*np.maximum(k-f,0)**1.5     # past them it runs on, a little aside, clear of the stalks
        i=int(f*(len(c)-1)); e=int((f+(.36 if s>.8 else .40))*(len(c)-1)); wide(sc,c[:e],2.5*s**.4-1.7*k[:e]+1.0*np.exp(-((k[:e]-f)/.012)**2),3,.55); leafbud(sc,c[e-1],78,8*s**.5,3,.2)
        for j,(x,y,dz,L,nod,turn) in enumerate(flowers):
            w=wave(t,1,ph-.2*f+.08+.05*j); at=c[i]+np.array([x+3*w,y+1.2*wave(t,2,ph+.1*j),dz])
            R=rot(nod+4*w,turn+6*w,x*.12+3*w); arch(sc,c[i]+(0,0,1),at,R,L*.30,4,1.05 if s>.8 else .85,*((.42,.16) if abs(x)>20 else (.9,.4)))
            single(sc,R,at,L,0,lift=17 if abs(turn)<50 else 24,wide=.37,notch=.13,n=18,seed=j+(s<.8)*4,st=.46,q=.62,roll=j*31+12,shape='urn',tube_=(.115,.30),sepal=2.2)
    return sc
def phone(t): return grabbit(t,True)        # Grabbit on a phone: one three of them, and nearer
def keyglow(t):                     # Kawazu: vivid pink saucers that face sideways, on long stalks from one shared stalk; one of them near
    sc=Scene(*SIZE['keyglow']); fork=np.array([83,62,-40])
    branch(sc,((-10,24,-48),(24,36,-48),(56,40,-48),(84,34,-48),(132,18,-48)),5.4,1.3,3,knots=(.28,.66)); leafbud(sc,(131.5,18,-47),-24,8,3,.2)
    ball(sc,(82,38,-44),3.6,3,.5); tube(sc,(82,38,-44),fork,2.0,1.7,4)
    deep=lambda s,u:.36+.45*np.minimum((s+.10*np.abs(u)-.02)*1.5,1)
    for (x,y,z),L,(nod,turn),sd,ph,o in (((66,222,6),76,(-12,18),1,0,(.15,.4)),((120,128,-10),43,(-14,62),2,.18,(.4,.25)),((40,100,-22),38,(-12,-69),3,.33,(.4,.16))):
        w=wave(t,1,ph); R=rot(nod+3*wave(t,1,ph+.2),turn+5*w,8*(sd==1)+3*w); at=np.array([x+3*w,y+2*wave(t,2,ph),z])
        arch(sc,fork,at,R,L*(.30 if sd==1 else .36),4,1.25 if sd==1 else 1.2,*o,grow=.8 if sd==1 else 0)
        single(sc,R,at,L,0,lift=14 if sd==1 else 24,bend=8,wide=.42,notch=.08,seed=sd,tone=deep,st=.46,n=34 if sd==1 else 22,cup=.5,roll=20*(sd-1),shape='bell',tube_=(.085,.30) if sd==1 else (.10,.36),sepal=2.8)
    return sc
# ramps: 0 petals (fresh, aged) 1 threads 2 anthers 3 wood 4 calyx and stalks 5 extra
RED=both('4a1f30 6e3044 964a58 b87070'); OLIVE=both('4c4a2c 6c6a3a 8f8a4e b0a868')
INK={'hanami':[both('9a5a7c c886a4 e2aac0 f0c8d6 f8e0e8 fff3f5'),THREAD,GOLD,WOOD,RED,both('a4486e cc7094 e79ab4 f5c0d0')],
 'keytap':[(hexs('8e4470 b8648f d58bb0 e8b0ca f4cfde fce9ef'),hexs('6e1c48 962c62 bd4680 da6a9e ec94bc f7bfd6')),THREAD,GOLD,both('35502f 4d6d3c 6d8f4c 93b062'),OLIVE,WOOD],
 'grabbit':[both('a04a78 c86c98 e08fb2 efb2ca f8d2df fdeaf0'),THREAD,GOLD,WOOD,RED,both('86234e b03a68 d05e86 e88aa8')],
 'dropshift':[(hexs('8a8c54 b0b070 cfcd90 e4e2b0 f1efcd fbfae6'),hexs('93385f bb5a80 d9829f eba6b8 f5c8d0 fce6e6')),both('a8a46a cfca92 ece8c0'),GOLD,WOOD,OLIVE,both('5a2c22 80432c a8623c c98a5a')],
 'keyglow':[both('7a1450 ac2468 d8408a ef69a8 fb97c4 ffc6de'),both('d0407e ee74a4 ffb4cf'),GOLD,WOOD,RED]}
INK['panel']=INK['hanami']; INK['phone']=INK['grabbit']
BAYER=np.array([[0,8,2,10],[12,4,14,6],[3,11,1,9],[15,7,13,5]])/16
def halo(w,h,x,y,r,power,ink,steps=7,top=.62):
    """light round a flower, in dithered steps"""
    X,Y=np.meshgrid(np.arange(w),np.arange(h)); d=np.hypot(X-x,(Y-y))/r
    v=np.clip(1-d,0,1)**1.5*power*steps; q=np.floor(v+BAYER[Y%4,X%4]*.999)
    o=np.zeros((h,w,4),np.uint8); o[...,:3]=ink; o[...,3]=np.round(np.clip(q/steps,0,1)*top*255); return o
def over(a,b):
    """b over a"""
    o=a.copy(); m=b[...,3]>0; o[m]=b[m]; return o
DUSK={k:np.array(v) for k,v in {'phone':(1,1,1),'hanami':(.70,.53,.61),'keytap':(.58,.47,.53),'grabbit':(.68,.55,.61),'dropshift':(.80,.78,.68),'keyglow':(.80,.70,.74),'panel':(.70,.53,.61)}.items()}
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
