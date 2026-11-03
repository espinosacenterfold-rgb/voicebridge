import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from costs import calculate
from measure_latency import compute


def test_simultaneous_translation_may_begin_before_sentence_ends():
    r=compute({'speech_start_s':'10','speech_end_s':'14','first_translated_audible_s':'12',
               'translated_end_s':'17','last_completed_source_end_s':'14','observed_stream_time_s':'17'})
    assert r['mouth_to_first_audio_s']==2
    assert r['sentence_end_to_audio_s']==-2
    assert r['mouth_to_translation_end_s']==7
    assert r['cumulative_lag_s']==3


def test_missing_audible_measurements_stay_missing():
    assert compute({'speech_start_s':'0'})['mouth_to_first_audio_s']==''


def test_cost_refuses_unverified_tariff():
    with pytest.raises(ValueError):calculate({'items':[]})


def test_month_is_78_hours_and_units_remain_explicit():
    tariff={'verified_at':'SYNTHETIC_TEST_ONLY','official_source':'SYNTHETIC_TEST_ONLY',
            'currency':'TEST_UNITS','items':[{'name':'test','price_per_unit':2,'units_per_live_hour':3}]}
    assert calculate(tariff,78)['total']==468
