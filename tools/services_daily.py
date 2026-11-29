"""Three bounded daily aggregate queries to Superset; never touches 1C or Telegram."""
import json,math,time
from datetime import date,datetime,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from superset_access import api
from services_pilot import chart_data
from prepare_openvpn import private_write
SHOPS=(5818,7745,5848)
METRICS=('qty_orders_delivered','qty_couriers','share_collection_delay_all','share_all_0_sla_offline','avg_order_time')
ROOT=Path('/opt/courier-analytics/private/services-daily')
TZ=ZoneInfo('Europe/Moscow')


def dates(first,end):
    first=date.fromisoformat(first);end=date.fromisoformat(end)
    if not 1<=(end-first).days<=31 or end>datetime.now(TZ).date():raise ValueError('Use 1..31 completed Moscow days')
    return [first+timedelta(days=i) for i in range((end-first).days)]


def expression(schema):
    columns={c['column_name']:c for c in schema.get('columns',[])}
    if not {'shopno','date_supply','delivery_type_group'}<=columns.keys() or not set(METRICS)<={m['metric_name'] for m in schema.get('metrics',[])}:raise ValueError('Daily metrics schema not verified')
    kind=str(columns['date_supply'].get('type','')).casefold()
    if 'datetime' in kind or 'timestamp' in kind:return "toDate(date_supply, 'Europe/Moscow')"
    if 'date' in kind:return 'toDate(date_supply)'
    raise ValueError('Date supply type not verified')


def query(shop,first,end,day_expression):
    dates(first,end)
    if shop not in SHOPS or day_expression not in ("toDate(date_supply, 'Europe/Moscow')",'toDate(date_supply)'):raise ValueError('Unexpected report scope')
    return {'datasource':{'id':3035,'type':'table'},'force':False,'result_format':'json','result_type':'full','queries':[{
        'columns':['shopno',{'expressionType':'SQL','sqlExpression':'toString('+day_expression+')','label':'report_day'}],
        'metrics':list(METRICS),'filters':[{'col':'shopno','op':'IN','val':[shop]},
          {'col':'delivery_type_group','op':'IN','val':['Курьеры','Такси']}],
        'time_range':'No filter','row_limit':32,'is_timeseries':False,'orderby':[],
        'extras':{'where':day_expression+" >= toDate('"+first+"') AND "+day_expression+" < toDate('"+end+"')",'having':''},'post_processing':[]}]}


def normalize(rows,shop,first,end):
    calendar=[d.isoformat() for d in dates(first,end)];result={}
    if not rows or len(rows)>=32:raise ValueError('Empty or truncated daily source')
    for row in rows:
        day=row.get('report_day')
        if row.get('shopno')!=shop or day not in calendar or day in result:raise ValueError('Unexpected daily row or duplicate day')
        item={'date':day}
        for key in METRICS:
            if key not in row:raise ValueError('Daily metric missing')
            value=row[key]
            if value is not None:
                if type(value) not in (int,float) or not math.isfinite(value) or value<0:raise ValueError('Invalid native metric')
                if key.startswith('share_') and value>1:raise ValueError('Percentage unit not verified')
                if key.startswith('qty_'):
                    if int(value)!=value:raise ValueError('Invalid count')
                    value=int(value)
            item[key]=value
        if item['qty_orders_delivered'] is None or item['qty_couriers'] is None:
            raise ValueError('Source day has no confirmed delivery/courier counts')
        result[day]=item
    return [result.get(day,{'date':day,**{key:None for key in METRICS},'source_missing':True}) for day in calendar]


def collect(opener,token,first,end):
    dates(first,end)
    code,data=api(opener,'/api/v1/dataset/3035',token=token)
    print('Daily metrics metadata HTTP: '+str(code),flush=True)
    if code!=200 or not isinstance(data,dict) or not isinstance(data.get('result'),dict):raise ValueError('Source metadata unavailable')
    grain=expression(data['result']);reports=[]
    for shop in SHOPS:
        code,data=chart_data(opener,token,query(shop,first,end,grain))
        print('Daily aggregate HTTP: DS '+str(shop)+'; status='+str(code),flush=True)
        blocks=data.get('result') if isinstance(data,dict) else None
        if code!=200 or not isinstance(blocks,list) or len(blocks)!=1:raise ValueError('Daily aggregate query not confirmed')
        block=blocks[0]
        if block.get('error') or block.get('status') not in ('success',None) or not isinstance(block.get('data'),list):raise ValueError('Daily source incomplete')
        reports.append({'shop':shop,'rows':normalize(block['data'],shop,first,end)})
        print('Daily aggregate verified: DS '+str(shop)+'; rows='+str(len(block['data'])),flush=True)
        if shop!=SHOPS[-1]:time.sleep(2)
    payload={'from':first,'to_exclusive':end,'source_dataset':3035,'delivery_types':['Курьеры','Такси'],
             'timezone':'Europe/Moscow','observed_at':datetime.now(TZ).isoformat(),'reports':reports}
    folder=ROOT/(first+'_'+end);folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    private_write(folder/'source.json',json.dumps(payload,ensure_ascii=False,indent=2))
    print('Three daily reports saved privately: '+str(folder/'source.json'),flush=True)
