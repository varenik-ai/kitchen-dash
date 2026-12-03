#!/usr/bin/env python3
"""Собирает data.json: погода Москвы из нескольких источников + курсы EUR/USD ЦБ РФ за ~30 дней.

Погода: основной прогноз Open-Meteo (температура, прогноз на 7 дней) плюс «голосование»
нескольких источников о текущем явлении (снег / дождь / гроза / туман / облачно / ясно):
Open-Meteo (модели best_match, icon, gfs, ecmwf, gem), MET Norway (yr.no), wttr.in.
Осадки засчитываются, если их видят минимум 2 источника.
"""
import json, time, urllib.request
from datetime import datetime

MONTHS = ['янв','фев','мар','апр','мая','июн','июл','авг','сен','окт','ноя','дек']
LAT, LON = 55.7558, 37.6173
UA = 'kitchen-dash/1.0 (github.com/varenik-ai/kitchen-dash)'


def get(url, tries=3, timeout=25):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=timeout) as r:
                return json.loads(r.read().decode('utf-8'))
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(3)


# ---------- приведение данных к виду явления ----------
def kind_from_code(c):
    """WMO-код (Open-Meteo) -> snow/rain/storm/fog/cloud/clear."""
    if c is None:
        return None
    if c in (0, 1):
        return 'clear'
    if c in (2, 3):
        return 'cloud'
    if c in (45, 48):
        return 'fog'
    if 71 <= c <= 77 or c in (85, 86):
        return 'snow'
    if c >= 95:
        return 'storm'
    return 'rain'


def kind_from_numbers(code, precip, snowfall, cloud, temp):
    k = kind_from_code(code)
    wet = (precip or 0) > 0 or (snowfall or 0) > 0
    if k in (None, 'clear', 'cloud', 'fog') and wet:
        # модель говорит «без осадков» в коде, но осадки в цифрах есть
        return 'snow' if ((snowfall or 0) > 0 or (temp is not None and temp <= 0.5)) else 'rain'
    if k == 'rain' and temp is not None and temp <= -1 and (snowfall or 0) > 0:
        return 'snow'
    if k is None:
        if cloud is None:
            return None
        return 'clear' if cloud < 25 else 'cloud'
    return k


def kind_from_metno(sym):
    s = (sym or '').split('_')[0]
    if not s:
        return None
    if 'thunder' in s:
        return 'storm'
    if 'snow' in s or 'sleet' in s:
        return 'snow'
    if 'rain' in s or 'drizzle' in s:
        return 'rain'
    if s == 'fog':
        return 'fog'
    if s in ('clearsky', 'fair'):
        return 'clear'
    return 'cloud'


WWO_SNOW = {179, 182, 185, 227, 230, 317, 320, 323, 326, 329, 332, 335, 338, 350, 362, 365, 368, 371, 374, 377, 392, 395}
WWO_RAIN = {176, 263, 266, 281, 284, 293, 296, 299, 302, 305, 308, 311, 314, 353, 356, 359}
WWO_STORM = {200, 386, 389}
WWO_FOG = {143, 248, 260}


def kind_from_wwo(c, precip_mm=None, temp=None):
    try:
        c = int(c)
    except Exception:
        return None
    if c in WWO_STORM:
        return 'storm'
    if c in WWO_SNOW:
        return 'snow'
    if c in WWO_RAIN:
        return 'rain'
    if c in WWO_FOG:
        return 'fog'
    if (precip_mm or 0) > 0:
        return 'snow' if (temp is not None and temp <= 0.5) else 'rain'
    return 'clear' if c == 113 else 'cloud'


# ---------- источники ----------
def src_openmeteo(model=None):
    url = ('https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s'
           '&current=temperature_2m,weather_code,precipitation,snowfall,cloud_cover'
           '&timezone=Europe%%2FMoscow' % (LAT, LON))
    if model:
        url += '&models=' + model
    c = get(url, tries=2)['current']
    return kind_from_numbers(c.get('weather_code'), c.get('precipitation'), c.get('snowfall'),
                             c.get('cloud_cover'), c.get('temperature_2m'))


