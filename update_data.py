#!/usr/bin/env python3
"""Собирает data.json: погода Москвы (Open-Meteo) и курсы EUR/USD ЦБ РФ за ~30 дней."""
import json, time, urllib.request
from datetime import datetime

MONTHS = ['янв','фев','мар','апр','мая','июн','июл','авг','сен','окт','ноя','дек']

def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'kitchen-dash'}), timeout=25) as r:
                return json.loads(r.read().decode('utf-8'))
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(3)

def weather():
    return get('https://api.open-meteo.com/v1/forecast?latitude=55.7558&longitude=37.6173'
               '&current=temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code'
               '&daily=weather_code,temperature_2m_max,temperature_2m_min'
               '&wind_speed_unit=ms&timezone=Europe%2FMoscow&forecast_days=7')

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
