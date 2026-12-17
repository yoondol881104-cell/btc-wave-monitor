import json, math, csv, io, urllib.request, urllib.parse, datetime as dt, pathlib, sys
from statistics import mean
BASE='https://data-api.binance.vision'
UTC=dt.timezone.utc

def get(url, params=None):
    if params: url+='?'+urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'BTC-wave-monitor/1.0'}),timeout=15) as r: return r.read().decode()
def api(base,path,params): return json.loads(get(base+path,params))
def bars(tf):
    rows=api(BASE,'/api/v3/klines',{'symbol':'BTCUSDT','interval':tf,'limit':500})
    now=dt.datetime.now(UTC).timestamp()*1000
    return [dict(t=int(x[0]),h=float(x[2]),l=float(x[3]),c=float(x[4]),v=float(x[7]),buy=float(x[10])) for x in rows if x[6]<now]
def pct(a,b): return 100*(b/a-1)
def rsi(b):
    ds=[b[i]['c']-b[i-1]['c'] for i in range(1,len(b))]; g=mean([max(x,0) for x in ds[:14]]); l=mean([max(-x,0) for x in ds[:14]])
    for x in ds[14:]: g=(g*13+max(x,0))/14; l=(l*13+max(-x,0))/14
    return 100-100/(1+g/l) if l else 100 if g else 50

def pivots(b,k):
    out=[]
    for i in range(k,len(b)-k):
        z=b[i]; w=b[i-k:i+k+1]; hi=z['h']==max(x['h'] for x in w); lo=z['l']==min(x['l'] for x in w)
        if hi==lo: continue
        typ=1 if hi else -1; p=z['h'] if hi else z['l']; q=(i,p,typ)
        if out and out[-1][2]==typ:
            if typ*p>typ*out[-1][1]: out[-1]=q
        else: out.append(q)
    return out

def near(x,targets): return max(math.exp(-abs(x-y)/max(.12,y*.23)) for y in targets)
def fmt(v): return f'{v:,.0f}' if v is not None else 'N/A'
def candidates(b,tf,price):
    result={}
    for k in (2,3,5,8):
        ps=pivots(b,k)
        for n in (2,4):
            if len(ps)<n+1: continue
            q=ps[-n-1:]; d=-q[0][2]; a=[d*x[1] for x in q]; start=q[0][1]; leg=a[1]-a[0]
            if leg<=0 or not a[0]<a[2]<a[1]: continue
            # Points are confirmed pivots; current segment remains provisional.
            tail=b[q[-1][0]+1:]; after=[d*(z['h'] if d==1 else z['l']) for z in tail]+[d*price]; against=[d*(z['l'] if d==1 else z['h']) for z in tail]+[d*price]
            if not after or min(against)<a[-1]: continue
            direction='상승' if d==1 else '하락'; sign='↑' if d==1 else '↓'; retr=(a[1]-a[2])/leg
            if n==2:
                target=[q[-1][1]+d*leg*x for x in (1,1.618)]; inv=start; name=f'{tf} {direction} 3파 후보'; score=55+20*near(retr,[.5,.618,.786]); note='1·2파 후보 확인, 3파 진행 가설'; prior='2파 저점/고점 '+fmt(q[-1][1])+' 이탈 시 재평가'
            else:
                leg3=a[3]-a[2]; leg4=a[3]-a[4]
                if a[3]<=a[1] or not a[1]<a[4]<a[3] or leg3<=0: continue
                if leg3<leg: # Wave 3 cannot be shortest; cap wave 5 projection.
                    ratios=[x for x in (.618,1) if leg*x<=leg3]
                    if not ratios: continue
                else: ratios=[.618,1]
                target=[q[-1][1]+d*leg*x for x in ratios]; inv=q[1][1]; name=f'{tf} {direction} 5파 후보'; score=60+10*near(retr,[.5,.618,.786])+10*near(leg3/leg,[1,1.618,2.618])+10*near(leg4/leg3,[.236,.382,.5]); note='1~4파 후보 확인, 5파 진행 가설'; prior='4파 저점/고점 '+fmt(q[-1][1])+' 이탈 시 재평가'
            if min(target)<=0 or (d==1 and price>max(target)*1.02) or (d==-1 and price<min(target)*.98): continue
            if n==4 and leg3<leg and max(after)-a[-1]>leg3: continue
            if n==4 and min(against)<=d*inv: continue
            # Avoid claiming current 3/5 before price has left the latest pivot.
            if d*price<=a[-1]: continue
            trend=sign+(' / '+str(n+1)+'파'); key=(n,d,tuple(x[0] for x in q)); item=dict(name=name,score=round(score),direction=direction,stage=trend,target='~'.join(fmt(x) for x in sorted(target))+' USDT',invalid=fmt(inv)+' USDT',note=note+' · '+prior,anchors=[{'time':dt.datetime.fromtimestamp(x[0] and b[x[0]]['t']/1000 or b[0]['t']/1000,UTC).isoformat(),'price':round(x[1],2),'wave':str(i)} for i,x in enumerate(q)],tf=tf)
            if key not in result or result[key]['score']<item['score']: result[key]=item
    return list(result.values())