def src_metno():
    j = get('https://api.met.no/weatherapi/locationforecast/2.0/compact?lat=%.2f&lon=%.2f' % (LAT, LON), tries=2)
    t = j['properties']['timeseries'][0]['data']
    sym = (t.get('next_1_hours') or t.get('next_6_hours') or {}).get('summary', {}).get('symbol_code')
    k = kind_from_metno(sym)
    prec = (t.get('next_1_hours') or {}).get('details', {}).get('precipitation_amount')
    temp = t['instant']['details'].get('air_temperature')
    if k in ('clear', 'cloud', 'fog') and (prec or 0) > 0:
        k = 'snow' if (temp is not None and temp <= 0.5) else 'rain'
    return k


def src_wttr():
    j = get('https://wttr.in/Moscow?format=j1', tries=2)
    c = j['current_condition'][0]
    return kind_from_wwo(c.get('weatherCode'), float(c.get('precipMM') or 0), float(c.get('temp_C')))


SOURCES = [
    ('open-meteo', lambda: src_openmeteo(None)),
    ('icon', lambda: src_openmeteo('icon_seamless')),
    ('gfs', lambda: src_openmeteo('gfs_seamless')),
    ('ecmwf', lambda: src_openmeteo('ecmwf_ifs025')),
    ('gem', lambda: src_openmeteo('gem_seamless')),
    ('met.no', src_metno),
    ('wttr.in', src_wttr),
]


def consensus(votes):
    """votes: {имя: явление}. Осадки выигрывают, если их видят >=2 источника (или >=1, когда ответили <=2)."""
    vals = [v for v in votes.values() if v]
    n = len(vals)
    if n == 0:
        return None
    cnt = {}
    for v in vals:
        cnt[v] = cnt.get(v, 0) + 1
    need = 2 if n >= 3 else 1
    if cnt.get('storm', 0) >= need:
        win = 'storm'
    elif cnt.get('snow', 0) + cnt.get('rain', 0) + cnt.get('storm', 0) >= need:
        win = 'snow' if cnt.get('snow', 0) >= cnt.get('rain', 0) else 'rain'
    elif cnt.get('fog', 0) >= max(2, (n + 1) // 2):
        win = 'fog'
    else:
        win = 'clear' if cnt.get('clear', 0) > cnt.get('cloud', 0) else 'cloud'
    agree = cnt.get(win, 0)
    if win in ('snow', 'rain'):
        agree = cnt.get('snow', 0) + cnt.get('rain', 0) + cnt.get('storm', 0)
    return {'kind': win, 'agree': agree, 'n': n, 'votes': votes}


def weather():
    w = get('https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s'
            '&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code,precipitation,snowfall,cloud_cover'
            '&daily=weather_code,temperature_2m_max,temperature_2m_min'
            '&wind_speed_unit=ms&timezone=Europe%%2FMoscow&forecast_days=7' % (LAT, LON))
    votes = {}
    for name, fn in SOURCES:
        try:
            votes[name] = fn()
        except Exception as e:
            print('source %s failed: %s' % (name, e))
    c = consensus(votes)
    if c:
        w['consensus'] = c
        print('consensus:', c['kind'], '%d/%d' % (c['agree'], c['n']), votes)
    return w


def rates(points=21):
    eur, usd, first = [], [], None
    url = 'https://www.cbr-xml-daily.ru/daily_json.js'
    while url and len(eur) < points:
        j = get(url)
        if first is None:
            d = datetime.fromisoformat(j['Date'])
            first = '%d %s' % (d.day, MONTHS[d.month - 1])
        eur.insert(0, j['Valute']['EUR']['Value'])
        usd.insert(0, j['Valute']['USD']['Value'])
        prev = j.get('PreviousURL')
        url = ('https:' + prev if prev.startswith('//') else prev) if prev else None
    return {'eur': eur, 'usd': usd, 'date': first}


if __name__ == '__main__':
    out = {'updated': int(time.time())}
    try:
        out['weather'] = weather()
    except Exception as e:
        print('weather failed:', e)
    try:
        out['rates'] = rates()
    except Exception as e:
        print('rates failed:', e)
    if 'weather' not in out and 'rates' not in out:
        raise SystemExit('no data')
    # если одна из частей не обновилась, сохраняем прежнюю
    try:
        old = json.load(open('data.json', encoding='utf-8'))
        for k in ('weather', 'rates'):
            if k not in out and k in old:
                out[k] = old[k]
    except Exception:
        pass
    json.dump(out, open('data.json', 'w', encoding='utf-8'), ensure_ascii=False)
    print('ok')
