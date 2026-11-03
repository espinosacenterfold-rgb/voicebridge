"""Bounded speech-test primitives. No network, models, or Windows side effects."""
from collections import deque, Counter
from decimal import Decimal
import math
import re
import struct
import threading


class SpeechError(RuntimeError):pass


class CallBudget:
    def __init__(self,limit=10):self.limit=limit;self.used=0;self.lock=threading.Lock()
    def reserve(self):
        with self.lock:
            if self.used>=self.limit:raise SpeechError(f'本轮已达到 {self.limit} 次请求上限；请停止并查看供应商用量。')
            self.used+=1
            return self.used


def numeric_guard(source,translation):
    def numbers(t):
        t=re.sub(r'(?<!\d)(\d{1,3}(?:,\d{3})+)(?!\d)',lambda m:m[0].replace(',',''),t)
        return Counter(('code',x) if len(x)>1 and x.startswith('0') and '.' not in x else ('number',Decimal(x).normalize()) for x in re.findall(r'-?\d+(?:\.\d+)?',t))
    if numbers(source)!=numbers(translation):
        raise SpeechError('中英文的数字出现差异，已阻止播放。请核对识别文字和英文，不要直接用于价格播报。')


SMALL=['zero','one','two','three','four','five','six','seven','eight','nine','ten','eleven','twelve','thirteen','fourteen','fifteen','sixteen','seventeen','eighteen','nineteen']
TENS=['','','twenty','thirty','forty','fifty','sixty','seventy','eighty','ninety']


def integer_words(n):
    if n<0:return 'minus '+integer_words(-n)
    if n<20:return SMALL[n]
    if n<100:return TENS[n//10]+(' '+SMALL[n%10] if n%10 else '')
    if n<1000:return SMALL[n//100]+' hundred'+(' '+integer_words(n%100) if n%100 else '')
    for scale,name in [(10**9,'billion'),(10**6,'million'),(1000,'thousand')]:
        if n>=scale:
            if n>=10**12:raise SpeechError('数字超出本测试播报范围，请缩短并核对。')
            return integer_words(n//scale)+' '+name+(' '+integer_words(n%scale) if n%scale else '')


def decimal_words(s):
    minus=s.startswith('-');s=s.lstrip('-')
    a,sep,b=s.partition('.')
    base=' '.join(SMALL[int(x)] for x in a) if len(a)>1 and a.startswith('0') else integer_words(int(a))
    return ('minus ' if minus else '')+base+(' point '+' '.join(SMALL[int(x)] for x in b) if sep else '')


def spoken_english(text):
    if not isinstance(text,str) or not text.strip() or len(text)>600:raise SpeechError('英文为空或过长；请缩短句子。')
    text=text.replace('’',"'").replace('–','-').replace('—','-').replace('&',' and ')
    # Grouped thousands are removed only for valid three-digit groups.
    text=re.sub(r'(?<!\d)(\d{1,3}(?:,\d{3})+)(?!\d)',lambda m:m[0].replace(',',''),text)
    def rm(m):
        value=m[1];whole,sep,cents=value.partition('.')
        if sep and len(cents)>2:raise SpeechError('RM 金额超过两位小数，请人工核对。')
        amount=integer_words(int(whole))+' ringgit'
        if cents and int(cents.ljust(2,'0')):amount+=' and '+integer_words(int(cents.ljust(2,'0')))+' sen'
        return amount
    text=re.sub(r'\bRM\s*(\d+(?:\.\d+)?)',rm,text,flags=re.I)
    text=re.sub(r'(?<!\w)(\d+)\s*[-]\s*(\d+)(?!\w)',lambda m:decimal_words(m[1])+' to '+decimal_words(m[2]),text)
    text=re.sub(r'-?\d+(?:\.\d+)?',lambda m:decimal_words(m[0]),text)
    text=text.replace('%',' percent ')
    return text


def rms(pcm):
    a=[s[0] for s in struct.iter_unpack('<h',pcm)]
    return math.sqrt(sum(x*x for x in a)/max(1,len(a)))/32768


class Segmenter:
    """RMS endpointing; no claim of neural VAD or robust music separation."""
    def __init__(self,rate=16000,threshold=.008,end_silence=.3,max_speech=5):
        self.rate=rate;self.threshold=threshold;self.end_silence=end_silence;self.max_speech=max_speech
        self.pre=deque(maxlen=3);self.active=[];self.duration=0;self.silence=0;self.voiced=0
    def feed(self,pcm):
        duration=len(pcm)/(self.rate*2);loud=rms(pcm)>=self.threshold
        if not self.active:
            if not loud:self.pre.append(pcm);return None
            self.active=list(self.pre);self.pre.clear();self.duration=sum(len(x) for x in self.active)/(self.rate*2)
        self.active.append(pcm);self.duration+=duration
        self.silence=0 if loud else self.silence+duration
        if loud:self.voiced+=duration
        if self.silence>=self.end_silence or self.duration>=self.max_speech:
            result=b''.join(self.active) if self.voiced>=.25 else None
            self.active=[];self.duration=0;self.silence=0;self.voiced=0
            return result
        return None
