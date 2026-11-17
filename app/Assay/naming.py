"""Shared, conservative names for imported assay methods."""
import re

PROJECT = r'\d{6}-\d{6}-FSA(?:-HGR)?'


def method_name(text):
    text = re.sub(PROJECT, '', text, flags=re.I)
    text = re.sub(r'(?:Daily\s+)?Assay\s+File', '', text, flags=re.I).strip(' _-')
    qualification = bool(re.search(r'验证|qualification|validation|qualify|precision', text, re.I))
    sa = bool(re.search(r'(?<![a-z])SA(?![a-z])|样本分析|sample[ _-]+analysis', text, re.I))
    if not qualification and not sa:
        return None
    if qualification and sa:
        return None
    prefix = 'Qualification' if qualification else 'SA'
    text = re.sub(r'质控血|QC[ _-]*Blood', 'QC Blood', text, flags=re.I)
    text = re.sub(r'人员|分析员|Analyst', 'Analyst', text, flags=re.I)
    text = re.sub(r'(\d+)\s*(?:个)?样本', r'\1 samples', text)
    text = re.sub(r'验证|qualification|validation|qualify|precision|样本分析|sample[ _-]+analysis|(?<![a-z])SA(?![a-z])', '', text, flags=re.I)
    text = re.sub(r'[ _]+', ' ', text).strip(' _-')
    return prefix + ('_' + text if text else '')


def validate_name(text):
    name = method_name(text)
    if not name or not re.fullmatch(r'(?:SA|Qualification)(?:_[^<>:"/\\|?*\x00-\x1f]+)?', name) or name.endswith(('.', ' ')) or len(name) > 150:
        raise ValueError('名称须为 SA 或 Qualification，可加 _4 samples、_C0D1 Predose、_QC Blood、_Analyst 等说明。')
    return name
