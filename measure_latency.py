"""Compute from human-annotated synchronized audio timestamps; no API calls."""
import argparse
import csv
from pathlib import Path


def compute(row):
    def get(name):
        value=row.get(name,'')
        return float(value) if value else None
    def delta(a,b):
        return round(a-b,4) if a is not None and b is not None else ''
    start,end,first,last=(get(n) for n in ('speech_start_s','speech_end_s',
                         'first_translated_audible_s','translated_end_s'))
    if start is not None and end is not None and end < start:
        raise ValueError('speech end precedes start')
    if first is not None and last is not None and last < first:
        raise ValueError('translation end precedes first audio')
    row.update(mouth_to_first_audio_s=delta(first,start),
               sentence_end_to_audio_s=delta(first,end),
               mouth_to_translation_end_s=delta(last,start),
               cumulative_lag_s=delta(get('observed_stream_time_s'),get('last_completed_source_end_s')))
    # A negative end-to-first is valid: true simultaneous audio may start before speech ends.
    return row


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args()
    if a.input.resolve()==a.output.resolve():raise ValueError('Use a distinct output file.')
    with a.input.open(newline='',encoding='utf-8-sig') as f:
        reader=csv.DictReader(f);fields=reader.fieldnames;rows=[compute(r) for r in reader]
    if not rows:raise ValueError('No annotated observations: an empty template is not a passed test.')
    with a.output.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
