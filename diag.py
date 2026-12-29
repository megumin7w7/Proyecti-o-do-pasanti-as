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