def optional(fn):
    try: return fn()
    except Exception as e: print('optional:',str(e)[:180]); return None

def futures():
    fb='https://fapi.binance.com'; x=api(fb,'/fapi/v1/ticker/24hr',{'symbol':'BTCUSDT'}); p=api(fb,'/fapi/v1/premiumIndex',{'symbol':'BTCUSDT'}); oi=api(fb,'/fapi/v1/openInterest',{'symbol':'BTCUSDT'}); return float(x['quoteVolume']),float(p['lastFundingRate'])*100,float(oi['openInterest'])*float(p['markPrice'])
def fred(s):
    rows=list(csv.DictReader(io.StringIO(get('https://fred.stlouisfed.org/graph/fredgraph.csv',{'id':s})))); valid=[(list(x.values())[0],float(x[s])) for x in rows if x[s] not in ('','.','NA')]; return dict(date=valid[-1][0],value=valid[-1][1],change=round(valid[-1][1]-valid[-min(6,len(valid))][1],3))
def analyse(data,ticker,fut=None,macro=None):
    price=float(ticker['lastPrice']); spot=float(ticker['quoteVolume']); macro=macro or {}; trend={}; pool=[]
    for tf,b in data.items():
        if len(b)<55: raise ValueError('too few candles '+tf)
        ma=mean(x['c'] for x in b[-50:]); trend[tf]={'trend':'50봉 평균 위' if b[-1]['c']>ma else '50봉 평균 아래','rsi':round(rsi(b),1),'close':b[-1]['c'],'ma50':round(ma,2)}
        if tf in ('1h','4h'): pool.extend(candidates(b,tf,price))
    # De-duplicate same direction/stage per timeframe and favor 4h slightly.
    pool.sort(key=lambda x:x['score']+(3 if x['tf']=='4h' else 0),reverse=True); best=[]; seen=set()
    for x in pool:
        key=(x['direction'],x['stage'])
        if key in seen: continue
        seen.add(key); best.append(x)
        if len(best)==2: break
    blank=dict(name='유효 후보 미확인',score=None,target='—',invalid='—',note='현재 알고리즘이 인식한 구조 없음',anchors=[])
    best=(best+[blank,blank])[:2]; cvd=sum(2*x['buy']-x['v'] for x in data['1h'][-24:]); ratio=100*spot/(spot+fut[0]) if fut else None
    out=dict(updated=dt.datetime.now(UTC).astimezone(dt.timezone(dt.timedelta(hours=9))).strftime('%Y-%m-%d %H:%M KST'),price=price,price_text=f'{price:,.2f} USDT',change_text=f"{float(ticker['priceChangePercent']):+.2f}%",primary=best[0],alternative=best[1],trend=trend,spot_share=round(ratio,2) if ratio is not None else None,funding_pct=fut[1] if fut else None,oi_usdt=fut[2] if fut else None,spot_cvd_quote_24_closed_hours=round(cvd),macro=macro,source='Binance BTCUSDT spot / USDT-M perpetual if available',scope='1H·4H 단순 임펄스 후보 탐색. 주·일봉은 추세 참고. 복합파·다이아고날·전체 C파 차수 미구현. 점수는 확률 아님.')
    out['flow_text']=('현물 '+f'{ratio:.1f}% / 선물 {100-ratio:.1f}%' if ratio is not None else '선물 데이터 미수신')
    out['widget_text']='₿ BTC '+out['price_text']+' ('+out['change_text']+')\n최우선: '+best[0]['name']+'\n목표 '+best[0]['target']+' / 무효 '+best[0]['invalid']+'\n차선: '+best[1]['name']+'\n목표 '+best[1]['target']+' / 무효 '+best[1]['invalid']+'\n'+out['flow_text']+'\n'+out['updated']
    return out

def main():
    data={tf:bars(tf) for tf in ('1w','1d','4h','1h')}; ticker=api(BASE,'/api/v3/ticker/24hr',{'symbol':'BTCUSDT'}); fut=optional(futures); macro={s:optional(lambda:fred(s)) for s in ('DGS10','DFII10','DTWEXBGS')}; out=analyse(data,ticker,fut,macro); pathlib.Path('site').mkdir(exist_ok=True); pathlib.Path('site/data.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8'); print(out['widget_text'])
if __name__=='__main__': main()
