#!/usr/bin/env python3
"""Separate Wolfpack paper lab. Never reads or writes the live picks or prior trial logs."""
import json, math, re, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean

ROOT=Path(__file__).resolve().parents[1]
START=datetime(2026,12,12,17,16,tzinfo=timezone.utc)
END=datetime(2027,1,11,tzinfo=timezone.utc)
DATA=ROOT/'model-lab-results.json'
SUMMARY=ROOT/'model-lab-summary.json'
CACHE=ROOT/'model-lab-pace-cache.json'
API='https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/'
HEAD={'User-Agent':'WolfpackLab/1.0 (college basketball statistics)','Accept':'application/json'}
MAJORS={'Boston College','Clemson','Duke','Florida State','Georgia Tech','Louisville','Miami','NC State','North Carolina','Notre Dame','Pittsburgh','SMU','Stanford','Syracuse','California','Virginia','Virginia Tech','Wake Forest','Illinois','Indiana','Iowa','Maryland','Michigan','Michigan State','Minnesota','Nebraska','Northwestern','Ohio State','Oregon','Penn State','Purdue','Rutgers','UCLA','USC','Washington','Wisconsin','Arizona','Arizona State','Baylor','BYU','Cincinnati','Colorado','Houston','Iowa State','Kansas','Kansas State','Oklahoma State','TCU','Texas Tech','UCF','Utah','West Virginia','Alabama','Arkansas','Auburn','Florida','Georgia','Kentucky','LSU','Mississippi State','Missouri','Oklahoma','Ole Miss','South Carolina','Tennessee','Texas','Texas A&M','Vanderbilt','Butler','Connecticut','Creighton','DePaul','Georgetown','Marquette','Providence','Seton Hall',"St. John's",'Villanova','Xavier'}

# Snapshot of the original paper-trial predictor, with optional isolated inputs.
def fetch(url):
    req=urllib.request.Request(url,headers=HEAD)
    with urllib.request.urlopen(req,timeout=20) as response:
        return json.load(response)
def numeric(v):
    try: return v is not None and v!='' and float(v)==float(v)
    except (ValueError,TypeError): return False
def record(c):
    records=c.get('records') or []
    item=next((r for r in records if r.get('type')=='total'),records[0] if records else {})
    m=re.match(r'^(\d+)-(\d+)',str(item.get('summary','')))
    if not m:return None
    w,l=map(int,m.groups())
    return (w/(w+l),w+l) if w+l else None
def rank(c):
    v=(c.get('curatedRank') or {}).get('current') or (c.get('team') or {}).get('rank') or 0
    try:return int(v)
    except (TypeError,ValueError):return 0
def model(h,a,history,market_spread=None,neutral=False,opponent_margin=0):
    ht=str((h.get('team') or {}).get('id') or '')
    at=str((a.get('team') or {}).get('id') or '')
    hs=history.get(ht,[])
    aa=history.get(at,[])
    if len(hs)<2 or len(aa)<2:return None
    hr,ar=record(h),record(a)
    rh,ra=rank(h),rank(a)
    rank_signal=(4 if 1<=rh<=25 else 0)-(4 if 1<=ra<=25 else 0)
    record_signal=(hr[0]-ar[0])*8*min(1,min(hr[1],ar[1])/8) if hr and ar else 0
    prior=(0 if neutral else 2.5)+rank_signal+record_signal
    home_pts=(sum(x[0] for x in hs)/len(hs)+sum(x[1] for x in aa)/len(aa))/2+(0 if neutral else 1.5)
    away_pts=(sum(x[0] for x in aa)/len(aa)+sum(x[1] for x in hs)/len(hs))/2-(0 if neutral else 1.5)
    weight=min(.65,min(len(hs),len(aa))/8)
    total=max(115,min(175,144*(1-weight)+(home_pts+away_pts)*weight))
    margin=max(-22,min(22,prior*(1-weight)+(home_pts-away_pts+opponent_margin)*weight))
    if market_spread is not None:
        center=-market_spread
        margin=max(center-9,min(center+9,margin))
    return round((total+margin)/2,1),round((total-margin)/2,1)

