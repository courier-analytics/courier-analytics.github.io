"""One readable daily table per DS, with the five requested native metrics."""
import html
from datetime import date,timedelta
from services_daily import METRICS,SHOPS,dates,normalize


def render(payload,shop):
    if shop not in SHOPS or payload.get('source_dataset')!=3035:raise ValueError('Unexpected report scope')
    reports=[r for r in payload['reports'] if r['shop']==shop]
    if len(reports)!=1:raise ValueError('Missing or duplicate shop report')
    rows=reports[0]['rows'];calendar=[d.isoformat() for d in dates(payload['from'],payload['to_exclusive'])]
    if [r['date'] for r in rows]!=calendar:raise ValueError('Daily calendar incomplete')
    valid=[{'shopno':shop,'report_day':r['date'],**{key:r[key] for key in METRICS}} for r in rows if not r.get('source_missing')]
    normalize(valid,shop,payload['from'],payload['to_exclusive'])
    def cell(value,kind):
        if value is None:return '<td class="missing">—</td>'
        text=str(value) if kind=='count' else f'{value*100:.1f}%' if kind=='share' else f'{value:.2f} мин'
        return '<td>'+html.escape(text)+'</td>'
    confirmed=sum(not r.get('source_missing') for r in rows)
    body=''
    for row in rows:
        body+='<tr><td>'+date.fromisoformat(row['date']).strftime('%d.%m.%Y')+'</td>'
        body+=''.join(cell(row[key],kind) for key,kind in zip(METRICS,('count','count','share','share','minutes')))
        body+='</tr>'
    first=date.fromisoformat(payload['from']).strftime('%d.%m.%Y');last=(date.fromisoformat(payload['to_exclusive'])-timedelta(days=1)).strftime('%d.%m.%Y')
    return '''<!doctype html><meta charset="utf-8"><style>*{box-sizing:border-box}body{margin:0;width:1200px;font:18px Arial,sans-serif;color:#233147;background:white}header{background:#1b2b49;color:white;padding:25px 28px}h1{font-size:30px;margin:0 0 12px}p{margin:6px 0;font-size:16px}main{padding:22px}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th{background:#263f68;color:white;padding:14px 12px;text-align:right;font-size:17px}td{padding:11px 12px;border-bottom:1px solid #e1e7ee;text-align:right}th:first-child,td:first-child{text-align:left}tr:nth-child(even){background:#f4f7fb}.missing{color:#8b97a6}.notes{font-size:15px;color:#66758a;line-height:1.6;margin-top:20px}</style><header><h1>Просрочки — ДС '''+str(shop)+'''</h1><p>'''+first+' — '+last+''' · Курьеры + Такси</p><p>По дате доставки · Полные сутки 00:00–24:00 МСК</p></header><main><table><thead><tr><th>Дата</th><th>Доставлено</th><th>Курьеров</th><th>Сборка</th><th>Общая (время)</th><th>C2E (ср. время)</th></tr></thead><tbody>'''+body+'''</tbody></table><div class="notes">Источник: Superset · services_lite · набор 3035. Использованы штатные формулы источника.<br>Просрочки показаны в процентах, C2E — в минутах. Число курьеров рассчитано отдельно за каждый день.<br>Дней с данными: '''+str(confirmed)+' из '+str(len(rows))+'''. Прочерк означает отсутствие подтверждённых данных, а не ноль.</div></main>'''
