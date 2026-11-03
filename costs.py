"""Compute from USER-VERIFIED official tariffs. Never calls an API or buys anything.

All tariffs must use one currency, exclude trials, and state an official URL/date.
Time rates must match the provider's measured billing unit, not an assumed VAD.
"""
import argparse
import json
from pathlib import Path


def calculate(tariff, hours=1):
    if not tariff.get('verified_at') or not tariff.get('official_source'):
        raise ValueError('Official tariff source and verification date required.')
    total = 0
    details = []
    for item in tariff['items']:
        if item.get('price_per_unit') is None:
            raise ValueError('Missing verified tariff: '+item['name'])
        if item.get('units_per_live_hour') is None:
            raise ValueError('Missing measured/explicit assumed usage: '+item['name'])
        value = item['price_per_unit'] * item['units_per_live_hour'] * hours
        details.append({'name':item['name'],'cost':value})
        total += value
    return {'live_hours':hours,'currency':tariff['currency'],'items':details,'total':total,
            'excludes':['tax','FX conversion','hardware','unlisted add-ons']}


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('tariff',type=Path)
    a=p.parse_args();d=json.loads(a.tariff.read_text())
    print(json.dumps({'one_hour':calculate(d,1),'monthly_3h_26d':calculate(d,78)},indent=2))