def lines(odds,h,a):
    if not odds:return None,None,None
    spread=odds.get('spread')
    total=odds.get('overUnder')
    fav=odds.get('favorite') or {}
    if not isinstance(fav,dict):fav={}
    favorite=fav.get('team') or fav.get('id') or {}
    if isinstance(favorite,dict):favorite=favorite.get('id')
    homeid=str(h.get('team',{}).get('id'))
    awayid=str(a.get('team',{}).get('id'))
    home_line=None
    if numeric(spread):
        if favorite is not None and str(favorite)==homeid:home_line=-abs(float(spread))
        elif favorite is not None and str(favorite)==awayid:home_line=abs(float(spread))
        elif numeric((odds.get('homeTeamOdds') or {}).get('spread')):home_line=float(odds['homeTeamOdds']['spread'])
        else:
            prefix=str(odds.get('details') or '').split(' ')[0]
            if prefix==h.get('team',{}).get('abbreviation'):home_line=-abs(float(spread))
            elif prefix==a.get('team',{}).get('abbreviation'):home_line=abs(float(spread))
    t=float(total) if numeric(total) and float(total)>0 else None
    provider=(odds.get('provider') or {}).get('name') or 'ESPN'
    return home_line,t,provider

def aligned_scores(item,h,a):
    """Assign finals to the teams identified in the pre-tip capture."""
    def name(s): return re.sub(r'[^a-z0-9]','',str(s or '').casefold())
    current=(h,a)
    scores=[int(c['score']) for c in current]
    ids=[str((c.get('team') or {}).get('id') or '') for c in current]
    names=[name((c.get('team') or {}).get('displayName')) for c in current]
    wanted_ids=[str(item.get('home_id') or ''),str(item.get('away_id') or '')]
    wanted_names=[name(item.get('home')),name(item.get('away'))]
    for actual,wanted in ((ids,wanted_ids),(names,wanted_names)):
        if all(actual) and all(wanted) and len(set(actual))==2 and set(actual)==set(wanted):
            return tuple(scores[actual.index(k)] for k in wanted)
    return None

def read(path):
    return json.loads(path.read_text()) if path.exists() else {}

def write(path,obj):
    path.write_text(json.dumps(obj,indent=2,sort_keys=True)+'\n')

def clock():
    return datetime.now(timezone.utc)

def tip(event):
    try: return datetime.fromisoformat(event['date'].replace('Z','+00:00'))
    except (KeyError,TypeError,ValueError): return None

def box_possessions(body):
    teams=body.get('boxscore',{}).get('teams',[])
    if len(teams)!=2: return None
    comp=(body.get('header',{}).get('competitions') or [{}])[0]
    status=comp.get('status',{})
    state=status.get('type',{})
    if not state.get('completed') or state.get('name')!='STATUS_FINAL':
        return None
    if (status.get('period') or 0)>2 or re.search(r'\b\d*OT\b|overtime',str(state.get('shortDetail',''))+' '+str(state.get('detail','')),re.I):
        return None
    estimates=[]
    for team in teams:
        d={row['name']:row.get('displayValue') for row in team.get('statistics',[]) if 'name' in row}
        try:
            fga=int(d['fieldGoalsMade-fieldGoalsAttempted'].split('-')[1])
            fta=int(d['freeThrowsMade-freeThrowsAttempted'].split('-')[1])
            oreb=int(d['offensiveRebounds'])
            turnovers=int(d.get('totalTurnovers',d.get('turnovers')))
        except (ValueError,TypeError,KeyError,IndexError,AttributeError):
            return None
        n=fga-oreb+turnovers+.475*fta
        if not 40<=n<=110: return None
        estimates.append(n)
    return round(mean(estimates),3)

def pace_profile(team_history,poss):
    games=[(pf,pa,poss[eid]) for eid,_,pf,pa in team_history[-6:] if poss.get(eid)]
    if len(games)<3: return None
    n=sum(g[2] for g in games)
    return n/len(games),sum(g[0] for g in games)/n,sum(g[1] for g in games)/n

