import sys,tempfile,json,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from services_daily import query,normalize,expression,SHOPS,METRICS,collect
from services_daily_render import render
FIRST='2026-11-08';END='2026-11-29'
def row(shop,day=FIRST):return {'shopno':shop,'report_day':day,'qty_orders_delivered':100,'qty_couriers':5,'share_collection_delay_all':.15,'share_all_0_sla_offline':.25,'avg_order_time':78.15}
def records(shop):return [row(shop,f'2026-11-{day:02}') for day in range(8,29)]
class DailyServices(unittest.TestCase):
 def test_scope_is_daily_aggregates_and_native_metrics_not_order_export(self):
  for shop in SHOPS:
   payload=query(shop,FIRST,END,"toDate(date_supply, 'Europe/Moscow')")
   self.assertFalse(payload['force']);item=payload['queries'][0]
   self.assertEqual(item['metrics'],list(METRICS));self.assertEqual(item['row_limit'],32)
   self.assertEqual(item['filters'][0]['val'],[shop]);self.assertEqual(item['filters'][1]['val'],['Курьеры','Такси'])
   self.assertIn("< toDate('2026-11-29')",item['extras']['where'])
   self.assertEqual(item['time_range'],'2026-11-08T00:00:00 : 2026-11-29T00:00:00')
   self.assertEqual(item['filters'][2],{'col':'date_supply','op':'TEMPORAL_RANGE','val':item['time_range']})
   self.assertEqual(item['granularity'],'date_supply')
   self.assertEqual(item['columns'][1]['label'],'report_day')
 def test_missing_day_remains_unknown_and_bad_scope_is_rejected(self):
  with self.assertRaisesRegex(ValueError,'1/21'):
   normalize([row(5818,'2026-11-28')],5818,FIRST,END)
  for records in ([row(7745)],[row(5818),row(5818)],[{**row(5818),'avg_order_time':-1}],[{**row(5818),'share_all_0_sla_offline':25}]):
   with self.assertRaises(ValueError):normalize(records,5818,FIRST,END)
 def test_renderer_keeps_each_shop_separate_and_removes_hour_and_risk(self):
  payload={'source_dataset':3035,'from':FIRST,'to_exclusive':END,'reports':[{'shop':s,'rows':normalize(records(s),s,FIRST,END)} for s in SHOPS]}
  for shop in SHOPS:
   output=render(payload,shop)
   self.assertIn('ДС '+str(shop),output);self.assertIn('78.15 мин',output);self.assertIn('15.0%',output)
   self.assertEqual(output.count('<tr>'),22)
   self.assertNotIn('За час',output);self.assertNotIn('риск',output.lower())
   for other in set(SHOPS)-{shop}:self.assertNotIn('ДС '+str(other),output)
 def test_metadata_type_and_native_metric_presence_are_verified(self):
  schema={'columns':[{'column_name':c,'type':'DateTime' if c=='date_supply' else 'String'} for c in ('shopno','date_supply','delivery_type_group')], 'metrics':[{'metric_name':m} for m in METRICS]}
  self.assertEqual(expression(schema),"toDate(date_supply, 'Europe/Moscow')")
  schema['metrics']=[]
  with self.assertRaises(ValueError):expression(schema)
 def test_collection_uses_three_queries_and_writes_only_after_all_verified(self):
  schema={'columns':[{'column_name':c,'type':'Date'} for c in ('shopno','date_supply','delivery_type_group')],'metrics':[{'metric_name':m} for m in METRICS]}
  with tempfile.TemporaryDirectory() as folder,patch('services_daily.ROOT',Path(folder)),patch('services_daily.api',return_value=(200,{'result':schema})),patch('services_daily.time.sleep'),patch('services_daily.chart_data',side_effect=[(200,{'result':[{'data':records(s),'status':'success'}]}) for s in SHOPS]) as calls:
   collect(None,'fixture',FIRST,END)
   self.assertEqual(calls.call_count,3)
   data=json.loads((Path(folder)/(FIRST+'_'+END)/'source.json').read_text())
   self.assertEqual([r['shop'] for r in data['reports']],list(SHOPS))
 def test_unknown_delivery_is_not_automatically_sent_twice(self):
  import run_services_daily as run
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);batch=root/'batch';batch.mkdir()
   (batch/'source.json').write_text(json.dumps({'from':FIRST,'to_exclusive':END}))
   for shop in SHOPS:(batch/('ds-'+str(shop)+'.png')).write_bytes(b'fixture')
   with patch.object(run,'ROOT',root),patch('late_bot_group.load_token',return_value='fixture'),patch('late_bot_group.api',return_value={'id':-100123,'type':'supergroup'}),patch('send_services_photo.send',side_effect=[{'message_id':10},RuntimeError('unknown')]) as send:
    with self.assertRaises(RuntimeError):run.deliver(batch,'https://t.me/c/123/4')
    with self.assertRaises(RuntimeError):run.deliver(batch,'https://t.me/c/123/4')
    self.assertEqual(send.call_count,2)

 def test_rows_with_null_counts_are_not_accepted_as_finished_report(self):
  records=[{**row(5818),**{key:None for key in METRICS}}]
  with self.assertRaises(ValueError):normalize(records,5818,FIRST,END)
  records=[{**row(5818),'qty_orders_delivered':None}]
  with self.assertRaises(ValueError):normalize(records,5818,FIRST,END)

 def test_correction_replaces_original_messages_and_is_idempotent(self):
  import run_services_daily as run
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);batch=root/'batch';batch.mkdir()
   (batch/'source.json').write_text(json.dumps({'from':FIRST,'to_exclusive':END}))
   for shop in SHOPS:(batch/('ds-'+str(shop)+'.png')).write_bytes(b'original')
   with patch.object(run,'ROOT',root),patch('late_bot_group.load_token',return_value='fixture'),patch('late_bot_group.api',return_value={'id':-100123,'type':'supergroup'}),patch('send_services_photo.send',side_effect=[{'message_id':10},{'message_id':11},{'message_id':12}]):
    run.deliver(batch,'https://t.me/c/123/4')
   for shop in SHOPS:(batch/('ds-'+str(shop)+'.png')).write_bytes(b'corrected')
   with patch.object(run,'ROOT',root),patch('late_bot_group.load_token',return_value='fixture'),patch('late_bot_group.api',return_value={'id':-100123,'type':'supergroup'}),patch('send_services_photo.send',side_effect=[{'message_id':10},{'message_id':11},{'message_id':12}]) as send:
    run.deliver(batch,'https://t.me/c/123/4',replace=True)
    self.assertEqual([call.kwargs['message_id'] for call in send.call_args_list],[10,11,12])
    run.deliver(batch,'https://t.me/c/123/4',replace=True)
    self.assertEqual(send.call_count,3)

 def test_delivered_days_require_all_five_metrics(self):
  values=records(5818);values[0]['avg_order_time']=None
  with self.assertRaises(ValueError):normalize(values,5818,FIRST,END)
  values[0].update(qty_orders_delivered=0,qty_couriers=0,share_collection_delay_all=None,share_all_0_sla_offline=None)
  self.assertEqual(normalize(values,5818,FIRST,END)[0]['qty_orders_delivered'],0)
