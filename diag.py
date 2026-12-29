import asyncio,time,collections,sys
import pandas as pd
from urllib.parse import urlparse
def q(n,p):
    d=pd.read_excel(p); t=d.descripcion_breve.fillna('')
    print(f'\n### {n}: {len(d)} filas, links unicos {d.link_oferta.str.split("#").str[0].nunique()}')
    for k,g in d.groupby('plataforma_origen'):
        x=g.descripcion_breve.fillna('')
        print(f"{k:13s} n={len(g)} largo_mediano={x.str.len().median():.0f} cortas(<200)={(x.str.len()<200).sum()} sin_req={(g.requisitos=='No especificados').mean():.0%} sin_benef={(g.beneficios=='No especificados').mean():.0%} empresas={g.empresa.nunique()} conf={(g.empresa=='Confidencial').sum()}")
        print('   empresas:',list(g.empresa.unique()[:9]))
    s=d[(d.plataforma_origen=='LinkedIn')].descripcion_breve.fillna(''); s=s[s.str.len()<260]
    print('LinkedIn cortas:',[z[:170].replace('\n',' / ') for z in s[:4]])
    return d
a=q('VIEJO','viejo/ofertas_latest.xlsx'); b=q('NUEVO','nuevo/ofertas_latest.xlsx')
for d in (a,b): d['k']=d.link_oferta.str.split('#').str[0]
m=a.drop_duplicates('k').merge(b.drop_duplicates('k'),on='k',suffixes=('_v','_n')); print('\nMISMAS OFERTAS EN AMBOS',len(m))
for p,g in m.groupby('plataforma_origen_v'):
    print(p,len(g),{c:f"{(g[c+'_v'].fillna('')==g[c+'_n'].fillna('')).mean():.0%}" for c in ('titulo_puesto','empresa','modalidad','horario','requisitos','beneficios','descripcion_breve')})
    for _,r in g[g.empresa_v!=g.empresa_n].head(4).iterrows(): print('    empresa',repr(r.empresa_v),'->',repr(r.empresa_n))
    for _,r in g[g.requisitos_v!=g.requisitos_n].head(2).iterrows(): print('    req',repr(str(r.requisitos_v)[:140]),'->',repr(str(r.requisitos_n)[:140]))
from scrapers.bumeran_scraper import *
async def go():
    s=BumeranScraper(); await s.iniciar_navegador()
    c=await s._descubrir(12,'marketing','lima',None,set())
    for i,x in enumerate(c[:4]):
        p=await s._pestanas.get(); H=collections.Counter(); B=collections.Counter(); pend={}
        def fin(r):
            h=urlparse(r.url).netloc; H[h]+=1
            try: B[h]+=max(0,r.timing['responseEnd'])
            except Exception: pass
        p.on('requestfinished',fin); p.on('request',lambda r:pend.setdefault(r.url,time.time()))
        t=time.time(); await s.navegar_a(p,x['link']); t1=time.time()-t; await p.wait_for_function(OFERTA_LISTA,timeout=12000); t2=time.time()-t
        print(f'bumeran {i}: dcl {t1:.2f}s listo {t2:.2f}s peticiones {sum(H.values())}',H.most_common(12)); s._pestanas.put_nowait(p)
    for n in (4,):
        t=time.time(); await asyncio.gather(*(s._extraer(x) for x in c[4:12])); print(f'8 ofertas con {n} pestañas: {time.time()-t:.1f}s')
    await s.cerrar_navegador()
import os; print('cpus',os.cpu_count()); asyncio.run(go())