def pace_total(base_total,home_hist,away_hist,poss):
    h,a=pace_profile(home_hist,poss),pace_profile(away_hist,poss)
    if not h or not a: return None
    possessions=(h[0]+a[0])/2
    raw=possessions*((h[1]+a[2])/2+(a[1]+h[2])/2)
    return round(.65*raw+.35*base_total,1)

def corrections(team_history,all_history):
    results=[]
    for eid,opp,_,_ in team_history[-6:]:
        others=[(pf,pa) for other,_,pf,pa in all_history.get(opp,[]) if other!=eid]
        if len(others)>=3:
            results.append((72-mean(pa for _,pa in others),72-mean(pf for pf,_ in others)))
    n=len(results)
    if n<3: return None
    shrink=n/(n+5)
    return tuple(max(-6,min(6,shrink*mean(r[i] for r in results))) for i in (0,1))

def opponent_addition(home_hist,away_hist,all_history):
    h,a=corrections(home_hist,all_history),corrections(away_hist,all_history)
    if h is None or a is None: return None
    return (h[0]+a[1]-a[0]-h[1])/2

def sign(x):
    return 1 if x>.001 else -1 if x<-.001 else 0

def paired_summary(items,key,metric):
    rows=[r for r in items if r.get(key) is not None and r.get('actual_margin') is not None]
    actual_key='actual_total' if metric=='total' else 'actual_margin'
    base_key='baseline_total' if metric=='total' else 'baseline_margin'
    def avg_err(k):
        if not rows:return None
        return round(mean(abs(r[k]-r[actual_key]) for r in rows),2)
    def picks(market):
        counts={'comparable':0,'baseline_hits':0,'candidate_hits':0,'candidate_no_pick':0,'baseline_no_pick':0,'disagreements':0,'candidate_disagreement_hits':0}
        for r in rows:
            line=0 if market=='winner' else r.get('home_spread' if market=='spread' else 'total_line')
            if line is None:continue
            adj=line if market=='spread' else -line
            bs,cs,real=sign(r[base_key]+adj),sign(r[key]+adj),sign(r[actual_key]+adj)
            if not real:continue
            counts['baseline_no_pick']+=not bs
            counts['candidate_no_pick']+=not cs
            if not bs or not cs:continue
            counts['comparable']+=1
            counts['baseline_hits']+=bs==real
            counts['candidate_hits']+=cs==real
            if bs!=cs:
                counts['disagreements']+=1
                counts['candidate_disagreement_hits']+=cs==real
        return counts
    result={'captured':sum(r.get(key) is not None for r in items),'graded':len(rows),
            'baseline_mean_absolute_error':avg_err(base_key),'candidate_mean_absolute_error':avg_err(key)}
    for market in (('total',) if metric=='total' else ('spread','winner')):
        result[market]=picks(market)
    return result

def team_ratings(finals,as_of):
    """Ridge-regularized score-margin ratings from finals observed before capture."""
    links={}
    for when,hi,ai,hp,ap,neutral in finals:
        if when>=as_of or hi==ai: continue
        weight=2**(-(as_of-when).total_seconds()/(21*86400))
        margin=max(-25,min(25,hp-ap-(0 if neutral else 2.5)))
        links.setdefault(hi,[]).append((ai,margin,weight))
        links.setdefault(ai,[]).append((hi,-margin,weight))
    rating={tid:0.0 for tid in links}
    for _ in range(35):
        rating={tid:sum(w*(m+rating.get(opp,0)) for opp,m,w in edges)/(4+sum(w for _,_,w in edges))
                for tid,edges in links.items()}
    return {tid:r for tid,r in rating.items() if len(links[tid])>=5}

def power_blend(ratings,hi,ai,neutral,spread):
    if spread is None or hi not in ratings or ai not in ratings or neutral is None:
        return None
    independent=ratings[hi]-ratings[ai]+(0 if neutral else 2.5)
    return round(.75*(-spread)+.25*independent,1)

