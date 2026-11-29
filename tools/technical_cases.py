"""Reviewed engineering cases, fixed inputs and independently worked subproblems.

No random filling: every case declares five distinct learning checks. Numerical
options are perturbations around the worked result; analytical choices are explicit.
Run tools/expand_technical_bank.py to reproduce the published JSON.
"""
import math
CASES={}
def case(topic,context,checks,source=None):
 assert len(checks)==5,(topic,len(checks))
 CASES.setdefault(topic,[]).append((context,checks,source))
def n(prompt,value,unit,solution,digits=2):
 value=round(value,digits)
 step=max(10**(-digits),abs(value)*.17)
 variants=[value,value+step,value-step,value+2.3*step] if value else [0,step,2.3*step,4.7*step]
 fmt=lambda x:(f'{x:.{digits}f}'.rstrip('0').rstrip('.') if digits else str(round(x)))+(' '+unit if unit else '')
 options=[fmt(v) for v in variants]
 assert len(set(options))==4,(prompt,options)
 return (prompt,options,solution+' Ответ: '+options[0].rstrip('.')+'.','Согласуйте единицы и последовательно подставьте данные в расчётную зависимость.')
def a(prompt,right,wrong,why):
 assert len(wrong)==3
 return (prompt,[right]+wrong,why,'Проверьте, какое из условий действительно следует из приведённых данных.')
