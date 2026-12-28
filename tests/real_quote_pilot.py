from pathlib import Path
import argparse, json, sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"材料"/"excel"))
from engine import evaluate

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--original',required=True)
    ap.add_argument('--candidate',required=True)
    ap.add_argument('--manifest',default=str(ROOT/'材料/excel/real_quote_manifest.json'))
    ap.add_argument('--output',default='real_quote_pilot_report.json')
    args=ap.parse_args()
    result=evaluate(args.original,args.candidate,args.manifest)
    Path(args.output).write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
    print(json.dumps({'status':result.get('status'),'summary':result.get('summary'),
      'findings':[{'rule_id':x['rule_id'],'severity':x['severity'],'location':x.get('location'),'message':x.get('message')} for x in result.get('findings',[])]},ensure_ascii=False,indent=2))
if __name__=='__main__': main()