def make_market_comparison(rows):
    relevant=[r for r in rows if r.get('power_margin') is not None and r.get('actual_margin') is not None and r.get('home_spread') is not None]
    comp=[r for r in relevant if all(sign(x) for x in (r['power_margin'],r['baseline_margin'],r['home_spread'],r['actual_margin']))]
    counts={}
    for name,k,v in [('original','baseline_margin',1),('power_market_blend','power_margin',1),('market_only','home_spread',-1)]:
        counts[name]={'winner_hits':sum(sign(v*r[k])==sign(r['actual_margin']) for r in comp),
                      'mean_absolute_margin_error':round(mean(abs(v*r[k]-r['actual_margin']) for r in relevant),2) if relevant else None}
    return {'winner_games_all_three':len(comp),'margin_games_all_three':len(relevant),'scores':counts,
            'blend_vs_market_disagreements':sum(sign(r['power_margin'])!=sign(-r['home_spread']) for r in comp)}

def totals_filter_report(rows):
    # This filter abstains; it does not change the original model’s underlying picks.
    all_results=[]
    filtered=[]
    for r in rows:
        if r.get('total_line') is None or r.get('actual_total') is None: continue
        edge=round(r['baseline_total']-r['total_line'],1)
        if not sign(edge): continue
        outcome=sign(r['actual_total']-r['total_line'])
        grade='P' if not outcome else 'W' if sign(edge)==outcome else 'L'
        all_results.append(grade)
        if edge<=-2: filtered.append(grade)
    def counts(grades):
        return {key:grades.count(grade) for key,grade in [('wins','W'),('losses','L'),('pushes','P')]}
    return {'unfiltered':counts(all_results),'original_unders_at_least_two_points':counts(filtered)}

def main():
    now=clock()
    items,cache=read(DATA),read(CACHE)
    errors=[]
    dates=[(now+timedelta(days=d)).strftime('%Y%m%d') for d in range(-35,2)]
    def scoreboard(day):
        try:
            return day,fetch(API+'scoreboard?dates='+day+'&groups=50&limit=500').get('events',[]),None
        except Exception as e:
            return day,[],str(e)
    with ThreadPoolExecutor(max_workers=7) as pool:
        daily=list(pool.map(scoreboard,dates))
    for day,_,error in daily:
        if error: errors.append(day+': '+error)
    events={str(e['id']):e for _,batch,_ in daily for e in batch if e.get('id') and tip(e)}
    baseline_ids={str(e['id']) for _,batch,_ in daily[-16:] for e in batch if e.get('id')}
    history={}
    rating_finals=[]
    targets=[]
    for eid,e in sorted(events.items(),key=lambda kv:tip(kv[1])):
        comp=(e.get('competitions') or [{}])[0]
        sides=comp.get('competitors',[])
        h=next((c for c in sides if c.get('homeAway')=='home'),None)
        a=next((c for c in sides if c.get('homeAway')=='away'),None)
        if not h or not a:continue
        hi,ai=str(h.get('team',{}).get('id') or ''),str(a.get('team',{}).get('id') or '')
        if not hi or not ai: continue
        status=e.get('status',{}).get('type',{})
        when=tip(e)
        if when<now and status.get('completed') and str(status.get('name','')).startswith('STATUS_FINAL') and numeric(h.get('score')) and numeric(a.get('score')):
            hp,ap=float(h['score']),float(a['score'])
            if hp!=ap:
                venue=comp.get('neutralSite')
                if isinstance(venue,bool):
                    rating_finals.append((when,hi,ai,hp,ap,venue))
                history.setdefault(hi,[]).append((eid,ai,hp,ap))
                history.setdefault(ai,[]).append((eid,hi,ap,hp))
                if eid in items:
                    final=aligned_scores(items[eid],h,a)
                    if final is not None:
                        items[eid].update(actual_margin=final[0]-final[1],actual_total=sum(final))
            continue
        if eid in items or not START<=now<END or not now<when<min(END,now+timedelta(days=2)):
            continue
        if status.get('state')!='pre': continue
        if any(c.get('team',{}).get('location') in MAJORS for c in (h,a)):
            targets.append((eid,when,comp,h,a,hi,ai))
    team_ids={tid for *_,hi,ai in targets for tid in (hi,ai)}
    keep={eid for records in history.values() for eid,_,_,_ in records}
    cache={eid:v for eid,v in cache.items() if eid in keep}
    priority=[]
    for _,_,_,_,_,hi,ai in targets:
        for tid in (hi,ai):
            recent=history.get(tid,[])[-6:]
            have=sum(bool(cache.get(eid)) for eid,_,_,_ in recent)
            for eid,_,_,_ in reversed(recent):
                if have>=4: break
                if eid not in cache:
                    priority.append(eid)
                    have+=1
    extras=sorted({eid for tid in team_ids for eid,_,_,_ in history.get(tid,[])[-6:] if eid not in cache},
                  key=lambda eid:tip(events[eid]),reverse=True)
    needed=list(dict.fromkeys(priority+extras))
    # Public feed, no paid key; cache verified results and cap each run's fetches.
    request_ids=needed[:100]
    targets_by_id={t[0]:t for t in targets}
    markets={}
    def request_summary(eid):
        try: return eid,fetch(API+'summary?event='+eid),None
        except Exception as e: return eid,{},str(e)
    market_ids=[t[0] for t in targets if not t[2].get('odds')][:60]
    with ThreadPoolExecutor(max_workers=6) as pool:
        for eid,body,err in pool.map(request_summary,request_ids+market_ids):
            if err:
                errors.append(eid+': '+err)
                continue
            if eid in targets_by_id:
                markets[eid]=(body.get('pickcenter') or body.get('odds') or [None])[0]
            else:
                n=box_possessions(body)
                if n is not None or body.get('boxscore',{}).get('teams'):
                    cache[eid]=n
    baseline_history={tid:[(pf,pa) for eid,_,pf,pa in recs if eid in baseline_ids] for tid,recs in history.items()}
    ratings=team_ratings(rating_finals,now)
    fresh=0
    for eid,when,comp,h,a,hi,ai in targets:
        spread,total,provider=lines((comp.get('odds') or [markets.get(eid)])[0],h,a)
        if spread is None and total is None: continue
        base=model(h,a,baseline_history,spread)
        if base is None: continue
        baseline_margin=round(base[0]-base[1],1)
        baseline_total=round(sum(base),1)
        neutral=comp.get('neutralSite') is True
        neutral_base=model(h,a,baseline_history,spread,neutral=True) if neutral else None
        h_hist,a_hist=history.get(hi,[]),history.get(ai,[])
        delta=opponent_addition(h_hist,a_hist,history)
        adj=model(h,a,baseline_history,spread,opponent_margin=delta) if delta is not None else None
        pace=pace_total(baseline_total,h_hist,a_hist,cache)
        captured=clock()
        if not START<=captured<when<END: continue
        items[eid]={'captured_utc':captured.isoformat(),'tip_utc':when.isoformat(),
                    'home':h['team'].get('displayName'),'away':a['team'].get('displayName'),
                    'home_id':hi,'away_id':ai,
                    'home_spread':spread,'total_line':total,'provider':provider,'neutral':neutral,
                    'baseline_margin':baseline_margin,'baseline_total':baseline_total,
                    'pace_total':pace,
                    'power_margin':power_blend(ratings,hi,ai,comp.get('neutralSite'),spread),
                    'opponent_margin':round(adj[0]-adj[1],1) if adj is not None else None,
                    'neutral_margin':round(neutral_base[0]-neutral_base[1],1) if neutral_base is not None else None}
        fresh+=1
    rows=list(items.values())
    report={'version':'isolated-model-lab-v1','updated_utc':clock().isoformat(),
            'capture_end_utc':END.isoformat(),'captured_games':len(rows),'new_games':fresh,
            'graded_games':sum('actual_margin' in r for r in rows),
            'neutral_games_captured':sum(r['neutral'] for r in rows),
            'pace':paired_summary(rows,'pace_total','total'),
            'opponent':paired_summary(rows,'opponent_margin','margin'),
            'neutral':paired_summary(rows,'neutral_margin','margin'),
            'power':paired_summary(rows,'power_margin','margin'),
            'power_vs_market':make_market_comparison(rows),
            'totals_paper_filter':totals_filter_report(rows),
            'source_error_count':len(errors),'source_errors':errors[:20]}
    write(DATA,items)
    write(CACHE,cache)
    write(SUMMARY,report)
    print(json.dumps(report,indent=2))

if __name__=='__main__':
    main()
